#!/usr/bin/env python3
"""Runs a LoadLab scenario: starts each server, loads it, and keeps everything
that was seen, in one directory that the analysis reads later.

For every run: a new server on its own CPUs, every key written, the server's
counters, the load while the server's CPU time per thread is sampled once a
second, the counters again, and the server stopped. The runner doesn't judge
latency. It only says whether a run is evidence at all: "ok", "invalid" (it
finished, but keys were missing or evicted), "failed", or "interrupted". Runs
that aren't "ok" stay in the bundle.

  OUT/manifest.json       the scenario with its defaults filled in, and the runs planned
  OUT/environment.json    the machine, the binaries' checksums, the commit
  OUT/runs/<id>/          result.json, status.json, and what each program printed

Usage:
  run.py scenarios/smoke.json --dry-run
  run.py scenarios/smoke.json --out DIR [--build build] [--redis redis-server]
  run.py FILE --out DIR --engines kosh-4 --rates 220000,240000     a closer look at part of it

Exit status: 0 every run is ok, 1 some aren't, 2 nothing was started, 3 a process
couldn't be stopped, 130 interrupted.
Linux only; Python's standard library only.
"""

import argparse
import json
import os
import pathlib
import shutil
import signal
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import engines
import environment
import manifest
from benchlib import REPO_ROOT, cpu_list, describe_exit, pinned

RESULT_SCHEMA_VERSION = 1
ALLOWED_CPUS = os.sched_getaffinity(0)      # before this program restricts itself


class Interrupted(BaseException):
    """SIGINT, SIGTERM or SIGHUP. Not an Exception: nothing that handles a failed run may swallow it"""


def write_json(path, value):
    path.write_text(json.dumps(value, indent=1) + "\n", encoding="utf-8")


def generator_argv(binary, scenario, engine, ports, rate):
    argv = [str(binary), "--ports", ",".join(map(str, ports)), "--duration", str(scenario["duration_s"]),
            "--warmup", str(scenario["warmup_s"]), "--drain", str(scenario["drain_s"]),
            "--seed", str(scenario["seed"]), "--deadline-us", str(scenario["deadline_us"])]
    for c in scenario["classes"]:
        options = {"rate": manifest.class_rate(c, rate), "conns": c["connections"], "threads": c["threads"],
                   "keys": c["keys"], "size": c["value_size"], "set": c["set_ratio"], "arrivals": c["arrivals"],
                   "dist": "uniform" if c["zipf_s"] is None else f"zipf:{c['zipf_s']}"}
        if c["tag"]:
            options["tag"] = c["tag"]
        if c["shift_by"] is not None:
            options.update({"shift-at": c["shift_at_s"], "shift-by": c["shift_by"]})
        argv += ["--class", c["name"] + ":" + ",".join(f"{k}={v}" for k, v in options.items())]
    return argv


def generate(argv, engine, directory, name, time_limit, each_second=None):
    """Runs kosh-loadgen to its end and returns its exit code"""
    with open(directory / f"{name}-stdout.log", "wb") as out, open(directory / f"{name}-stderr.log", "wb") as err:
        process = engines.Process(pinned(engine["generator_cpus"], argv), directory, out, err)
    started = time.monotonic()
    beat = 1
    while True:
        # The next whole second since the start, so that the samples don't drift
        try:
            process.popen.wait(timeout=max(0.0, started + beat - time.monotonic()))
            break
        except subprocess.TimeoutExpired:
            beat += 1
        if each_second:
            each_second()
        if time.monotonic() - started > time_limit:
            process.stop()
            raise engines.RunFailed(f"kosh-loadgen ({name}) didn't finish within {time_limit} s")
    code = process.stop()
    # 3 means that it measured, and some requests failed or weren't answered
    if code not in (0, 3):
        said = (directory / f"{name}-stderr.log").read_text(errors="replace").strip().splitlines()
        raise engines.RunFailed(f"kosh-loadgen ({name}): {describe_exit(code)}: {said[-1] if said else 'it said nothing'}")
    return code


def broken_setup(scenario, before, after):
    """Why this run can't be evidence, whatever its latencies are"""
    found = []
    expected = sum(c["keys"] for c in scenario["classes"])
    keys = sum(i["keys"] for i in before)
    if keys != expected:
        found.append(f"{keys} keys after the prefill, not {expected}")
    for counter, what in (("evicted_keys", "keys were evicted"), ("expired_keys", "keys expired")):
        count = sum(i[counter] for i in after)
        if count:
            found.append(f"{count} {what}")
    misses = sum(a["keyspace_misses"] - b["keyspace_misses"] for a, b in zip(after, before))
    if misses:
        found.append(f"{misses} reads found no key, though every key was written first")
    return found


