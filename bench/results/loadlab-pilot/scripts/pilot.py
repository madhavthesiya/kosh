#!/usr/bin/env python3
"""M0 of Kosh LoadLab: can this machine measure what the studies need?

Runs on native Linux (the Ubuntu live USB, after setup.sh), with today's
kosh-server and kosh-loadgen, unchanged. It checks the machine, chooses CPUs,
runs five tests and writes everything it saw under --out:

  T1 noise    10 min at 1,000 req/s, Kosh on 1 thread. Does the machine freeze,
              and how small a latency can this setup show?
  T2 repeat   3 identical runs at 20,000 req/s, 64 connections, 2 generator
              threads: the published WSL2 latency row. How far apart are they?
  T4 ceiling  Kosh on the 4 fast cores, the generator on 2, 4 and 6 slow cores,
              the rate rising. Up to which rate is the generator not the limit?
  T5 conns    64 vs 128 connections at half that rate. Does the count change
              the result?
  T3 heat     30 one-minute runs back to back against one server. Does the
              CPU need more time per request as it heats up? Last, because it
              needs T4's rate and takes longest.

The pass marks are M0's, for a target of 99% of requests within 5 ms. The
script reports them; deciding what they mean is left to a person.

Layout: the server on the fast cores; the generator on slow cores; the very
slow cores and one slow core left to the desktop and to this script.

Usage:
  pilot.py --out DIR                  every test, about an hour
  pilot.py --out DIR --tests T1,T2    some of them
  pilot.py --out DIR --quick --server-cpus 0-3 --gen-cpus 8-13
                                      a smoke test of the script itself (WSL2);
                                      its numbers mean nothing
"""
import argparse
import hashlib
import json
import os
import pathlib
import platform
import re
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time

REPO = pathlib.Path(__file__).resolve().parents[4]
CLK_TCK = os.sysconf("SC_CLK_TCK")
MS = 1_000_000
US = 1_000

# M0's pass marks (KOSH_LOADLAB_IMPLEMENTATION_PLAN.md), for "99% within 5 ms"
TARGET_NS = 5 * MS
ON_TIME_NS = TARGET_NS // 10       # generator lateness that still lets a FAIL count
NOISE_LAG_MAX_NS = 5 * MS          # no stall as long as the target itself
NOISE_LAG_P99_NS = 500 * US        # the tool's own rule: 1/10 of the target
NOISE_P99_NS = 500 * US            # the setup uses at most a tenth of the budget
REPEAT_P99_SPREAD = 0.10           # identical runs within 10% of each other
HEAT_DRIFT = 0.05                  # last runs within 5% of the first

# The published WSL2 row that T2 repeats (bench/results/shard-per-core/README.md)
WSL2_ROW = {"p50_ns": 631 * US, "p99_ns": 1_470 * US}


class Settings:
    """Durations and rates: the real ones, or tiny ones for --quick"""

    def __init__(self, quick):
        if quick:
            self.noise = dict(rate=1000, conns=8, threads=1, duration=10, warmup=1, drain=3)
            self.repeat = dict(rate=5000, conns=8, threads=2, duration=3, warmup=1, drain=3, runs=3)
            self.ceiling_rates = [2000, 5000, 10000]
            self.ceiling_threads = [1, 2]
            self.ceiling = dict(conns=8, duration=3, warmup=1, drain=3)
            self.conns = dict(counts=[8, 16], duration=3, warmup=1, drain=3)
            self.heat = dict(runs=3, conns=8, duration=4, warmup=1, drain=2)
        else:
            self.noise = dict(rate=1000, conns=8, threads=1, duration=600, warmup=2, drain=10)
            self.repeat = dict(rate=20000, conns=64, threads=2, duration=20, warmup=5, drain=10, runs=3)
            self.ceiling_rates = [25000, 50000, 100000, 150000, 200000, 300000, 400000, 600000, 800000]
            self.ceiling_threads = [2, 4, 6]
            self.ceiling = dict(conns=64, duration=10, warmup=2, drain=5)
            self.conns = dict(counts=[64, 128], duration=20, warmup=2, drain=5)
            self.heat = dict(runs=30, conns=64, duration=55, warmup=2, drain=3)


# --- small helpers ---------------------------------------------------------

def read(path, default=None):
    try:
        return pathlib.Path(path).read_text().strip()
    except OSError:
        return default


