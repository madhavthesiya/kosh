#!/usr/bin/env python3
"""Three questions left open by earlier LoadLab changes, answered in the same
sitting as the calibration because they need native Linux too.

  smoke         does scenarios/smoke.json work here, not only on WSL2?
  instructions  what do the per-thread counters of INFO threads cost, in user
                instructions per request, on 1 and on 4 threads? Compared with
                the commit before them, built with the same flags.
  large         does a class of 256 KiB values make the small class's generator
                late? Pass mark, fixed beforehand: at p99 it stays within a
                tenth of the 5 ms deadline in every run.

Usage: extras.py --out DIR --before BUILD_DIR [--build DIR] [--redis PATH] [--quick]
                 [--server-cpus 0-3 --generator-cpus 8-13]
Exit status: 0 done, 1 something failed or missed its mark, 2 nothing was
started, 130 interrupted.
"""

import argparse
import copy
import json
import pathlib
import signal
import statistics
import subprocess
import sys
import tempfile
import time

LOADLAB = pathlib.Path(__file__).resolve().parents[4] / "bench" / "loadlab"
sys.path[:0] = [str(LOADLAB), str(LOADLAB.parent)]

import analyze
import calibrate
import engines
import environment
import manifest
import run
from benchlib import cpu_list
from report import duration, table


def scenario(name, question, server_cpus, generator_cpus, threads, rate, seconds, repeats, quick, extra_class=None):
    keys = 1000 if quick else 100_000
    small = {"name": "small", "share": 1, "connections": 64, "threads": 4, "keys": keys, "value_size": 64, "set_ratio": 0.1}
    engine = {"name": f"kosh-{threads}", "kind": "kosh", "threads": threads,
              "server_cpus": calibrate.as_cpus(server_cpus[-threads:]), "generator_cpus": calibrate.as_cpus(generator_cpus)}
    return manifest.check({"schema_version": 1, "name": name, "question": question, "seed": calibrate.SEED,
                           "deadline_us": calibrate.DEADLINE_US, "warmup_s": 1, "duration_s": seconds, "drain_s": 3,
                           "repeats": repeats, "rates": [rate], "classes": [small, *([extra_class] if extra_class else [])],
                           "engines": [engine]})


def smoke(args, out):
    s = copy.deepcopy(manifest.load(LOADLAB / "scenarios" / "smoke.json"))
    for e in s["engines"]:
        e.update(server_cpus=calibrate.as_cpus(args.server[-2:]), generator_cpus=calibrate.as_cpus(args.generator))
    code = run.run_bundle(manifest.recheck(s), out / "smoke", args.build, args.redis)
    if code == 130:
        raise run.Interrupted()
    analyze.write(analyze.analyze([out / "smoke"]), out / "smoke")
    return code == 0, "Every run of the smoke scenario was ok." if code == 0 else "Some runs of the smoke scenario weren't ok."


def counted(text, event):
    """The sum of an event in the output of `perf stat -x,`. Processors with two
    kinds of cores have a line for each kind, and one may not have counted."""
    total = None
    for line in text.splitlines():
        fields = line.split(",")
        if len(fields) > 2 and event in fields[2]:
            try:
                total = (total or 0) + float(fields[0])
            except ValueError:
                pass            # <not counted> or <not supported>
    return total


def instructions_of_one_run(args, s, build, directory, event):
    """(the event, commands) while one load runs"""
    directory.mkdir(parents=True)
    engine = s["engines"][0]
    with tempfile.TemporaryDirectory(prefix="kosh-loadlab-") as data:
        servers = engines.Servers(engine, build / "kosh-server", data, directory)
        try:
            servers.start()
            argv = run.generator_argv(pathlib.Path(args.build) / "kosh-loadgen", s, engine, servers.ports, s["rates"][0])
            run.generate([*argv, "--prefill-only"], engine, directory, "prefill", 120)
            before = servers.info("before")
            with open(directory / "perf.log", "wb") as log:
                perf = engines.Process(["perf", "stat", "-x,", "-e", event, "-o", str(directory / "perf.csv"),
                                        "-p", str(servers.processes[0].pid)], directory, log)
            time.sleep(0.5)     # until it has attached
            if perf.exit_code() is not None:
                raise engines.RunFailed(f"perf: {(directory / 'perf.log').read_text(errors='replace').strip()[:300]}")
            run.generate([*argv, "--no-prefill"], engine, directory, "loadgen", 120)
            perf.popen.send_signal(signal.SIGINT)       # it prints its counts and ends
            perf.popen.wait(timeout=20)
            perf.stop()
            after = servers.info("after")
            total = counted((directory / "perf.csv").read_text(), event.split(":")[0])
            if total is None:
                raise engines.RunFailed(f"perf counted no {event}: {(directory / 'perf.csv').read_text().strip()[-300:]}")
            return total, after[0]["total_commands_processed"] - before[0]["total_commands_processed"]
        finally:
            engines.stop_everything()


