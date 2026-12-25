#!/usr/bin/env python3
"""The two published speed benchmarks again, on native Linux: were their results
a property of the servers, or of WSL2?

  clock, health, repeat    calibrate.py's checks of the machine
  one_core   bench.py: Kosh and Redis 7.0.15 on one core, pipeline 16
             (published in bench/results/after-memory-fixes)
  scaling    shard_bench.py: 1, 2 and 4 cores against one locked map, Redis 8
             and Valkey with io-threads, and separate Redis processes
             (published in bench/results/shard-per-core)

Decided before the first run:
  - Every number is published, also where a claim doesn't hold any more.
  - The workloads, connections and rounds are those of the published runs. A run
    has 4 times the requests on one core and 8 times in the scaling part: this
    machine answers them faster, and redis-benchmark rounds the time of a run up
    to 250 ms.
  - Every CPU has a fixed clock, as in LoadLab's other studies. The laptop's own
    decisions made identical runs differ by more than the servers do.
  - No 8 cores: the laptop has 4 fast ones, and the slow ones are the client's.
  - The live system keeps files in memory, so "AOF on" means a file in RAM. Those
    rows show the server's work for the log, never a disk's.
  - Kosh is today's. A changed ratio can come from the machine or from what was
    changed in Kosh since, and this can't tell which.
  - Native numbers aren't put into one table or ratio with WSL2's.

Changed after the first run (2026-12-24), in which every cell with 1,600
connections failed on the terminal's limit of 1,024 open files:
  - shard_bench.py raises that limit, and has 8 times the requests instead of 4:
    at 4, a run took as little as 2.5 s.
  - A client counts as full from 85% of its CPU time instead of 90%: at 88%, four
    different servers had all given the same number.
  - The server's clock is kept for every run and shown. The CPU itself chooses
    1,800 or 2,000 MHz by the kind of work, so it can differ between servers.

Usage: native.py --out DIR --engines DIR [--build DIR]      about 80 minutes
       native.py --out DIR --engines DIR --quick --server-cpus 0-3 --generator-cpus 8-14
                                      tries out the script; its numbers mean nothing
--engines holds what sitting.sh put there: get_engines.sh's servers, and Kosh's
older versions in builds/. Output and exit status as calibrate.py.
"""

import csv
import json
import pathlib
import signal
import statistics
import subprocess
import sys
import threading
import time

import calibrate
import engines
import run
from benchlib import REPO_ROOT
from report import percent, table

BENCH = REPO_ROOT / "bench"
LONGER = {"one_core": 4, "scaling": 8}
ROUNDS = 3
CLOCK_FELL = 0.02       # part of the seconds that may be below the reference before it is a finding


# ---------------------------------------------------------------- what the benchmarks wrote

def clock_during(samples, start, seconds):
    """The median clock of the server in a run. Of its CPUs the fastest speaks for
    it: the others may have nothing to do. `samples`: [(time, {CPU: MHz})]"""
    seen = [max(mhz.values()) for t, mhz in samples if start <= t < start + seconds and mhz]
    return round(statistics.median(seen)) if seen else None


def middle(values):
    known = [v for v in values if v is not None]
    return round(statistics.median(known)) if known else None


def pairs(rows, samples=()):
    """Kosh against Redis from bench.py's CSV: each run of one next to the
    other's of the same round. {(aof, test): what was found}"""
    runs = {}
    for r in rows:
        # CPU time per request: throughput alone also depends on the client
        cpu = float(r["server_cpu_pct"]) / 100 * float(r["seconds"])
        runs.setdefault((r["aof"], r["test"]), {}).setdefault(r["run"], {})[r["server"]] = {"rps": float(r["rps"]), "cpu": cpu, "client": float(r["client_cpu_pct"]) / 100,
                                                                                          "mhz": clock_during(samples, float(r["started_s"]), float(r["seconds"]))}
    found = {}
    for key, rounds in runs.items():
        both = [(r["kosh"], r["redis"]) for r in rounds.values() if len(r) == 2]
        if not both:
            continue
        medians = {name: statistics.median(pair[i]["rps"] for pair in both) for i, name in enumerate(("kosh", "redis"))}
        found[key] = {
            **medians, "ratio": medians["kosh"] / medians["redis"], "rounds": len(both),
            "kosh_ahead_in": sum(k["rps"] > r["rps"] for k, r in both),
            # Every run has the same number of requests, so this is CPU per request too
            "cpu_ratio": statistics.median(k["cpu"] / r["cpu"] for k, r in both),
            "client_cpus": max(c["client"] for pair in both for c in pair),
            "mhz": [middle(pair[i]["mhz"] for pair in both) for i in range(2)]}
    return found