def one_run(scenario, engine, planned, binaries, directory):
    """Everything of one run. Returns the reasons it isn't valid."""
    with tempfile.TemporaryDirectory(prefix="kosh-loadlab-") as data_dir:
        servers = engines.Servers(engine, binaries[engine["kind"]], data_dir, directory)
        try:
            servers.start()
            argv = generator_argv(binaries["kosh-loadgen"], scenario, engine, servers.ports, planned["rate"])
            generate([*argv, "--prefill-only"], engine, directory, "prefill", 600)

            before = servers.info("before")
            threads = servers.threads()
            samples = []
            server_cpus = sorted(cpu_list(engine["server_cpus"]))
            all_cpus = server_cpus + sorted(cpu_list(engine["generator_cpus"]))

            def sample():
                clocks = engines.clocks_mhz(all_cpus)
                server = [clocks[str(c)] for c in server_cpus if str(c) in clocks]
                samples.append({"t_ns": time.monotonic_ns(), "ticks": servers.cpu_ticks(),
                                "mhz": round(sum(server) / len(server)) if server else None, "mhz_by_cpu": clocks})

            json_path = directory / "loadgen.json"
            argv += ["--no-prefill", "--json", str(json_path)]
            sample()
            exit_code = generate(argv, engine, directory, "loadgen",
                                 scenario["warmup_s"] + scenario["duration_s"] + scenario["drain_s"] + 60, sample)
            sample()
            servers.check_alive()
            after = servers.info("after")

            measured = json.loads(json_path.read_text())
            json_path.unlink()      # it is in the result
            write_json(directory / "result.json", {
                "schema_version": RESULT_SCHEMA_VERSION, "scenario": scenario["name"], **planned,
                "engine_kind": engine["kind"],
                "server_commands": [p.argv for p in servers.processes],
                "generator_command": pinned(engine["generator_cpus"], argv),
                "generator_exit_code": exit_code,
                "counters_before": before, "counters_after": after,
                "server_threads": [{"pid": pid, "tid": tid, "name": name} for pid, tid, name in threads],
                "cpu_samples": samples,
                "loadgen": measured,
            })
            return broken_setup(scenario, before, after)
        finally:
            engines.stop_everything()