def run_text(argv):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def parse_cpus(text):
    cpus = []
    for part in text.replace(" ", "").split(","):
        if not part:
            continue
        if "-" in part:
            low, high = part.split("-")
            cpus.extend(range(int(low), int(high) + 1))
        else:
            cpus.append(int(part))
    return cpus


def cpu_list(cpus):
    return ",".join(str(c) for c in cpus)


def fmt_ns(ns):
    if ns is None:
        return "N/A"
    if ns < 1000:
        return f"{ns} ns"
    if ns < MS:
        return f"{ns / 1000:.1f} µs"
    if ns < 1000 * MS:
        return f"{ns / MS:.2f} ms"
    return f"{ns / 1e9:.3f} s"


def parse_duration(text):
    """kosh-loadgen's printed durations: '812 ns', '4.5 us', '1.23 ms', '1.234 s'"""
    match = re.fullmatch(r"\s*([0-9.]+) (ns|us|ms|s)\s*", text)
    if not match:
        return None
    scale = {"ns": 1, "us": 1e3, "ms": 1e6, "s": 1e9}[match.group(2)]
    return int(round(float(match.group(1)) * scale))


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def free_port():
    # From the kernel's ephemeral range, so never 6379
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# --- the machine -----------------------------------------------------------

def detect_layout():
    """Fast, slow and very slow cores from what the kernel reports, or None"""
    online = set(parse_cpus(read("/sys/devices/system/cpu/online", "")))
    core = read("/sys/devices/cpu_core/cpus")
    atom = read("/sys/devices/cpu_atom/cpus")
    if core is None or atom is None:
        return None

    def max_khz(cpu):
        return int(read(f"/sys/devices/system/cpu/cpu{cpu}/cpufreq/cpuinfo_max_freq", "0") or 0)

    fast = [c for c in parse_cpus(core) if c in online]
    atoms = [c for c in parse_cpus(atom) if c in online]
    top = max((max_khz(c) for c in atoms), default=0)
    return {
        "fast": fast,
        "slow": [c for c in atoms if max_khz(c) == top],
        "very_slow": [c for c in atoms if max_khz(c) != top],
        "max_mhz": {c: max_khz(c) // 1000 for c in sorted(online)},
    }


def environment(build, layout, assignment):
    def top_processes():
        return run_text(["ps", "-eo", "pcpu,pid,comm", "--sort=-pcpu"])
    power = {}
    for supply in pathlib.Path("/sys/class/power_supply").glob("*"):
        if read(supply / "type") == "Mains":
            power[supply.name] = read(supply / "online")
    fast = assignment["server"]
    return {
        "when": time.strftime("%Y-%m-%d %H:%M:%S %z"),
        "os_release": read("/etc/os-release"),
        "kernel": platform.release(),
        "virtualization": run_text(["systemd-detect-virt"]) or "unknown",
        "cpu_model": next((line.split(":", 1)[1].strip() for line in (read("/proc/cpuinfo", "") or "").splitlines()
                           if line.startswith("model name")), None),
        "lscpu_extended": run_text(["lscpu", "--extended"]),
        "cpus_online": read("/sys/devices/system/cpu/online"),
        "smt_control": read("/sys/devices/system/cpu/smt/control"),
        "no_turbo": read("/sys/devices/system/cpu/intel_pstate/no_turbo"),
        "power_profile": run_text(["powerprofilesctl", "get"]),
        "governor": {c: read(f"/sys/devices/system/cpu/cpu{c}/cpufreq/scaling_governor") for c in fast},
        "energy_preference": {c: read(f"/sys/devices/system/cpu/cpu{c}/cpufreq/energy_performance_preference")
                              for c in fast},
        "mains_power_online": power,
        "memory": next((line for line in (read("/proc/meminfo", "") or "").splitlines()
                        if line.startswith("MemTotal")), None),
        "loadavg_at_start": read("/proc/loadavg"),
        "top_processes_at_start": top_processes(),
        "layout_detected": layout,
        "assignment": assignment,
        "compiler": run_text(["c++", "--version"]),
        "cmake": run_text(["cmake", "--version"]),
        "git_commit": run_text(["git", "-C", str(REPO), "rev-parse", "HEAD"]),
        "git_dirty": run_text(["git", "-C", str(REPO), "status", "--porcelain", "--untracked-files=no"]),
        "build_type": next((line.split("=", 1)[1] for line in (read(build / "CMakeCache.txt", "") or "").splitlines()
                            if line.startswith("CMAKE_BUILD_TYPE:")), None),
        "sha256": {name: sha256(build / name) for name in ("kosh-server", "kosh-loadgen")},
    }


# --- processes -------------------------------------------------------------

class Server:
    """One kosh-server, pinned, started fresh; stopped only by us"""

    def __init__(self, binary, cpus, threads, log_path):
        self.port = free_port()
        self.workdir = tempfile.TemporaryDirectory(prefix="kosh-m0-")
        self.log = open(log_path, "w")
        argv = ["taskset", "-c", cpu_list(cpus), str(binary), "--port", str(self.port),
                "--threads", str(threads), "--maxkeys", "2000000", "--appendonly", "no"]
        self.process = subprocess.Popen(argv, cwd=self.workdir.name, stdout=self.log, stderr=subprocess.STDOUT)
        self._wait_ready()

    def _wait_ready(self):
        deadline = time.time() + 15
        while time.time() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError(f"kosh-server exited with {self.process.returncode} (see {self.log.name})")
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=2) as s:
                    s.sendall(b"*1\r\n$4\r\nPING\r\n")
                    if s.recv(16).startswith(b"+PONG"):
                        return
            except OSError:
                pass
            time.sleep(0.05)
        raise RuntimeError(f"kosh-server on port {self.port} didn't answer")

    def thread_ticks(self):
        """CPU time of each of its threads, in clock ticks, from /proc"""
        ticks = {}
        for task in pathlib.Path(f"/proc/{self.process.pid}/task").iterdir():
            try:
                fields = (task / "stat").read_text().rsplit(")", 1)[1].split()
            except OSError:
                continue
            ticks[task.name] = int(fields[11]) + int(fields[12])
        return ticks

    def stop(self):
        if self.process.poll() is None:
            self.process.send_signal(signal.SIGTERM)
            try:
                self.process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.log.close()
        self.workdir.cleanup()