def cells(lines, samples=()):
    """shard_bench.py's peak.jsonl: {(workload, server, cores): the cell}. Of the
    io-threads tried the best counts, as in the published table."""
    runs = {}
    for r in lines:
        name, cores, io = r["config"]
        op, pipeline = r["workload"][:2]
        workload = f"{op}, pipeline {pipeline}" + (", AOF in RAM" if r["aof"] else "")
        runs.setdefault((workload, name, cores), {}).setdefault(io, []).append(r)
    found = {}
    for key, by_io in runs.items():
        tried = []
        for io, mine in by_io.items():
            good = [r for r in mine if "error" not in r]
            if good:
                tried.append({"ops": statistics.median(r["ops"] for r in good), "low": min(r["ops"] for r in good), "high": max(r["ops"] for r in good),
                              "rounds": len(good), "failed": len(mine) - len(good), "io_threads": io,
                              "cpu_us_per_op": statistics.median(r["cpu_us_per_op"] for r in good),
                              # One round in which the client was full is enough to doubt the median
                              "client_limited": any(r["client_limited"] for r in good),
                              "mhz": middle(clock_during(samples, r["started_ns"] / 1e9, r["seconds"]) for r in good)})
        found[key] = max(tried, key=lambda t: t["ops"]) if tried else None
    return found


def fallen(samples, reference):
    """The part of the seconds in which even the fastest server CPU was below its clock"""
    known = [mhz for _, mhz in samples if mhz]
    return sum(not calibrate.is_held(max(mhz.values()), reference) for mhz in known) / len(known) if known else None


# ---------------------------------------------------------------- the study

class NativeStudy(calibrate.Calibration):
    STAGES = ("clock", "health", "repeat", "one_core", "scaling")

    def __init__(self, *args):
        super().__init__(*args)
        self.clocks = {}

    @staticmethod
    def add_options(parser):
        parser.add_argument("--engines", required=True, help="the directory with the other servers")

    def program(self, *parts):
        path = pathlib.Path(self.args.engines, *parts).resolve()
        if not path.exists():
            raise RuntimeError(f"there is no {path}")
        return path

    def benchmark(self, stage, argv, cpus):
        """Runs one of the scripts to its end, and watches the clock of the server's `cpus` meanwhile"""
        samples, over = [], threading.Event()

        def watch():
            while not over.wait(1):
                samples.append((time.monotonic(), engines.clocks_mhz(cpus)))
        for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(s, run.on_signal)
        watcher = threading.Thread(target=watch, daemon=True)
        print(" ".join(map(str, argv)), flush=True)
        # A session of its own: a Ctrl-C reaches only this program, which passes it on once
        process = subprocess.Popen([sys.executable, *map(str, argv)], start_new_session=True)
        watcher.start()
        try:
            code = process.wait()
        except run.Interrupted:
            process.send_signal(signal.SIGINT)      # it stops its servers
            try:
                process.wait(timeout=60)
            except subprocess.TimeoutExpired:
                process.kill()
            raise
        finally:
            over.set()
            watcher.join()
            self.clocks[stage] = samples
            (self.out / f"{stage}-clock.json").write_text(json.dumps(samples), encoding="utf-8")
        self.summary["stages"].setdefault(stage, {})["clock_seconds"] = len(samples)
        if code != 0:
            raise RuntimeError(f"{pathlib.Path(argv[0]).name} ended with {code}")
        reference = (self.summary["clock_reference"] or {}).get("server")
        part = fallen(samples, reference) if reference else None
        return True if part is None else self.check(f"clock: during {stage}", part <= CLOCK_FELL, f"lower in {percent(part)} of the seconds",
                                                    f"below {reference:,} MHz in at most {CLOCK_FELL:.0%}")

    def one_core(self):
        out = self.out / "one-core"
        redis = self.program("redis-7.0.15", "src")
        server, clients = self.server_cpus[-1], self.server_cpus[-3:-1]     # fast cores for the client too, as it does as much work
        same_clock = self.benchmark("one_core", [
            BENCH / "bench.py", "--out", out, "--build-dir", self.args.build, "--pipelines", 16, "--runs", 1 if self.args.quick else ROUNDS,
            "--pipelined-requests", 50_000 if self.args.quick else 5_000_000 * LONGER["one_core"],
            "--server-cpu", server, "--client-cpus", calibrate.as_cpus(clients),
            "--redis-server", redis / "redis-server", "--redis-benchmark", redis / "redis-benchmark"], [server])     # not the clients' clock
        with open(out / "throughput-runs.csv", newline="", encoding="utf-8") as f:
            found = pairs(csv.DictReader(f), self.clocks.get("one_core", ()))
        self.summary["stages"]["one_core"]["rows"] = [{"aof": aof, "test": test, **r} for (aof, test), r in found.items()]
        return same_clock

    def scaling(self):
        out = self.out / "scaling"
        redis = self.program("redis-7.0.15", "src")
        same_clock = self.benchmark("scaling", [
            BENCH / "shard_bench.py", "--out", out, "--builds", self.program("builds"), "--tools", self.program("."),
            "--redis8", self.program("redis-8.10.3", "src", "redis-server"), "--valkey", self.program("valkey-8.1.11", "src", "valkey-server"),
            "--redis7", redis / "redis-server", "--redis-benchmark", redis / "redis-benchmark", "--rounds", ROUNDS, "--peak-only",
            "--server-cpus", calibrate.as_cpus(self.server_cpus), "--client-cpus", calibrate.as_cpus(self.generator_cpus),
            *(["--trial"] if self.args.quick else ["--longer", LONGER["scaling"]])], self.server_cpus)
        with open(out / "peak.jsonl", encoding="utf-8") as f:
            found = cells(map(json.loads, f), self.clocks.get("scaling", ()))
        rows = [{"workload": w, "server": s, "cores": c, **(cell or {"ops": None})} for (w, s, c), cell in found.items()]
        self.summary["stages"]["scaling"]["rows"] = rows
        failed = sum(r.get("failed", 0) for r in rows) + sum(r["ops"] is None for r in rows)
        return self.check("scaling: every run gave a result", not failed, f"{failed} failed", "0 failed") and same_clock

    def markdown(self):
        return "\n\n".join([super().markdown().replace("# Calibration", "# The published benchmarks on native Linux", 1).rstrip("\n"),
                            *sections(self.summary["stages"])]) + "\n"


