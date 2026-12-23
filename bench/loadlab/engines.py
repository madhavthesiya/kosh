"""Starts and stops the servers and the generator, and asks the servers what
they did. Only processes started here are ever stopped."""

import ctypes
import pathlib
import signal
import subprocess
import time

from benchlib import NotReady, cpu_list, describe_exit, free_port, kosh_argv, ping, pinned, redis_argv, request


class RunFailed(Exception):
    """This run can't give a result; the next one may"""


class CleanupFailed(Exception):
    """A process is still there: nothing more can be measured on this machine"""


_libc = ctypes.CDLL(None, use_errno=True)
PR_SET_PDEATHSIG = 1


def _die_with_the_runner():
    # Even a runner killed with SIGKILL leaves no server behind
    _libc.prctl(PR_SET_PDEATHSIG, signal.SIGKILL)


class Process:
    """One child. It has its own session, so that Ctrl-C reaches only the
    runner, which then stops its children in order."""

    running = []

    def __init__(self, argv, cwd, stdout, stderr=subprocess.STDOUT):
        self.argv = [str(a) for a in argv]
        self.popen = subprocess.Popen(self.argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr,
                                      start_new_session=True, preexec_fn=_die_with_the_runner)
        Process.running.append(self)

    @property
    def pid(self):
        return self.popen.pid       # taskset turns into the program, so this is the program's own

    def exit_code(self):
        return self.popen.poll()

    def stop(self):
        """Asks it to stop, then makes it. Returns its exit code."""
        for send, patience in ((self.popen.terminate, 10), (self.popen.kill, 10)):
            if self.popen.poll() is not None:
                break
            send()
            try:
                self.popen.wait(timeout=patience)
            except subprocess.TimeoutExpired:
                pass
        if self.popen.poll() is None:
            raise CleanupFailed(f"process {self.pid} ({self.argv[0]}) doesn't stop")
        if self in Process.running:
            Process.running.remove(self)
        return self.popen.returncode


def stop_everything():
    """Stops every child, even if one of them can't be stopped. The newest
    first: the generator before the servers it talks to."""
    stuck = []
    for process in reversed(Process.running[:]):
        try:
            process.stop()
        except CleanupFailed as error:
            stuck.append(str(error))
    if stuck:
        raise CleanupFailed("; ".join(stuck))


def server_argv(engine, binary, port, directory):
    if engine["kind"] == "kosh":
        argv = kosh_argv(binary, port, directory, aof=False, maxkeys=engine["maxkeys"])
        argv += ["--threads", str(engine["threads"])]
        if engine["routing_seed"]:
            argv += ["--routing-seed", engine["routing_seed"]]
    else:
        # The last --logfile counts: to stdout, as Kosh does
        argv = redis_argv(binary, port, directory, aof=False) + ["--logfile", ""]
        if engine["io_threads"]:
            argv += ["--io-threads", str(engine["io_threads"])]
    return argv + engine["flags"]


class Servers:
    """The process or processes of one engine, started fresh for one run"""

    def __init__(self, engine, binary, data_dir, log_dir):
        self.engine, self.binary = engine, binary
        self.data_dir, self.log_dir = pathlib.Path(data_dir), pathlib.Path(log_dir)
        self.ports, self.processes = [], []

    def start(self):
        cpus = sorted(cpu_list(self.engine["server_cpus"]))
        for i in range(self.engine["instances"]):
            port = free_port()          # the kernel's choice, from the ephemeral range: never 6379
            directory = self.data_dir / str(i)
            directory.mkdir()
            on = self.engine["server_cpus"] if self.engine["instances"] == 1 else str(cpus[i])
            with open(self.log_dir / f"server-{i + 1}.log", "wb") as log:
                self.processes.append(Process(pinned(on, server_argv(self.engine, self.binary, port, directory)),
                                              directory, log))
            self.ports.append(port)
        for i in range(self.engine["instances"]):
            self._wait_ready(i)

    def _wait_ready(self, i, patience=30):
        deadline = time.monotonic() + patience
        while True:
            self.check_alive()
            try:
                return ping(self.ports[i], timeout=1)
            except (OSError, NotReady):
                if time.monotonic() > deadline:
                    raise RunFailed(f"server {i + 1} didn't answer within {patience} s") from None
                time.sleep(0.02)

    def check_alive(self):
        for i, process in enumerate(self.processes):
            code = process.exit_code()
            if code is not None:
                log = (self.log_dir / f"server-{i + 1}.log").read_text(errors="replace").strip().splitlines()
                raise RunFailed(f"server {i + 1} stopped by itself ({describe_exit(code)}): "
                                f"{log[-1] if log else 'it printed nothing'}")

    def info(self, when):
        """Each instance's own counters; the whole text goes next to the logs"""
        result = []
        for i, port in enumerate(self.ports):
            reply = request(port, "INFO", "everything")
            if not isinstance(reply, bytes):
                raise RunFailed(f"server {i + 1} answered INFO with {reply!r}")
            (self.log_dir / f"info-{when}-{i + 1}.txt").write_bytes(reply.replace(b"\r\n", b"\n"))
            result.append(counters(reply.decode(errors="replace")))
        return result

    def threads(self):
        """[(pid, thread id, its name)] of every server thread right now"""
        found = []
        for process in self.processes:
            for task in pathlib.Path(f"/proc/{process.pid}/task").iterdir():
                try:
                    found.append((process.pid, int(task.name), (task / "comm").read_text().strip()))
                except OSError:
                    pass        # it ended meanwhile
        return sorted(found)

    def cpu_ticks(self):
        """{thread id: CPU time used so far, in clock ticks}. Reading /proc
        costs the server nothing: it isn't asked."""
        ticks = {}
        for process in self.processes:
            for stat in pathlib.Path(f"/proc/{process.pid}/task").glob("*/stat"):
                try:
                    after_name = stat.read_text().rsplit(")", 1)[1].split()
                except OSError:
                    continue
                ticks[stat.parent.name] = int(after_name[11]) + int(after_name[12])
        return ticks


COUNTERS = ("total_commands_processed", "keyspace_hits", "keyspace_misses", "evicted_keys", "expired_keys")


def counters(text):
    """The same few numbers from Kosh's and Redis's INFO. A counter that isn't
    there is an error, not a zero."""
    values = dict(line.split(":", 1) for line in text.splitlines() if ":" in line and not line.startswith("#"))
    try:
        result = {name: int(values[name]) for name in COUNTERS}
        # No keys, no db0 line
        result["keys"] = int(dict(p.split("=") for p in values["db0"].split(","))["keys"]) if "db0" in values else 0
        result["threads"] = []
        while f"thread{len(result['threads'])}" in values:       # Kosh's INFO threads
            line = values[f"thread{len(result['threads'])}"]
            result["threads"].append({k: int(v) for k, v in (p.split("=") for p in line.split(","))})
    except (KeyError, ValueError) as error:
        raise RunFailed(f"INFO lacks what the runner needs: {error}") from None
    return result


def clock_mhz(cpus):
    """The mean clock of these CPUs now, or None where the kernel doesn't say (VMs)"""
    khz = []
    for cpu in cpus:
        try:
            khz.append(int(pathlib.Path(f"/sys/devices/system/cpu/cpu{cpu}/cpufreq/scaling_cur_freq").read_text()))
        except (OSError, ValueError):
            pass
    return round(sum(khz) / len(khz) / 1000) if khz else None