def busy_fractions(before, after, seconds):
    """Each server thread's share of one CPU over the run, busiest first"""
    if seconds <= 0:
        return []
    shares = [(after[t] - before.get(t, 0)) / CLK_TCK / seconds for t in after]
    return sorted((round(s, 3) for s in shares), reverse=True)


class FrequencySampler(threading.Thread):
    """Mean clock of some CPUs, once a second, from cpufreq"""

    def __init__(self, cpus):
        super().__init__(daemon=True)
        self.cpus = cpus
        self.samples = []
        self.done = threading.Event()

    def run(self):
        while not self.done.wait(1.0):
            values = [int(read(f"/sys/devices/system/cpu/cpu{c}/cpufreq/scaling_cur_freq", "0") or 0)
                      for c in self.cpus]
            values = [v for v in values if v > 0]
            if values:
                self.samples.append(sum(values) / len(values) / 1000)

    def take(self):
        samples, self.samples = self.samples, []
        return round(sum(samples) / len(samples)) if samples else None


def run_loadgen(build, cpus, port, rate, conns, threads, duration, warmup, drain, out, name, prefill=True):
    json_path = out / f"{name}.json"
    text_path = out / f"{name}.txt"
    argv = ["taskset", "-c", cpu_list(cpus), str(build / "kosh-loadgen"), "--port", str(port),
            "--rate", str(rate), "--connections", str(conns), "--threads", str(threads),
            "--duration", str(duration), "--warmup", str(warmup), "--drain", str(drain), "--json", str(json_path)]
    if not prefill:
        argv.append("--no-prefill")
    with open(text_path, "w") as f:
        f.write(" ".join(argv) + "\n\n")
        f.flush()
        done = subprocess.run(argv, stdout=f, stderr=subprocess.STDOUT, timeout=warmup + duration + drain + 300)
    if done.returncode in (1, 2):
        raise RuntimeError(f"kosh-loadgen failed with status {done.returncode} (see {text_path})")
    data = json.loads(json_path.read_text())
    data["exit_status"] = done.returncode
    lateness = re.search(r"generator's own lateness: p50 (.+?), p99 (.+?), max (.+)", text_path.read_text())
    data["lag_p50_ns"] = parse_duration(lateness.group(1)) if lateness else None
    data["lag_p99_ns"] = parse_duration(lateness.group(2)) if lateness else None
    return data


def quantile(data, name):
    for q in data.get("intended", []):
        if q["name"] == name:
            return q
    return None


def value(data, name):
    """A percentile's value, or None if the tool refused to state it"""
    q = quantile(data, name)
    return q["value_ns"] if q and q["status"] == "ok" else None