# ---------------------------------------------------------------- the summary

def sections(stages):
    out = []
    rows = stages.get("one_core", {}).get("rows")
    if rows:
        out += ["## One core, against Redis 7.0.15, pipeline 16",
                "Medians. *AOF on* writes to a file in RAM. The client has 2 CPUs.",
                table(["Test", "AOF", "Kosh req/s", "Redis req/s", "Kosh / Redis", "Kosh ahead in", "CPU per request, Kosh / Redis", "Client's CPUs, most", "Server's clock, Kosh / Redis"],
                      [(r["test"], r["aof"], f"{r['kosh']:,.0f}", f"{r['redis']:,.0f}", f"{r['ratio']:.2f}×", f"{r['kosh_ahead_in']} of {r['rounds']}",
                        f"{r['cpu_ratio']:.2f}×", f"{r['client_cpus']:.1f}", " / ".join("–" if m is None else f"{m:,}" for m in r["mhz"]))
                       for r in rows], "llrrrrrrr")]
    rows = stages.get("scaling", {}).get("rows")
    if rows:
        cores = sorted({r["cores"] for r in rows})
        out += ["## Cores", "Thousands of requests per second, the median. \\* The client was nearly full in at least one round, so the server may be faster."]
        for workload in dict.fromkeys(r["workload"] for r in rows):
            mine = {(r["server"], r["cores"]): r for r in rows if r["workload"] == workload}

            def shown(server, n):
                r = mine.get((server, n))
                return "–" if r is None else "failed" if r["ops"] is None else f"{r['ops'] / 1000:,.0f}" + ("\\*" if r["client_limited"] else "")
            out += [f"**{workload}**", table(["Server", *(f"{n} core{'s' if n > 1 else ''}" for n in cores)],
                                             [(s, *(shown(s, n) for n in cores)) for s in dict.fromkeys(s for s, _ in mine)], "l" + "r" * len(cores))]
        known = [r for r in rows if r["ops"] is not None and r["mhz"]]
        if known:
            usual = statistics.mode(r["mhz"] for r in known)
            others = [r for r in known if abs(r["mhz"] - usual) > usual * calibrate.CLOCK_WITHIN]
            out.append(f"The server usually ran at {usual:,} MHz" + (", but not in these, which can't be compared with the others:\n\n" if others else " in every cell.")
                       + "\n".join(f"- {r['workload']}, {r['server']}, {r['cores']}: {r['mhz']:,} MHz" for r in others))
    return out


if __name__ == "__main__":
    sys.exit(calibrate.main(NativeStudy, "Runs the published speed benchmarks natively."))
