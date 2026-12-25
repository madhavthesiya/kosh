#!/usr/bin/env python3
"""Scaling of shard-per-core Kosh against fair baselines, at 1, 2, 4 and 8 cores.

For each core budget:
    kosh        --threads C
    locked      C event loops sharing one locked map (Kosh at commit dd5e505):
                what the shards are measured against
    redis8      Redis 8 with io-threads, at C and at its config file's advice
    valkey      Valkey 8.1 with io-threads, at C and at its config file's advice
    nredis      C separate Redis 8 processes, one per core, each client talking
                to one of them about its own keys (no routing cost: the
                hardest baseline)
and once each kosh-main (before threads) and redis7 (for continuity).

Part 1, peak throughput: redis-benchmark, closed loop, pipeline 1 and 16. The
rounds are interleaved and rotated, so that a machine changing speed affects
every server alike. Server CPU per request comes from /proc.

Why so many connections (400 at pipeline 1, 1,600 at 16): each connection does
one round trip at a time, and on this VM a round trip takes milliseconds, so
with 48 connections every server sat near the same ceiling and none of them
could show what more threads do. Measured: Kosh at 4 threads and pipeline 16 went
from about 290,000 requests/s with 48 connections to 520,000 with 1,600.

Part 2, latency: kosh-loadgen, open loop, at a common rate and at 50% and 90%
of each server's own peak. It prints a percentile only if it can support it.

Everything is pinned: the servers on the last C of --server-cpus, the load
generators on --client-cpus. Each server gets the same cores, keys, values and
persistence setting. A cell in which redis-benchmark used nearly all the CPU time
it could get measures the client, and is marked.

It needs 1,600 connections in one process, so it raises its own limit of open
files. A terminal's is often 1,024.

Usage: shard_bench.py --out DIR [--rounds 3] [--trial]
       shard_bench.py --out DIR --server-cpus 0,1,3,6 --client-cpus 9-15 --peak-only --longer 4
Binaries are found under --builds and --tools; see the defaults.
"""
import argparse
import csv
import io
import json
import os
import pathlib
import resource
import signal
import socket
import statistics
import subprocess
import tempfile
import time

from benchlib import cpu_list

HOME = pathlib.Path.home()
SERVER_CPUS = list(range(8))
CLIENT_CPUS = "8-17"
# Of the CPU time its threads could get: then it, not the server, may be the limit.
# The time counts from before its start, so a full one shows less than 1: at 0.88,
# four different servers all gave the same 478,000 requests/s.
CLIENT_BUSY = 0.85
OPEN_FILES = 4096       # for the most connections below, with room to spare
KEYS = 100000
VALUE_SIZE = 64
BASE_PORT = 7500
CORES = [1, 2, 4, 8]
# What each project's config file suggests for 4 and 8 cores (counting the main thread)
IO_THREADS = {"redis8": {1: [1], 2: [2], 4: [4, 3], 8: [8, 7]},
              "valkey": {1: [1], 2: [2], 4: [4, 3], 8: [8, 6]}}
# Operation, pipeline, connections, requests, AOF on (everysec)
WORKLOADS = [("GET", 1, 400, 300000, False), ("GET", 16, 1600, 3000000, False),
             ("SET", 16, 1600, 3000000, False), ("SET", 16, 1600, 3000000, True)]


class Paths:
    def __init__(self, builds, tools, benchmark="/usr/bin/redis-benchmark", redis7="/usr/bin/redis-server", redis8=None, valkey=None):
        self.data = tools       # the servers' directories, so that an AOF is on the same disk
        self.kosh = builds / "final/build/kosh-server"
        self.locked = builds / "locked/build/kosh-server"
        self.main = builds / "main/build/kosh-server"
        self.loadgen = builds / "final/build/kosh-loadgen"
        self.ring = builds / "final/build/ring_bench"
        self.redis8 = pathlib.Path(redis8 or tools / "redis-src/8.10.3/src/redis-server")
        self.valkey = pathlib.Path(valkey or tools / "valkey-src/8.1.11/src/valkey-server")
        self.redis7 = pathlib.Path(redis7)
        self.benchmark = pathlib.Path(benchmark)