def row(data, busy, **extra):
    p99 = quantile(data, "p99") or {}
    return {**extra,
            "scheduled": data["scheduled"], "answered": data["answered"], "errors": data["errors"],
            "unanswered": data["unanswered"], "connections_lost": data["connections_lost"],
            "p50_ns": value(data, "p50"), "p99_ns": value(data, "p99"), "p99_status": p99.get("status"),
            "p999_ns": value(data, "p99.9"), "max_ns": data["max_ns"],
            "lag_p99_ns": data["lag_p99_ns"], "lag_max_ns": data["lag_max_ns"],
            "server_busy": busy}


def on_time(r):
    """The generator was on time for the 5 ms target: lateness p99 at most a
    tenth of it. Judged against the target, not against the run's own p99:
    once p99 is huge, a tenth of it excuses any lateness."""
    return r["lag_p99_ns"] is not None and r["lag_p99_ns"] <= ON_TIME_NS


def meets_target(r):
    """Everything answered without errors, and p99 stated and within 5 ms"""
    return (r["errors"] == 0 and r["unanswered"] == 0 and r["connections_lost"] == 0
            and r["p99_ns"] is not None and r["p99_ns"] <= TARGET_NS)


def saturated(r):
    """Past the point where a higher rate can tell us more"""
    return (r["unanswered"] > 0.01 * max(r["scheduled"], 1)
            or (r["p99_ns"] is not None and r["p99_ns"] > 100 * MS)
            or r["p99_status"] == "unfinished")


def check(name, measured, limit, passed):
    return {"check": name, "measured": measured, "limit": limit, "pass": bool(passed)}


# --- the tests -------------------------------------------------------------