def supervised_run(scenario, engine, planned, binaries, directory):
    """one_run, with its outcome written down however it ends. Returns the status."""
    directory.mkdir()
    status = {"status": "running", "reasons": [], "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    write_json(directory / "status.json", status)      # stays, if the runner itself is killed
    try:
        reasons = one_run(scenario, engine, planned, binaries, directory)
        status.update(status="invalid" if reasons else "ok", reasons=reasons)
    except Interrupted:
        status.update(status="interrupted", reasons=["the runner was told to stop"])
        raise
    except engines.CleanupFailed as error:
        status.update(status="failed", reasons=[f"clean-up: {error}"])
        raise
    except Exception as error:      # one bad run mustn't cost the sitting
        status.update(status="failed", reasons=[f"{type(error).__name__}: {error}"])
    finally:
        status["ended_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        write_json(directory / "status.json", status)
    return status


def narrowed(scenario, only, rates):
    """The scenario with only some engines or other rates. It is checked again
    and saved in the bundle as it was run."""
    if only:
        wanted = only.split(",")
        known = [e["name"] for e in scenario["engines"]]
        for name in wanted:
            if name not in known:
                raise manifest.ManifestError(f"--engines: there is no '{name}' (known: {', '.join(known)})")
        scenario["engines"] = [e for e in scenario["engines"] if e["name"] in wanted]
    if rates:
        try:
            scenario["rates"] = [int(r) for r in rates.split(",")]
        except ValueError:
            raise manifest.ManifestError("--rates must be whole numbers, such as 100000,125000") from None
        for e in scenario["engines"]:
            e["rates"] = scenario["rates"]
    return manifest.recheck(scenario)


def find_binaries(scenario, build, redis):
    """{name: path}, for the kinds of server this scenario needs"""
    wanted = {"kosh-loadgen": str(pathlib.Path(build) / "kosh-loadgen")}
    for kind in {e["kind"] for e in scenario["engines"]}:
        wanted[kind] = str(pathlib.Path(build) / "kosh-server") if kind == "kosh" else redis
    found = {name: shutil.which(path) for name, path in wanted.items()}
    for name, path in found.items():
        if path is None:
            raise manifest.ManifestError(f"no program at {wanted[name]} (see --build and --redis)")
    # Links stay as they are: Ubuntu's redis-server is one to redis-check-rdb, which
    # goes by the name it is called with
    return {name: pathlib.Path(path).absolute() for name, path in found.items()}


def describe_plan(scenario, runs):
    total = manifest.seconds(scenario)
    lines = [f"{scenario['name']}: {scenario['question']}",
             f"{len(runs)} runs, about {total // 60} min {total % 60} s and the time to write the keys"]
    return "\n".join(lines + [f"  {r['id']}" for r in runs])


def prepare_output(path):
    out = pathlib.Path(path).resolve()
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise manifest.ManifestError(f"{out} isn't an empty directory: results are never overwritten")
    out.mkdir(parents=True, exist_ok=True)
    return out


def on_signal(number, frame):
    # Once: a second Ctrl-C mustn't break off the clean-up that the first one began
    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(s, signal.SIG_IGN)
    raise Interrupted()


def add_program_options(parser):
    parser.add_argument("--build", default=str(REPO_ROOT / "build"), help="where kosh-server and kosh-loadgen are")
    parser.add_argument("--redis", default="redis-server", help="the redis-server to use")


def run_bundle(scenario, out, build, redis):
    """Runs a checked scenario into the directory `out`. Returns the exit status."""
    try:
        runs = manifest.plan(scenario)
        binaries = find_binaries(scenario, build, redis)
        used = set()
        for e in scenario["engines"]:
            used |= cpu_list(e["server_cpus"]) | cpu_list(e["generator_cpus"])
        missing = used - environment.online_cpus()
        if missing:
            raise manifest.ManifestError(f"this machine has no CPU {', '.join(map(str, sorted(missing)))} online")
        out = prepare_output(out)
        (out / "runs").mkdir()
    except manifest.ManifestError as error:
        print(f"run.py: {error}", file=sys.stderr)
        return 2

    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(s, on_signal)
    by_name = {e["name"]: e for e in scenario["engines"]}
    counts = {}
    try:
        about = environment.describe(binaries, build, sorted(used))
        about["warnings"] = environment.warnings(scenario, about)
        write_json(out / "environment.json", about)
        write_json(out / "manifest.json", {"schema_version": 1, "scenario": scenario, "runs": runs})
        for warning in about["warnings"]:
            print(f"WARNING: {warning}", flush=True)
        # The runner stays off the CPUs being measured, if any are left
        spare = ALLOWED_CPUS - used
        if spare:
            os.sched_setaffinity(0, spare)
        for i, planned in enumerate(runs):
            status = supervised_run(scenario, by_name[planned["engine"]], planned, binaries, out / "runs" / planned["id"])
            counts[status["status"]] = counts.get(status["status"], 0) + 1
            print(f"[{i + 1}/{len(runs)}] {planned['id']}: {status['status']}"
                  + "".join(f"\n    {reason}" for reason in status["reasons"]), flush=True)
    except Interrupted:
        # Again, in case the signal broke off the clean-up after a run
        engines.stop_everything()
        print("run.py: interrupted; every server was stopped", file=sys.stderr)
        return 130
    except engines.CleanupFailed as error:
        print(f"run.py: stopping here, as the machine isn't clean any more: {error}", file=sys.stderr)
        return 3
    print(", ".join(f"{n} {status}" for status, n in sorted(counts.items())), "-", out)
    return 0 if set(counts) == {"ok"} else 1


def main():
    parser = argparse.ArgumentParser(description="Runs a LoadLab scenario.")
    parser.add_argument("scenario")
    parser.add_argument("--out", help="a new or empty directory for the results")
    parser.add_argument("--dry-run", action="store_true", help="check the scenario, print the plan, start nothing")
    add_program_options(parser)
    parser.add_argument("--engines", help="only these, comma-separated")
    parser.add_argument("--rates", help="these rates instead of the file's, comma-separated")
    args = parser.parse_args()
    try:
        scenario = manifest.load(args.scenario)
        if args.engines or args.rates:
            scenario = narrowed(scenario, args.engines, args.rates)
        if not args.out and not args.dry_run:
            raise manifest.ManifestError("--out is needed, unless it is a --dry-run")
    except manifest.ManifestError as error:
        print(f"run.py: {error}", file=sys.stderr)
        return 2
    if args.dry_run:
        print(describe_plan(scenario, manifest.plan(scenario)))
        return 0
    return run_bundle(scenario, args.out, args.build, args.redis)


if __name__ == "__main__":
    sys.exit(main())