def configs():
    all_of_them = []
    for cores in [c for c in CORES if c <= len(SERVER_CPUS)]:
        all_of_them.append(("kosh", cores, 0))
        all_of_them.append(("locked", cores, 0))
        for name in ("redis8", "valkey"):
            all_of_them += [(name, cores, io) for io in IO_THREADS[name][cores]]
        if cores > 1:
            all_of_them.append(("nredis", cores, 0))
    return all_of_them + [("kosh-main", 1, 0), ("redis7", 1, 0)]


def label(config):
    name, cores, io = config
    return f"{name}, {cores} core{'s' if cores > 1 else ''}" + (f", io-threads {io}" if io else "")


def ping(port):
    with socket.create_connection(("127.0.0.1", port), timeout=2) as s:
        s.sendall(b"*1\r\n$4\r\nPING\r\n")
        return s.recv(16).startswith(b"+PONG")


def wait_for(port, process):
    deadline = time.time() + 15
    while time.time() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"server on port {port} exited with {process.returncode}")
        try:
            if ping(port):
                return
        except OSError:
            pass
        time.sleep(0.05)
    raise RuntimeError(f"server on port {port} didn't answer")


def server_commands(paths, config, aof, work):
    """Each process to start: (argv, cpu list, port)"""
    name, cores, io = config
    chosen = SERVER_CPUS[-cores:]       # Linux gives most of its own work to the first
    cpus = ",".join(map(str, chosen))
    persistence = ["--appendonly", "yes" if aof else "no", "--appendfsync", "everysec"]
    if name in ("kosh", "locked", "kosh-main"):
        binary = {"kosh": paths.kosh, "locked": paths.locked, "kosh-main": paths.main}[name]
        argv = [str(binary), "--port", str(BASE_PORT), "--maxkeys", "2000000", *persistence]
        if name != "kosh-main":
            argv += ["--threads", str(cores)]
        return [(argv, cpus, BASE_PORT, work)]
    if name == "nredis":
        result = []
        for i in range(cores):
            directory = work / str(i)
            directory.mkdir()
            argv = [str(paths.redis8), "--port", str(BASE_PORT + i), "--bind", "127.0.0.1", "--save", "",
                    "--dir", str(directory), *persistence]
            result.append((argv, str(chosen[i]), BASE_PORT + i, directory))
        return result
    binary = {"redis8": paths.redis8, "valkey": paths.valkey, "redis7": paths.redis7}[name]
    argv = [str(binary), "--port", str(BASE_PORT), "--bind", "127.0.0.1", "--save", "", "--dir", str(work), *persistence]
    if io:
        argv += ["--io-threads", str(io)]
    return [(argv, cpus, BASE_PORT, work)]


class Servers:
    def __init__(self, paths, config, aof):
        self.tmp = tempfile.TemporaryDirectory(dir=paths.data)
        work = pathlib.Path(self.tmp.name)
        self.processes, self.ports = [], []
        self.log = open(work / "servers.log", "w")
        for argv, cpus, port, directory in server_commands(paths, config, aof, work):
            process = subprocess.Popen(["taskset", "-c", cpus, *argv], cwd=directory, stdout=self.log, stderr=subprocess.STDOUT)
            self.processes.append(process)
            self.ports.append(port)
        for process, port in zip(self.processes, self.ports):
            wait_for(port, process)

    def cpu_seconds(self):
        ticks = os.sysconf("SC_CLK_TCK")
        total = 0
        for process in self.processes:
            with open(f"/proc/{process.pid}/stat") as f:
                fields = f.read().rsplit(")", 1)[1].split()
            total += int(fields[11]) + int(fields[12])
        return total / ticks

    def stop(self):
        for process in self.processes:
            process.send_signal(signal.SIGTERM)
        for process in self.processes:
            try:
                process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        self.log.close()
        self.tmp.cleanup()


def allow_open_files(wanted=OPEN_FILES):
    """For this process and those it starts. A client that can't open all its connections measures nothing."""
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if soft != resource.RLIM_INFINITY and soft < wanted:
        if hard != resource.RLIM_INFINITY and hard < wanted:
            raise RuntimeError(f"{wanted} open files are needed, and no more than {hard} are allowed here")
        resource.setrlimit(resource.RLIMIT_NOFILE, (wanted, hard))