def instructions(args, out):
    builds = {"before": pathlib.Path(args.before).resolve(), "after": pathlib.Path(args.build).resolve()}
    event, rounds, seconds = args.event, *((1, 1) if args.quick else (5, 5))
    many = len(args.server)
    found = {(which, threads): [] for threads in (1, many) for which in builds}
    for i in range(rounds):
        for threads, rate in ((1, 50_000), (many, 100_000)):
            s = scenario("instructions", "?", args.server, args.generator, threads, 2000 if args.quick else rate, seconds, 1, args.quick)
            for which in sorted(builds, reverse=bool(i % 2)):
                total, commands = instructions_of_one_run(args, s, builds[which], out / "instructions" / f"{threads}-{which}-{i + 1}", event)
                found[which, threads].append(total / commands)
                print(f"{threads} thread(s), {which}, run {i + 1}: {total / commands:,.1f} per request", flush=True)
    rows, result = [], []
    for threads in (1, many):
        b, a = (found[which, threads] for which in ("before", "after"))
        change = statistics.median(a) / statistics.median(b) - 1
        rows.append((threads, *(f"{statistics.median(v):,.0f} ({min(v):,.0f} – {max(v):,.0f})" for v in (b, a)), f"{change:+.2%}"))
        result.append({"threads": threads, "before": b, "after": a, "change_of_medians": change})
    run.write_json(out / "instructions" / "result.json", {"schema_version": 1, "event": event, "runs": result})
    return True, (f"`{event}` per request, median (lowest – highest) of {rounds}:\n\n"
                  + table(["Threads", "Before", "After", "Change"], rows, "rrrr"))


def large(args, out):
    big = {"name": "large", "rate": 20 if args.quick else 400, "connections": 8, "threads": 2, "keys": 20 if args.quick else 1000,
           "value_size": 256 * 1024, "set_ratio": 0, "tag": "large", "judged": False}
    rows, passed = [], True
    for name, extra in (("small-only", None), ("small-and-large", big)):
        s = scenario(name, "Do large values delay the small class's generator?", args.server, args.generator, len(args.server),
                     2000 if args.quick else 100_000, 1 if args.quick else 10, 3, args.quick, extra)
        code = run.run_bundle(s, out / name, args.build, args.redis)
        if code == 130:
            raise run.Interrupted()
        result = analyze.analyze([out / name])
        analyze.write(result, out / name)
        runs = [r["classes"]["small"] for r in result["runs"] if r["classes"]]
        late = [r["generator_late_p99_ns"] for r in runs]
        on_time = code == 0 and all(r["generator_on_time"] for r in runs)
        passed = passed and on_time
        rows.append((name, " · ".join(map(duration, late)), "yes" if on_time else "**no**",
                     " · ".join(duration(r["percentiles_ns"]["p99"]) for r in runs)))
    return passed, table(["Traffic", "Small class's generator late, p99", "On time in every run", "Small p99"], rows, "lrlr")


def main():
    parser = argparse.ArgumentParser(description="Answers three open questions on native Linux.")
    parser.add_argument("--out", required=True)
    parser.add_argument("--before", required=True, help="a build of the commit before INFO threads")
    run.add_program_options(parser)
    parser.add_argument("--server-cpus")
    parser.add_argument("--generator-cpus")
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--event", default="instructions:u", help="what perf counts (a VM may only have task-clock)")
    args = parser.parse_args()
    try:
        found = run.find_binaries({"engines": [{"kind": "kosh"}, {"kind": "redis"}]}, args.build, args.redis)
        about = environment.describe(found, args.build, sorted(environment.online_cpus()))
        given = (args.server_cpus, args.generator_cpus)
        cpus = [sorted(cpu_list(c)) for c in given] if all(given) else calibrate.layout(about)
        if cpus is None:
            raise manifest.ManifestError("give --server-cpus and --generator-cpus")
        args.server, args.generator = cpus
        out = run.prepare_output(args.out)
    except manifest.ManifestError as error:
        print(f"extras.py: {error}", file=sys.stderr)
        return 2
    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(s, run.on_signal)
    code, page = 0, ["# Extras"]
    if args.quick:
        page.append("**A trial of the script (`--quick`): these numbers mean nothing.**")
    try:
        for question in (smoke, instructions, large):
            print(f"\n==== {question.__name__} ({time.strftime('%H:%M:%S')})", flush=True)
            try:
                passed, text = question(args, out)
            except engines.CleanupFailed:
                raise
            except (Exception, subprocess.SubprocessError) as error:    # the others may still work
                passed, text = False, f"Failed: {type(error).__name__}: {error}"
                print(text, file=sys.stderr, flush=True)
            code = code if passed else 1
            page += [f"## {question.__name__}: {'done' if passed else 'FAIL'}", text]
            (out / "summary.md").write_text("\n\n".join(page) + "\n", encoding="utf-8")
    except run.Interrupted:
        return 130
    print("\n" + "\n\n".join(page))
    return code


if __name__ == "__main__":
    sys.exit(main())