class Pilot:
    def __init__(self, args, settings, assignment):
        self.args = args
        self.s = settings
        self.a = assignment
        self.build = args.build
        self.out = args.out
        self.raw = args.out / "raw"
        self.summary = {"quick": args.quick, "tests": {}}
        self.ceilings = {}

    def save(self):
        (self.out / "summary.json").write_text(json.dumps(self.summary, indent=2) + "\n")

    def measured_run(self, server, gen_cpus, out, name, prefill=True, **p):
        before, started = server.thread_ticks(), time.monotonic()
        data = run_loadgen(self.build, gen_cpus, server.port, p["rate"], p["conns"], p["threads"],
                           p["duration"], p["warmup"], p["drain"], out, name, prefill)
        busy = busy_fractions(before, server.thread_ticks(), time.monotonic() - started)
        return data, busy

    def t1_noise(self):
        p = self.s.noise
        out = self.raw / "t1_noise"
        out.mkdir(parents=True)
        server = Server(self.build / "kosh-server", self.a["server_one"], 1, out / "server.log")
        try:
            data, busy = self.measured_run(server, self.a["gen"][:1], out, "loadgen", **p)
        finally:
            server.stop()
        r = row(data, busy, rate=p["rate"], connections=p["conns"], gen_threads=p["threads"])
        lag_max, lag_p99, p99 = r["lag_max_ns"], r["lag_p99_ns"], r["p99_ns"]
        return {"run": r, "checks": [
            check("generator lateness, max", fmt_ns(lag_max), "< 5 ms", lag_max is not None and lag_max < NOISE_LAG_MAX_NS),
            check("generator lateness, p99", fmt_ns(lag_p99), "< 500 µs", lag_p99 is not None and lag_p99 < NOISE_LAG_P99_NS),
            check("request p99", fmt_ns(p99), "< 500 µs", p99 is not None and p99 < NOISE_P99_NS),
        ]}

    def t2_repeat(self):
        p = dict(self.s.repeat)
        runs = p.pop("runs")
        out = self.raw / "t2_repeat"
        out.mkdir(parents=True)
        rows = []
        for i in range(runs):
            server = Server(self.build / "kosh-server", self.a["server_one"], 1, out / f"server-{i + 1}.log")
            try:
                data, busy = self.measured_run(server, self.a["gen"][:p["threads"]], out, f"run-{i + 1}", **p)
            finally:
                server.stop()
            rows.append(row(data, busy, run=i + 1, rate=p["rate"], connections=p["conns"], gen_threads=p["threads"]))
        p99s = [r["p99_ns"] for r in rows]
        stated = all(v is not None for v in p99s)
        spread = (max(p99s) / min(p99s) - 1) if stated and min(p99s) > 0 else None
        return {"runs": rows, "wsl2_published": WSL2_ROW, "checks": [
            check("p99 stated in every run", sum(v is not None for v in p99s), f"{runs} of {runs}", stated),
            check("p99 spread (max/min - 1)", None if spread is None else f"{spread:.1%}",
                  f"<= {REPEAT_P99_SPREAD:.0%}", spread is not None and spread <= REPEAT_P99_SPREAD),
        ]}

    def t4_ceiling(self):
        p = self.s.ceiling
        out = self.raw / "t4_ceiling"
        out.mkdir(parents=True)
        threads = [k for k in self.s.ceiling_threads if k <= len(self.a["gen"])]
        stopped = set()
        late_in_a_row = {k: 0 for k in threads}
        rows = []
        for i, rate in enumerate(self.s.ceiling_rates):
            order = threads[i % len(threads):] + threads[:i % len(threads)]     # rotate, so order bias spreads
            for k in order:
                if k in stopped:
                    continue
                server = Server(self.build / "kosh-server", self.a["server"], len(self.a["server"]),
                                out / f"server-{rate}-{k}.log")
                try:
                    data, busy = self.measured_run(server, self.a["gen"][:k], out, f"rate-{rate}-gen-{k}",
                                                   rate=rate, conns=p["conns"], threads=k, duration=p["duration"],
                                                   warmup=p["warmup"], drain=p["drain"])
                finally:
                    server.stop()
                r = row(data, busy, rate=rate, gen_threads=k, connections=p["conns"])
                r["generator_on_time"] = on_time(r)
                r["meets_target"] = meets_target(r)
                rows.append(r)
                # One late run can be a hiccup; two in a row is the generator's limit
                late_in_a_row[k] = 0 if r["generator_on_time"] else late_in_a_row[k] + 1
                if saturated(r) or late_in_a_row[k] >= 2:
                    stopped.add(k)
            if len(stopped) == len(threads):
                break
        on_time_up_to, usable_up_to = {}, {}
        for k in threads:
            mine = [r for r in rows if r["gen_threads"] == k]
            on = [r["rate"] for r in mine if r["generator_on_time"]]
            usable = [r["rate"] for r in mine if r["generator_on_time"] and r["meets_target"]]
            on_time_up_to[k] = max(on) if on else None
            usable_up_to[k] = max(usable) if usable else None
        self.ceilings = usable_up_to
        return {"runs": rows,
                "generator_on_time_up_to": on_time_up_to,
                "on_time_and_within_5ms_up_to": usable_up_to,
                "note": "on time = generator lateness p99 <= 500 µs (1/10 of the 5 ms target); "
                        "judged by a person, together with server_busy"}

    def best_ceiling(self):
        """The generator size and rate T5 and T3 use: 4 threads if T4 found a
        rate where they were on time and Kosh met the target, else the size
        with the highest such rate"""
        if self.ceilings.get(4):
            return 4, self.ceilings[4]
        known = [(k, c) for k, c in self.ceilings.items() if c]
        return max(known, key=lambda kc: (kc[1], -kc[0])) if known else (None, None)

    def generator_threads(self):
        k, _ = self.best_ceiling()
        return k or min(4, len(self.a["gen"]))

    def rate_from_ceiling(self, fraction, fallback):
        _, ceiling = self.best_ceiling()
        if ceiling is None:
            return fallback, "T4 found no usable rate (or didn't run), so a fixed fallback rate was used"
        return (max(1000, int(ceiling * fraction) // 1000 * 1000),
                f"{fraction:.0%} of T4's highest rate with the generator on time and p99 within 5 ms")

    def t5_conns(self):
        p = self.s.conns
        out = self.raw / "t5_conns"
        out.mkdir(parents=True)
        rate, why = self.rate_from_ceiling(0.5, 20000 if not self.args.quick else 2000)
        k = self.generator_threads()
        rows = []
        for i, conns in enumerate(p["counts"] + p["counts"]):        # interleaved: a, b, a, b
            server = Server(self.build / "kosh-server", self.a["server"], len(self.a["server"]),
                            out / f"server-{i + 1}.log")
            try:
                data, busy = self.measured_run(server, self.a["gen"][:k], out, f"run-{i + 1}-conns-{conns}",
                                               rate=rate, conns=conns, threads=k, duration=p["duration"],
                                               warmup=p["warmup"], drain=p["drain"])
            finally:
                server.stop()
            rows.append(row(data, busy, run=i + 1, rate=rate, connections=conns, gen_threads=k))
        return {"rate": rate, "rate_chosen_as": why, "gen_threads": k, "runs": rows,
                "note": "compare each count's p99 with T2's run-to-run spread"}

    def t3_heat(self):
        p = self.s.heat
        out = self.raw / "t3_heat"
        out.mkdir(parents=True)
        rate, why = self.rate_from_ceiling(0.7, 20000 if not self.args.quick else 2000)
        k = self.generator_threads()
        server = Server(self.build / "kosh-server", self.a["server"], len(self.a["server"]), out / "server.log")
        sampler = FrequencySampler(self.a["server"])
        rows = []
        try:
            # The keys are written once, before the timed runs, so the first
            # run's CPU time isn't the prefill's
            run_loadgen(self.build, self.a["gen"][:k], server.port, 1000, p["conns"], k, 1, 0, 2, out, "prefill")
            sampler.start()
            sent_per_run = rate * (p["warmup"] + p["duration"])
            for i in range(p["runs"]):
                before, started = server.thread_ticks(), time.monotonic()
                data = run_loadgen(self.build, self.a["gen"][:k], server.port, rate, p["conns"], k,
                                   p["duration"], p["warmup"], p["drain"], out, f"minute-{i + 1}", prefill=False)
                after = server.thread_ticks()
                cpu_seconds = sum(after.values()) / CLK_TCK - sum(before.values()) / CLK_TCK
                # Per request sent (warm-up included), as the CPU time covers the whole run
                rows.append({"run": i + 1, "seconds": round(time.monotonic() - started, 1),
                             "answered": data["answered"], "unanswered": data["unanswered"],
                             "server_cpu_us_per_request": round(cpu_seconds * 1e6 / sent_per_run, 3),
                             "fast_core_mhz": sampler.take(), "p99_ns": value(data, "p99")})
                last = rows[-1]
                print(f"   run {i + 1}/{p['runs']}: {last['server_cpu_us_per_request']} µs CPU per request, "
                      f"fast cores at {last['fast_core_mhz'] or '?'} MHz", flush=True)
                self.summary["tests"]["T3"] = {"partial": True, "runs": rows}
                self.save()
        finally:
            sampler.done.set()
            server.stop()
        costs = [r["server_cpu_us_per_request"] for r in rows if r["server_cpu_us_per_request"]]
        n = min(5, len(costs) // 2) or 1
        first, last = sum(costs[:n]) / n, sum(costs[-n:]) / n
        drift = last / first - 1 if first else None
        return {"rate": rate, "rate_chosen_as": why, "gen_threads": k, "runs": rows, "checks": [
            check(f"CPU per request, mean of last {n} runs vs first {n}", None if drift is None else f"{drift:+.1%}",
                  f"within ±{HEAT_DRIFT:.0%}", drift is not None and abs(drift) <= HEAT_DRIFT),
        ]}

    def run(self, names):
        tests = {"T1": self.t1_noise, "T2": self.t2_repeat, "T4": self.t4_ceiling, "T5": self.t5_conns,
                 "T3": self.t3_heat}
        for name in names:
            print(f"\n== {name} ({time.strftime('%H:%M:%S')})", flush=True)
            try:
                self.summary["tests"][name] = tests[name]()
            except Exception as error:      # keep what the other tests found
                self.summary["tests"][name] = {"error": f"{type(error).__name__}: {error}"}
                print(f"   {name} failed: {error}", flush=True)
            self.save()
            print_test(name, self.summary["tests"][name])


def describe(r):
    return (f"p50 {fmt_ns(r['p50_ns'])}, p99 {fmt_ns(r['p99_ns'])} ({r['p99_status']}), p99.9 {fmt_ns(r['p999_ns'])}, "
            f"max {fmt_ns(r['max_ns'])}; generator lateness p99 {fmt_ns(r['lag_p99_ns'])}, max {fmt_ns(r['lag_max_ns'])}")


def print_test(name, result):
    if "error" in result:
        return
    for c in result.get("checks", []):
        print(f"   {'PASS' if c['pass'] else 'FAIL'}  {c['check']}: {c['measured']} (needs {c['limit']})", flush=True)
    if name == "T1":
        print(f"   {describe(result['run'])}", flush=True)
    if name == "T2":
        for r in result["runs"]:
            print(f"   run {r['run']}: {describe(r)}", flush=True)
        print(f"   (published on WSL2: p50 {fmt_ns(WSL2_ROW['p50_ns'])}, p99 {fmt_ns(WSL2_ROW['p99_ns'])})", flush=True)
    if name == "T4":
        for r in result["runs"]:
            print(f"   {r['rate']:>7} req/s, {r['gen_threads']} gen threads: p99 {fmt_ns(r['p99_ns'])} "
                  f"({r['p99_status']}), lateness p99 {fmt_ns(r['lag_p99_ns'])}"
                  f"{'' if r['generator_on_time'] else ' LATE'}, unanswered {r['unanswered']}, "
                  f"busiest server thread {r['server_busy'][0] if r['server_busy'] else '?'}", flush=True)
        print(f"   generator on time up to: {result['generator_on_time_up_to']}", flush=True)
        print(f"   ...and Kosh within 5 ms up to: {result['on_time_and_within_5ms_up_to']}", flush=True)
    if name == "T5":
        for r in result["runs"]:
            print(f"   {r['connections']:>4} connections: p99 {fmt_ns(r['p99_ns'])}", flush=True)


def markdown(summary, env):
    lines = ["# M0 pilot summary", "",
             f"- When: {env['when']}", f"- Virtualization: {env['virtualization']}",
             f"- Kernel: {env['kernel']}", f"- SMT: {env['smt_control']}, no_turbo: {env['no_turbo']}, "
             f"power profile: {env['power_profile']}", f"- Commit: {env['git_commit']}", ""]
    if summary["quick"]:
        lines += ["**Smoke test of the script (--quick): these numbers mean nothing.**", ""]
    for name, result in summary["tests"].items():
        lines += [f"## {name}", ""]
        if "error" in result:
            lines += [f"Failed: {result['error']}", ""]
            continue
        for c in result.get("checks", []):
            lines.append(f"- {'PASS' if c['pass'] else 'FAIL'}: {c['check']}: {c['measured']} (needs {c['limit']})")
        if name == "T1":
            lines += ["", describe(result["run"])]
        if name == "T2":
            lines += [""] + [f"- Run {r['run']}: {describe(r)}" for r in result["runs"]]
            lines += ["", f"Published on WSL2 (bench/results/shard-per-core): p50 {fmt_ns(WSL2_ROW['p50_ns'])}, "
                          f"p99 {fmt_ns(WSL2_ROW['p99_ns'])}."]
        if name == "T3":
            lines += ["", f"Rate {result['rate']} ({result['rate_chosen_as']}), {result['gen_threads']} generator threads.",
                      "", "| run | CPU µs per request | fast cores MHz | p99 |", "|---:|---:|---:|---:|"]
            lines += [f"| {r['run']} | {r['server_cpu_us_per_request']} | {r['fast_core_mhz'] or '?'} | "
                      f"{fmt_ns(r['p99_ns'])} |" for r in result["runs"]]
        if name == "T4":
            lines += ["", "| rate | gen threads | p99 | lateness p99 | generator on time | within 5 ms | unanswered "
                          "| busiest server thread |", "|---:|---:|---:|---:|---|---|---:|---:|"]
            for r in result["runs"]:
                lines.append(f"| {r['rate']} | {r['gen_threads']} | {fmt_ns(r['p99_ns'])} ({r['p99_status']}) | "
                             f"{fmt_ns(r['lag_p99_ns'])} | {r['generator_on_time']} | {r['meets_target']} | "
                             f"{r['unanswered']} | {r['server_busy'][0] if r['server_busy'] else '?'} |")
            lines += ["", f"Generator on time up to (by generator threads): {result['generator_on_time_up_to']}",
                      f"...and Kosh within 5 ms up to: {result['on_time_and_within_5ms_up_to']}"]
        if name == "T5":
            lines += ["", f"Rate {result['rate']} ({result['rate_chosen_as']}), {result['gen_threads']} generator threads.",
                      ""] + [f"- {r['connections']} connections: p99 {fmt_ns(r['p99_ns'])}" for r in result["runs"]]
        lines.append("")
    return "\n".join(lines) + "\n"


# --- main ------------------------------------------------------------------

def choose_cpus(args):
    layout = detect_layout()
    if args.server_cpus and args.gen_cpus:
        server = parse_cpus(args.server_cpus)
        gen = parse_cpus(args.gen_cpus)
        spare = parse_cpus(args.spare_cpus) if args.spare_cpus else []
    elif layout and len(layout["fast"]) >= 2 and len(layout["slow"]) >= 3:
        server = layout["fast"]
        spare = layout["very_slow"] + layout["slow"][:1]
        gen = layout["slow"][1:]
    else:
        sys.exit("Can't tell fast from slow cores here: give --server-cpus and --gen-cpus")
    if set(server) & set(gen):
        sys.exit("The server and generator CPUs overlap")
    return layout, {"server": server, "server_one": server[-1:], "gen": gen, "spare": spare}


def preflight(args, env):
    """Problems that make the results worthless; --quick only warns"""
    problems = []
    if env["virtualization"] not in ("none",):
        problems.append(f"this is a virtual machine ({env['virtualization']}), not native Linux")
    if env["smt_control"] not in ("off", "forceoff", "notsupported"):
        problems.append(f"SMT is '{env['smt_control']}': run setup.sh first")
    if env["mains_power_online"] and "1" not in env["mains_power_online"].values():
        problems.append("the laptop is on battery: plug it in")
    if env["git_dirty"]:
        problems.append("the checkout has changes, so the binaries don't match a commit")
    load = float((env["loadavg_at_start"] or "0").split()[0])
    if load > 1.0:
        problems.append(f"the 1-minute load average is {load}: wait a minute after the build, and close other apps")
    return problems


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=pathlib.Path, required=True)
    parser.add_argument("--build", type=pathlib.Path, default=REPO / "build")
    parser.add_argument("--tests", default="T1,T2,T4,T5,T3")
    parser.add_argument("--quick", action="store_true", help="tiny runs, to check the script itself")
    parser.add_argument("--server-cpus")
    parser.add_argument("--gen-cpus")
    parser.add_argument("--spare-cpus", help="for this script (default: the very slow cores and one slow core)")
    parser.add_argument("--yes", action="store_true", help="don't ask before starting")
    args = parser.parse_args()
    args.out = args.out.expanduser().resolve()
    args.build = args.build.expanduser().resolve()
    names = [n.strip().upper() for n in args.tests.split(",") if n.strip()]
    if not set(names) <= {"T1", "T2", "T3", "T4", "T5"}:
        sys.exit("--tests takes T1 to T5")
    if args.out.exists():
        sys.exit(f"{args.out} already exists: choose a new --out, so no result is overwritten")
    for name in ("kosh-server", "kosh-loadgen"):
        if not (args.build / name).is_file():
            sys.exit(f"{args.build / name} is missing: run setup.sh first")

    layout, assignment = choose_cpus(args)
    env = environment(args.build, layout, assignment)
    problems = preflight(args, env)
    print(f"Server CPUs:    {cpu_list(assignment['server'])} (1-thread tests use {cpu_list(assignment['server_one'])})")
    print(f"Generator CPUs: {cpu_list(assignment['gen'])}")
    print(f"Left free:      {cpu_list(assignment['spare']) or '-'} (desktop, this script)")
    print(f"Tests:          {', '.join(names)}{'  [QUICK: smoke test only]' if args.quick else '  (about an hour for all)'}")
    for problem in problems:
        print(f"WARNING: {problem}")
    if problems and not args.quick:
        sys.exit("Fix the warnings above first (--quick runs anyway, as a smoke test)")
    if not args.yes and input("Start? [y/N] ").strip().lower() != "y":
        sys.exit("Not started")

    if assignment["spare"]:
        os.sched_setaffinity(0, assignment["spare"])     # keep this script off the measured CPUs
    args.out.mkdir(parents=True)
    (args.out / "environment.json").write_text(json.dumps(env, indent=2) + "\n")
    pilot = Pilot(args, Settings(args.quick), assignment)
    try:
        pilot.run(names)
    finally:
        env_end = {"loadavg_at_end": read("/proc/loadavg"),
                   "top_processes_at_end": run_text(["ps", "-eo", "pcpu,pid,comm", "--sort=-pcpu"])}
        (args.out / "environment_end.json").write_text(json.dumps(env_end, indent=2) + "\n")
        (args.out / "summary.md").write_text(markdown(pilot.summary, env))
        archive = args.out.parent / (args.out.name + ".tar.gz")
        with tarfile.open(archive, "w:gz") as tar:
            tar.add(args.out, arcname=args.out.name)
        print(f"\nEverything is in {args.out} and {archive}.")
        print("Save the .tar.gz before you shut down (Firefox: upload it to Google Drive, or copy it to your phone).")


if __name__ == "__main__":
    main()