def benchmark(paths, port, op, pipeline, connections, requests, keys, threads):
    return subprocess.Popen(["taskset", "-c", CLIENT_CPUS, str(paths.benchmark), "-p", str(port), "-t", op.lower(),
                             "-P", str(pipeline), "-c", str(connections), "--threads", str(threads), "-n", str(requests),
                             "-r", str(keys), "-d", str(VALUE_SIZE), "--csv"],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def requests_per_second(process):
    output, problems = process.communicate(timeout=240)
    # It prints the names of the columns before it connects
    rows = [r for r in csv.reader(io.StringIO(output)) if r and r[0] != "test"]
    if not rows:
        raise RuntimeError(f"redis-benchmark gave no result: {problems.strip()[-300:] or 'and no reason'}")
    return float(rows[-1][1])


def client_cpu_seconds():
    used = resource.getrusage(resource.RUSAGE_CHILDREN)
    return used.ru_utime + used.ru_stime


def peak_cell(paths, config, workload, scale, longer=1):
    op, pipeline, connections, requests, aof = workload
    requests = requests * longer // scale
    servers = Servers(paths, config, aof)
    try:
        count = len(servers.ports)
        keys = KEYS // count
        threads = max(1, 8 // count)
        for fill in [benchmark(paths, port, "SET", 16, max(1, 48 // count), 300000 // scale // count, keys, threads) for port in servers.ports]:
            requests_per_second(fill)
        cpu_before, client_before, started = servers.cpu_seconds(), client_cpu_seconds(), time.monotonic()
        # The same connections and requests in all, whatever the number of instances
        runs = [benchmark(paths, port, op, pipeline, connections // count, requests // count, keys, threads) for port in servers.ports]
        ops = sum(requests_per_second(run) for run in runs)
        seconds = time.monotonic() - started
        cpu = servers.cpu_seconds() - cpu_before
        # Only the clients end in between, so the change is theirs
        client = (client_cpu_seconds() - client_before) / seconds
        could = min(threads * count, len(cpu_list(CLIENT_CPUS)))
        return {"ops": ops, "cpu_us_per_op": cpu * 1e6 / requests, "server_cpus": cpu / seconds, "client_cpus": client,
                "client_limited": client >= CLIENT_BUSY * could, "started_ns": int(started * 1e9), "seconds": seconds}
    finally:
        servers.stop()


def open_loop(paths, config, rate, seconds, out):
    servers = Servers(paths, config, False)
    try:
        json_path = out / f"open-{config[0]}-{config[1]}-{config[2]}-{rate}.json"
        ports = ",".join(str(p) for p in servers.ports)
        done = subprocess.run(["taskset", "-c", CLIENT_CPUS, str(paths.loadgen), "--ports", ports, "--rate", str(rate),
                               "--connections", "64", "--threads", "2", "--duration", str(seconds), "--warmup", "2",
                               "--keyspace", str(KEYS), "--set-ratio", "0.1", "--json", str(json_path)],
                              capture_output=True, text=True, timeout=seconds + 120)
        return done.stdout
    finally:
        servers.stop()


def main():
    global SERVER_CPUS, CLIENT_CPUS
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--builds", default=str(HOME / "mr-dev/quiet-builds"))
    parser.add_argument("--tools", default=str(HOME / "mr-dev"))
    parser.add_argument("--trial", action="store_true", help="one of everything, briefly, to check that it all runs")
    parser.add_argument("--server-cpus", default="0-7", help="the servers get the last 1, 2, 4 and 8 of them")
    parser.add_argument("--client-cpus", default=CLIENT_CPUS)
    parser.add_argument("--redis-benchmark", default="/usr/bin/redis-benchmark")
    parser.add_argument("--redis7", default="/usr/bin/redis-server")
    parser.add_argument("--redis8", help="default: under --tools, like --valkey")
    parser.add_argument("--valkey")
    parser.add_argument("--longer", type=int, default=1, help="times the usual requests: redis-benchmark rounds a run's time up to 250 ms, which matters in a run of 2 s")
    parser.add_argument("--peak-only", action="store_true", help="without part 2 and the ring")
    args = parser.parse_args()
    SERVER_CPUS, CLIENT_CPUS = sorted(cpu_list(args.server_cpus)), args.client_cpus
    if set(SERVER_CPUS) & cpu_list(CLIENT_CPUS):
        parser.error("the servers and the clients share CPUs")
    allow_open_files()
    paths = Paths(pathlib.Path(args.builds), pathlib.Path(args.tools), args.redis_benchmark, args.redis7, args.redis8, args.valkey)
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    chosen = configs()
    workloads = WORKLOADS
    scale = 1
    if args.trial:
        args.rounds, scale = 1, 10
        wanted = {("kosh", 4, 0), ("locked", 2, 0), ("redis8", 4, 3), ("valkey", 4, 3), ("nredis", 2, 0), ("kosh-main", 1, 0), ("redis7", 1, 0)}
        chosen = [c for c in chosen if c in wanted]
        workloads = [WORKLOADS[0], WORKLOADS[3]]

    cells = [(config, workload) for config in chosen for workload in workloads
             if not (config[0] == "locked" and workload[4])]        # the locked map is compared with the AOF off
    print(f"{len(cells)} cells, {args.rounds} rounds", flush=True)
    print("load before:", open("/proc/loadavg").read().strip(), flush=True)
    raw = open(out / "peak.jsonl", "w")
    results = {}
    for round_ in range(args.rounds):
        shift = round_ * 7 % len(cells)
        for config, workload in cells[shift:] + cells[:shift]:
            try:
                cell = peak_cell(paths, config, workload, scale, args.longer)
            except Exception as error:      # one failure mustn't cost the session
                print(f"FAILED {label(config)} {workload}: {error}", flush=True)
                raw.write(json.dumps({"round": round_, "config": config, "workload": workload[:3], "aof": workload[4], "error": str(error)}) + "\n")
                raw.flush()
                continue
            results.setdefault((config, workload), []).append(cell["ops"])
            raw.write(json.dumps({"round": round_, "config": config, "workload": workload[:3], "aof": workload[4], **cell}) + "\n")
            raw.flush()
            print(f"round {round_} {label(config)}: {workload[0]} P={workload[1]} aof={workload[4]}: {cell['ops']:,.0f}"
                  + (" (the client was busy)" if cell["client_limited"] else ""), flush=True)

    print("\nmedian ops/s (fastest - slowest)", flush=True)
    lines = []
    for (config, workload), values in results.items():
        lines.append(f"{label(config):32} {workload[0]} P={workload[1]:<2} aof={'on ' if workload[4] else 'off'}: "
                     f"{statistics.median(values):>10,.0f}  ({min(values):,.0f} - {max(values):,.0f})")
    (out / "peak-summary.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines), flush=True)

    if args.peak_only:
        print("DONE", flush=True)
        return

    # Part 2: open loop, at 20,000 req/s and at 50% and 90% of each server's GET peak at pipeline 1
    print("\n== open loop", flush=True)
    latency_configs = [c for c in chosen if c[1] in (1, 4, 8) and c[0] in ("kosh", "redis8", "valkey", "nredis") and (not c[2] or c[2] == c[1])]
    with open(out / "open-loop.txt", "w") as text:
        for config in latency_configs:
            values = results.get((config, WORKLOADS[0]))
            peak = statistics.median(values) if values else 40000
            for rate in (20000, int(peak * 0.5), int(peak * 0.9)):
                header = f"\n### {label(config)}: {rate} req/s (peak {peak:,.0f})\n"
                try:
                    body = open_loop(paths, config, rate, 4 if args.trial else 10, out)
                except Exception as error:
                    body = f"FAILED: {error}\n"
                text.write(header + body)
                text.flush()
                print(header.strip(), flush=True)

    print("\n== ring_bench", flush=True)
    ring = subprocess.run([str(paths.ring), "--rounds", "3" if args.trial else "15", "--ms", "300"], stdout=subprocess.PIPE, text=True)
    (out / "ring_bench.txt").write_text(ring.stdout)
    print(ring.stdout, flush=True)
    print("load after:", open("/proc/loadavg").read().strip(), flush=True)
    print("DONE", flush=True)


if __name__ == "__main__":
    main()
