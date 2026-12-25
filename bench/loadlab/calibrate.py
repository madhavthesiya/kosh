#!/usr/bin/env python3
"""Decides, before any study, whether this machine can measure today and with
how many server threads, then finds the capacity the studies start from.

  clock     the highest fixed clock this machine holds under a load that takes
            much power
  health    2 min at 1,000 req/s: does the machine freeze or get in the way?
  repeat    5 identical runs at 200,000 req/s on every fast core, a new server
            for each: how far apart are their p99s?
  threads   the most server threads whose limit the generator can really reach:
            the capacity found with 6 generator threads and with 3 must agree
  baseline  uniform keys: Kosh and Redis on one CPU, and on as many as
            "threads" chose

The pass marks below were fixed before the first run. If "health" or "repeat"
fails, no capacity is measured: a bad day gives no results, not worse ones.

A laptop runs at more than twice its lasting speed for some seconds, then falls,
at times far below it. In the first sitting that alone made two of five
identical runs miss the deadline, and how fast a server ran depended on what had
run before it. So every CPU gets the same fixed clock, one step below the highest
that server and generator held for two minutes. It is set through sudo and taken
off at the end. What the CPUs then really run at is measured, and every later run
is compared with that: the second sitting's fast cores ran at 2,000 MHz most of
the time when set to 1,800. If none can be set or held, the runs go on without
one, on a machine that has been under full load for two minutes, and the repeat
check decides.

The repeat check uses evenly spaced requests, like the pilot's runs it follows
up. With random arrivals two requests are often due at the same moment, and the
second waits for the first inside the generator. Against a p99 of 50 us that is
over the 1/10 at which the generator refuses to state a p99, however steady the
machine is. Three runs with random arrivals are recorded next to it, without a
pass mark. The studies' deadline of 5 ms is 100 times longer than that wait.

The server gets the fast cores and the generator the slow ones. One slow core
and the very slow ones are left to the desktop and to this script.

Usage:
  calibrate.py --out DIR [--build DIR] [--redis PATH]     about 75 minutes
  calibrate.py --out DIR --stages baseline --threads 3 --clock 1800    one stage again
  calibrate.py --out DIR --quick --server-cpus 0-3 --generator-cpus 8-13
                                     tries out the script; its numbers mean nothing

Writes OUT/<stage>/ (bundles of run.py and reports), OUT/summary.json and
summary.md. Exit status: 0 done, 1 a pass mark was missed or a stage failed,
2 nothing was started, 130 interrupted.
"""

import argparse
import json
import pathlib
import subprocess
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import analyze
import environment
import manifest
import run
import search
from benchlib import cpu_list
from report import duration, table

DEADLINE_US = 5000
SEED = 20261223
ROUTING_SEED = "6b6f73682d6c6f61646c61622d303031"      # the same keys on the same threads in every run

HEALTH_LAG_MAX_NS = 5_000_000       # no freeze as long as the deadline
HEALTH_LAG_P99_NS = 500_000         # a tenth of it
HEALTH_P99_NS = 500_000
REPEAT_SPREAD = 0.10                # highest p99 over the lowest
CLOCKS_MHZ = (2000, 1800, 1600, 1400, 1200)
CLOCK_WITHIN = 0.05                 # a clock further below the chosen one than this has fallen
REFERENCE_TRIES = 3                 # with each clock
STAGES = ("clock", "health", "repeat", "threads", "baseline")


class Sizes:
    generator_threads = 6
    connections = 64
    keys = 100_000
    # In the second sitting this rate throttled the machine and 800,000 didn't: a
    # flooded server gets many requests with each read, and works less for each
    clock = {"rate": 450_000, "warmup_s": 5, "duration_s": 120}
    health = {"rate": 1000, "warmup_s": 2, "duration_s": 120}
    repeat = {"rate": 200_000, "warmup_s": 3, "duration_s": 15}
    search = {"warmup_s": 2, "duration_s": 8}
    baseline = {"warmup_s": 3, "duration_s": 15}
    rates = (50_000, 75_000, 112_000, 168_000)      # for each server CPU
    rounds = 20


class QuickSizes(Sizes):
    keys = 1000
    clock = {"rate": 5000, "warmup_s": 0, "duration_s": 2}
    health = {"rate": 1000, "warmup_s": 0, "duration_s": 2}
    repeat = {"rate": 2000, "warmup_s": 0, "duration_s": 1}
    search = baseline = {"warmup_s": 0, "duration_s": 1}
    rates = (500, 1000)
    rounds = 2


# ---------------------------------------------------------------- decisions

def as_cpus(cpus):
    return ",".join(map(str, cpus))


def layout(about):
    """(server CPUs, generator CPUs) from what the kernel says of the cores, or None"""
    if not about["fast_cores"] or not about["slow_cores"]:
        return None
    online = cpu_list(about["cpus_online"])
    fast = sorted(cpu_list(about["fast_cores"]) & online)
    slow = sorted(cpu_list(about["slow_cores"]) & online)
    top = max((int(about["max_khz"].get(c) or 0) for c in slow), default=0)
    slow = [c for c in slow if int(about["max_khz"].get(c) or 0) == top]
    return fast, slow[1:]


def repeat_check(p99s, spread=REPEAT_SPREAD):
    """(passed, what was measured) for the p99s of identical runs"""
    if None in p99s:
        return False, f"stated in {sum(p is not None for p in p99s)} of {len(p99s)} runs"
    apart = max(p99s) / min(p99s) - 1
    return max(p99s) - min(p99s) <= spread * min(p99s), f"{duration(min(p99s))} to {duration(max(p99s))}, {apart:.1%} apart"


def agree(full, half):
    """Whether two capacities, found with all and with half of the generator's
    threads, can be the same number. Without an upper bound the generator gave
    up first, and nothing was learned about the server."""
    if None in (full["lower"], full["upper"], half["lower"], half["upper"]):
        return False
    return max(full["lower"], half["lower"]) <= min(full["upper"], half["upper"])


def choose_threads(tried):
    """`tried`: {threads: (capacity with all generator threads, with half or None)}.
    Returns (threads, whether the generator was shown not to matter, why)."""
    for n in sorted(tried, reverse=True):
        full, half = tried[n]
        if half is not None and agree(full, half):
            return n, True, "half the generator threads find the same limit"
    for n in sorted(tried, reverse=True):
        if tried[n][0]["lower"] is not None and tried[n][0]["upper"] is not None:
            return n, False, "the server failed while the generator was on time, but half the generator threads don't agree"
    return min(tried), False, "the generator reached its own limit first with every number of threads"


def clocks(result, cpus, busy):
    """The clock in MHz in each measured second, as [the slowest of the `busy`
    fastest CPUs]. The others may have nothing to do, and a CPU at rest reports a
    low clock too. A fall for lack of power or for heat hits them all."""
    start = result["loadgen"]["measured_from_ns"]
    end = start + result["loadgen"]["duration_s"] * 10**9
    # Not the moment it ends: the CPUs may be at rest already
    inside = [s["mhz_by_cpu"] for s in result["cpu_samples"] if start <= s["t_ns"] < end]
    if not inside or not all(str(c) in second for second in inside for c in cpus):
        raise RuntimeError("the kernel doesn't say how fast the CPUs run")
    return [sorted((second[str(c)] for c in cpus), reverse=True)[busy - 1] for second in inside]


def is_held(lowest, mhz):
    return lowest >= mhz * (1 - CLOCK_WITHIN)


def mean(seconds):
    return round(sum(seconds) / len(seconds))


def slowest(part, seconds):
    """What a run's clock is judged by. The server by its worst second, as each one
    is in the results. The generator by its mean: one slow second is harmless
    unless requests go out late, which every run checks, but a low mean says that
    the machine lacks the power for so many busy CPUs."""
    return min(seconds) if part == "server" else mean(seconds)


def differs(part, seconds, reference):
    """How a run's clock wasn't the reference's, or None. In both directions: an
    engine that got a faster clock than the others isn't compared fairly either."""
    if not is_held(slowest(part, seconds), reference):
        return f"fell to {slowest(part, seconds)} MHz"
    return f"ran at {mean(seconds)} MHz" if mean(seconds) > reference * (1 + CLOCK_WITHIN) else None


def choose_clock(tried):
    """`tried`: [(clock, whether it was held)] from the highest down. Returns the
    one to use: a step below the first that was held, as a margin for the hour
    that follows, or None if none was."""
    held = [mhz for mhz, ok in tried if ok]
    if not held:
        return None
    return next((mhz for mhz in CLOCKS_MHZ if mhz < held[0]), held[0])


def fix_clock(cpus, mhz, directory="/sys/devices/system/cpu"):
    """Makes these CPUs run at `mhz` and nothing else, or with None as they
    like again. Raises if the kernel then says something else."""
    for cpu in cpus:
        def path(name):
            return f"{directory}/cpu{cpu}/cpufreq/{name}"

        def write(name, khz):
            subprocess.run(["sudo", "-n", "tee", path(name)], input=str(khz), text=True, check=True, timeout=10,
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        low, high = (int(environment.read(path(f"cpuinfo_{end}_freq")) or 0) for end in ("min", "max"))
        if not high:
            raise RuntimeError(f"CPU {cpu} has no clock to set")
        # The lower end first out of the way: it may never be above the upper one
        write("scaling_min_freq", low)
        write("scaling_max_freq", high if mhz is None else mhz * 1000)
        if mhz is not None:
            write("scaling_min_freq", mhz * 1000)
            now = [int(environment.read(path(f"scaling_{end}_freq")) or 0) for end in ("min", "max")]
            if any(not is_held(khz / 1000, mhz) or khz > mhz * 1050 for khz in now):
                raise RuntimeError(f"CPU {cpu} was set to {mhz} MHz, but has a range of {now} kHz")


# ---------------------------------------------------------------- the stages

class Calibration:
    STAGES = STAGES
    MAX_SERVER_CPUS = None      # a study may use only some of them, the last ones

    @staticmethod
    def add_options(parser):
        """Options a study has besides everyone's"""

    def __init__(self, args, server_cpus, generator_cpus):
        self.sizes = QuickSizes if args.quick else Sizes
        self.args, self.server_cpus, self.generator_cpus = args, server_cpus, generator_cpus
        self.out = pathlib.Path(args.out)
        self.summary = {"schema_version": 1, "quick": args.quick, "server_cpus": server_cpus,
                        "generator_cpus": generator_cpus, "threads": args.threads, "clock_mhz": None, "clock_reference": None, "checks": [], "stages": {}}
        self.clock_is_set = False

    def save(self):
        (self.out / "summary.json").write_text(json.dumps(self.summary, indent=1) + "\n", encoding="utf-8")
        (self.out / "summary.md").write_text(self.markdown(), encoding="utf-8")

    def markdown(self):
        return markdown(self.summary)

    def check(self, what, passed, measured, limit):
        self.summary["checks"].append({"check": what, "passed": passed, "measured": measured, "limit": limit})
        print(f"{'PASS' if passed else 'FAIL'}  {what}: {measured} (needs {limit})", flush=True)
        return passed

    def scenario(self, name, question, engines, rates, sizes, repeats, arrivals="poisson", threads=None, connections=None,
                 deadline_us=DEADLINE_US, **of_the_class):
        return manifest.check({
            "schema_version": 1, "name": name, "question": question, "seed": SEED, "deadline_us": deadline_us,
            "warmup_s": sizes["warmup_s"], "duration_s": sizes["duration_s"], "drain_s": 3, "repeats": repeats, "rates": rates,
            "classes": [{"name": "main", "share": 1, "connections": connections or self.sizes.connections,
                         "threads": threads or self.sizes.generator_threads, "keys": self.sizes.keys, "value_size": 64,
                         "set_ratio": 0.1, "arrivals": arrivals,
                         **{k: v for k, v in of_the_class.items() if v is not None}}],
            "engines": engines})

    def engine(self, kind, cpus, **options):
        # The last CPUs, as Linux gives most of its own work to the first
        server = as_cpus(self.server_cpus[-cpus:])
        if kind == "kosh" and cpus > 1:
            options.update(threads=cpus, routing_seed=ROUTING_SEED)
        return {"kind": kind, "server_cpus": server, "generator_cpus": as_cpus(self.generator_cpus), **options}

    def bundle(self, scenario, name):
        """Runs it and returns its analysed runs. Raises if one of them isn't evidence."""
        code = run.run_bundle(scenario, self.out / name, self.args.build, self.args.redis)
        if code == 130:
            raise run.Interrupted()
        if code != 0:
            raise RuntimeError(f"{name}: run.py ended with {code}")
        result = analyze.analyze([self.out / name])
        analyze.write(result, self.out / name)
        return result["runs"]

    def result(self, name, run_id):
        return json.loads((self.out / name / "runs" / run_id / "result.json").read_text(encoding="utf-8"))

    def measured(self, name, run_id):
        return self.result(name, run_id)["loadgen"]

    def set_clock(self, mhz):
        self.clock_is_set = True
        self.summary["clock_mhz"] = self.summary["clock_reference"] = None
        fix_clock(self.server_cpus + self.generator_cpus, mhz)
        self.summary["clock_mhz"] = mhz

    def clock(self):
        """Doesn't stop the sitting if it fails: the repeat check judges the machine"""
        s, n, tried = self.sizes.clock, len(self.server_cpus), []
        self.summary["stages"]["clock"] = stage = {"tried": []}
        try:
            for mhz in CLOCKS_MHZ:
                # Not even set, let alone held, where it is only tried out
                if not self.args.quick:
                    self.set_clock(mhz)
                name = f"clock-{mhz}"
                runs = self.bundle(self.scenario(name, f"Does the machine hold {mhz} MHz?", [self.engine("kosh", n, name=f"kosh-{n}")],
                                                 [s["rate"]], s, 1), name)
                if self.args.quick:
                    return True
                seen = self.run_clocks(self.result(name, runs[0]["id"]), self.server_cpus, n)
                lowest = {part: slowest(part, seconds) for part, seconds in seen.items()}
                held = all(is_held(low, mhz) for low in lowest.values())
                tried.append((mhz, held))
                stage["tried"].append({"mhz": mhz, "held": held, "lowest_mhz": lowest})
                print(f"{mhz} MHz: " + ("held" if held else "fell") + f", lowest {lowest}", flush=True)
                if held:
                    break
            chosen = choose_clock(tried)
            if chosen is None:
                self.set_clock(None)
            else:
                self.find_reference(chosen, s, n)
        except Exception:
            self.free_clock()
            self.summary["clock_mhz"] = self.summary["clock_reference"] = None
            print("The clock can't be fixed: two minutes of full load instead, so that the first burst is over", flush=True)
            self.bundle(self.scenario("clock-hot", "Is the laptop's first burst of speed over?", [self.engine("kosh", n, name=f"kosh-{n}")],
                                      [s["rate"]], s, 1), "clock-hot")
            raise
        mhz = self.summary["clock_mhz"]
        print("No clock was held: going on without a fixed one" if mhz is None else f"Every CPU is set to {mhz} MHz from now on, and runs at {self.summary['clock_reference']}", flush=True)
        return True

    def find_reference(self, chosen, s, n):
        """What the CPUs really run at with this clock. A machine that slows down
        during just this run would give a reference that every later run differs
        from, so then it is measured again, and at last with a lower clock."""
        stage = self.summary["stages"]["clock"]
        stage["reference_fell"] = []
        for mhz in [c for c in CLOCKS_MHZ if c <= chosen]:
            self.set_clock(mhz)
            for _ in range(REFERENCE_TRIES):
                fell = len(stage["reference_fell"])
                name = "clock-reference" + (f"-{fell + 1}" if fell else "")
                runs = self.bundle(self.scenario(name, "How fast do the CPUs run with the clock chosen?",
                                                 [self.engine("kosh", n, name=f"kosh-{n}")], [s["rate"]], s, 1), name)
                seen = self.run_clocks(self.result(name, runs[0]["id"]), self.server_cpus, n)
                lowest = {part: slowest(part, seconds) for part, seconds in seen.items()}
                if all(is_held(low, mhz) for low in lowest.values()):
                    self.summary["clock_reference"] = {part: mean(seconds) for part, seconds in seen.items()}
                    return
                stage["reference_fell"].append({"mhz": mhz, "lowest_mhz": lowest})
                print(f"{mhz} MHz fell this time, lowest {lowest}: again", flush=True)
        raise RuntimeError("no clock was held for the reference")

    def run_clocks(self, result, server_cpus, busy):
        """Each second's clock of the server and of the generator, whose threads always spin"""
        spinning = sum(c["threads"] for c in result["loadgen"]["classes"])
        return {"server": clocks(result, server_cpus, busy), "generator": clocks(result, self.generator_cpus, spinning)}

    def free_clock(self):
        if self.clock_is_set:
            try:
                fix_clock(self.server_cpus + self.generator_cpus, None)
            except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                print(f"calibrate.py: the clock may still be fixed, until a restart: {error}", file=sys.stderr)

    def check_clock(self, what, bundles):
        """The runs of these bundles that didn't have the reference's clock"""
        reference = self.summary["clock_reference"]
        if reference is None:
            return []
        wrong, runs = [], 0
        for bundle in bundles:
            scenario = json.loads((self.out / bundle / "manifest.json").read_text(encoding="utf-8"))["scenario"]
            cpus = {e["name"]: sorted(cpu_list(e["server_cpus"])) for e in scenario["engines"]}
            for path in sorted((self.out / bundle).glob("runs/*/result.json")):
                result = json.loads(path.read_text(encoding="utf-8"))
                runs += 1
                # A server's threads needn't all be busy, so its fastest CPU speaks for them
                for part, seconds in self.run_clocks(result, cpus[result["engine"]], 1).items():
                    problem = differs(part, seconds, reference[part])
                    if problem:
                        wrong.append(f"{bundle}/{result['id']}: the {part} {problem}")
        bad_runs = len({w.split(":")[0] for w in wrong})
        self.check(f"clock: {what}", not wrong, f"the same in {runs - bad_runs} of {runs} runs",
                   f"within {CLOCK_WITHIN:.0%} of {reference['server']:,} (server) and {reference['generator']:,} MHz (generator) in all")
        self.summary["clock_differs_in"] = self.summary.get("clock_differs_in", []) + wrong
        return wrong

    def health(self):
        s = self.sizes.health
        runs = self.bundle(self.scenario(
            "health", "Does this machine freeze or get in the way today?", [self.engine("kosh", 1, name="kosh-1")],
            [s["rate"]], s, 1, "constant", 1, 8), "health")
        c, raw = runs[0]["classes"]["main"], self.measured("health", runs[0]["id"])
        p99 = c["percentiles_ns"]["p99"]
        self.summary["stages"]["health"] = {"lag_max_ns": raw["lag_max_ns"], "lag_p99_ns": c["generator_late_p99_ns"], "p99_ns": p99}
        return all([
            self.check("health: latest request of the generator", raw["lag_max_ns"] < HEALTH_LAG_MAX_NS,
                       duration(raw["lag_max_ns"]), f"< {duration(HEALTH_LAG_MAX_NS)}"),
            self.check("health: generator lateness, p99", c["generator_late_p99_ns"] < HEALTH_LAG_P99_NS,
                       duration(c["generator_late_p99_ns"]), f"< {duration(HEALTH_LAG_P99_NS)}"),
            self.check("health: request p99", p99 is not None and p99 < HEALTH_P99_NS, duration(p99),
                       f"< {duration(HEALTH_P99_NS)}")])

    def repeat(self):
        s, n = self.sizes.repeat, len(self.server_cpus)
        passed, stage = None, {}
        for arrivals, repeats in (("constant", 5), ("poisson", 3)):
            name = f"repeat-{arrivals}"
            runs = self.bundle(self.scenario(
                name, "How far apart are identical runs, with a new server for each?",
                [self.engine("kosh", n, name=f"kosh-{n}")], [s["rate"]], s, repeats, arrivals), name)
            p99s = [r["classes"]["main"]["percentiles_ns"]["p99"] for r in runs]
            stage[arrivals] = {"p99_ns": p99s, "generator_late_p99_ns": [r["classes"]["main"]["generator_late_p99_ns"] for r in runs],
                               # Also where the generator refused to state it: then its own lateness is part of it
                               "p99_with_generator_ns": [self.whole_p99(name, r["id"]) for r in runs]}
            if arrivals == "constant":
                ok, measured = repeat_check(p99s)
                passed = self.check("repeat: p99 of 5 identical runs", ok, measured, f"all stated, within {REPEAT_SPREAD:.0%}")
        self.summary["stages"]["repeat"] = stage
        self.check_clock("during the repeats", ["repeat-constant", "repeat-poisson"])
        return passed

    def whole_p99(self, name, run_id):
        main = self.measured(name, run_id)["classes"][0]
        return analyze.quantile(main["histograms"]["intended"], main["histograms"]["sub_bits"], 990, main["scheduled"])

    def capacity(self, name, scenario, rounds, minutes):
        """{engine: its bounds} from a search"""
        code, result = search.search(scenario, run.prepare_output(self.out / name), self.args.build, self.args.redis, rounds, minutes)
        if code == 130:
            raise run.Interrupted()
        if code not in (0, 1) or result is None:
            raise RuntimeError(f"{name}: the search ended with {code}")
        return {engine: {**{k: e["capacity"][k] for k in ("lower", "upper", "notes")}, "settled": code == 0}
                for engine, e in result["engines"].items()}

    def threads(self):
        tried = {}
        self.summary["stages"]["threads"] = stage = {"tried": {}}
        for n in range(len(self.server_cpus), 1, -1):
            found = []
            for generator_threads in (self.sizes.generator_threads, self.sizes.generator_threads // 2):
                # Half the generator starts at the limit the whole one found
                rates = [r * n for r in self.sizes.rates] if not found else [found[0]["lower"], found[0]["upper"]]
                name = f"threads-{n}-generator-{generator_threads}"
                scenario = self.scenario(name, "Is the server or the generator the limit?", [self.engine("kosh", n, name=f"kosh-{n}")],
                                         rates, self.sizes.search, 3, threads=generator_threads)
                found.append(self.capacity(name, scenario, self.sizes.rounds, 12)[f"kosh-{n}"])
                if None in (found[0]["lower"], found[0]["upper"]):
                    break       # not even the whole generator got the server to its limit
            tried[n] = (found[0], found[1] if len(found) > 1 else None)
            stage["tried"][n] = found
            if tried[n][1] and agree(*tried[n]):
                break
        wrong = self.check_clock("while choosing the threads", [f"{d.name}/{p.name}" for d in sorted(self.out.glob("threads-*"))
                                                                for p in sorted(d.glob("round-*"))])
        n, confirmed, why = choose_threads(tried)
        if wrong:
            confirmed, why = False, why + ", but not every run had the same clock"
        stage.update(chosen=n, confirmed=confirmed, why=why)
        self.summary["threads"] = n
        print(f"\nThe studies use {n} threads: {why}", flush=True)
        return True

    def baseline(self):
        n = self.summary["threads"] or len(self.server_cpus)
        one, many = [list(self.sizes.rates), [r * n for r in self.sizes.rates]]
        scenario = self.scenario(
            "baseline", "How much uniform traffic can each server take with 99% of requests within 5 ms?", [
                self.engine("kosh", 1, name="kosh-1", rates=one),
                self.engine("kosh", n, name=f"kosh-{n}", rates=many),
                self.engine("redis", 1, name="redis-1", rates=one),
                self.engine("redis", n, name=f"redis-{n}x", rates=many, instances=n),
                self.engine("redis", n, name=f"redis-io{n}", rates=one, io_threads=n),
            ], one, self.sizes.baseline, 3)
        self.summary["stages"]["baseline"] = self.capacity("baseline", scenario, self.sizes.rounds, 45)
        return not self.check_clock("during the baseline", [f"baseline/{p.name}" for p in sorted((self.out / "baseline").glob("round-*"))])

    def run(self, stages):
        """Returns the exit status, with the clock free again"""
        try:
            return self.run_stages(stages)
        finally:
            self.free_clock()

    def run_stages(self, stages):
        code = 0
        if self.args.clock and "clock" not in stages:
            self.set_clock(self.args.clock)
        for name in stages:
            print(f"\n==== {name} ({time.strftime('%H:%M:%S')})", flush=True)
            try:
                passed = getattr(self, name)()
            except run.Interrupted:
                self.summary["stages"].setdefault(name, {})["error"] = "interrupted"
                self.save()
                return 130
            except Exception as error:      # what the other stages found is kept
                self.summary["stages"].setdefault(name, {})["error"] = f"{type(error).__name__}: {error}"
                print(f"{name} failed: {error}", file=sys.stderr, flush=True)
                passed = False
            self.save()
            if not passed:
                code = 1
                if name in ("health", "repeat") and not self.args.quick:
                    print("\nStopping here, as decided beforehand: no capacity is measured on a day like this.", flush=True)
                    self.summary["stopped_after"] = name
                    self.save()
                    break
        return code


def markdown(summary):
    out = ["# Calibration"]
    if summary["quick"]:
        out.append("**A trial of the script (`--quick`): these numbers mean nothing.**")
    out.append(f"Server CPUs {as_cpus(summary['server_cpus'])}, generator CPUs {as_cpus(summary['generator_cpus'])}.")
    if summary["checks"]:
        out.append(table(["Check", "Pass mark", "Measured", ""],
                         [(c["check"], c["limit"], c["measured"], "PASS" if c["passed"] else "**FAIL**") for c in summary["checks"]]))
    if summary.get("stopped_after"):
        out.append(f"Stopped after {summary['stopped_after']}: no capacity was measured.")
    if summary.get("clock_differs_in"):
        out.append("These runs had another clock than the rest, so they can't be compared with them:\n\n"
                   + "\n".join(f"- {r}" for r in summary["clock_differs_in"]))
    stages = summary["stages"]
    errors = [f"- {name}: {s['error']}" for name, s in stages.items() if "error" in s]
    if errors:
        out.append("Failed stages:\n\n" + "\n".join(errors))
    if stages.get("clock", {}).get("tried"):
        rows = [(f"{t['mhz']:,}", "held" if t["held"] else "fell", f"{t['lowest_mhz']['server']:,}", f"{t['lowest_mhz']['generator']:,}")
                for t in stages["clock"]["tried"]]
        out += ["## Clock", table(["Clock tried, MHz", "For two minutes", "Server's lowest, MHz", "Generator's mean, MHz"], rows, "rlrr")]
    for fell in stages.get("clock", {}).get("reference_fell", []):
        out.append(f"Set to {fell['mhz']:,} MHz, the machine fell to {fell['lowest_mhz']['server']:,} (server) and "
                   f"{fell['lowest_mhz']['generator']:,} (generator), so the reference was measured again.")
    if summary.get("clock_reference"):
        r = summary["clock_reference"]
        out.append(f"Every CPU was set to {summary['clock_mhz']:,} MHz. The server's really ran at {r['server']:,} and the generator's at {r['generator']:,}.")
    if "constant" in stages.get("repeat", {}):
        rows = [(arrivals, " · ".join(map(duration, s["p99_with_generator_ns"])), " · ".join(map(duration, s["generator_late_p99_ns"])),
                 sum(p is not None for p in s["p99_ns"])) for arrivals, s in stages["repeat"].items() if arrivals != "error"]
        out += ["## Repeats", table(["Arrivals", "p99 of each run", "Generator late, p99", "Runs that could state a p99"], rows, "lrrr")]

    def bounds(c):
        return [f"{c[k]:,}" if c[k] is not None else "not reached" for k in ("lower", "upper")]
    if stages.get("threads", {}).get("tried"):
        s = stages["threads"]
        rows = [(n, which, *bounds(c), "; ".join(c["notes"]) or "–")
                for n, found in s["tried"].items() for which, c in zip(("all", "half"), found)]
        out += ["## Threads", table(["Kosh threads", "Generator threads", "Every run passed at", "Fails at", "Notes"], rows, "rlrrl")]
        if "chosen" in s:
            out.append(f"**The studies use {s['chosen']} threads**: {s['why']}.")
    rows = [(name, *bounds(c), "yes" if c["settled"] else "no", "; ".join(c["notes"]) or "–")
            for name, c in stages.get("baseline", {}).items() if isinstance(c, dict)]
    if rows:
        out += ["## Baseline", table(["Engine", "Every run passed at", "Fails at", "Search settled", "Notes"], rows, "lrrll")]
    return "\n\n".join(out) + "\n"


# ---------------------------------------------------------------- main

def wait_until_quiet(limit=1.0, patience=300):
    """The build just before leaves a high load average. Returns the last one."""
    started = time.monotonic()
    while True:
        load = float((environment.read("/proc/loadavg") or "0").split()[0])
        if load <= limit or time.monotonic() - started > patience:
            return load
        print(f"waiting for the machine to calm down (load average {load})", flush=True)
        time.sleep(15)


def main(study=Calibration, description="Checks the machine and finds the baseline capacity."):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--out", required=True)
    run.add_program_options(parser)
    parser.add_argument("--stages", default=",".join(study.STAGES), help="some of them, comma-separated")
    if "threads" in study.STAGES:
        parser.add_argument("--threads", type=int, help="for the baseline, without the stage that chooses it")
    parser.add_argument("--clock", type=int, metavar="MHZ", help="a fixed clock, without the stage that finds it")
    parser.add_argument("--server-cpus")
    parser.add_argument("--generator-cpus")
    parser.add_argument("--quick", action="store_true", help="tiny runs, to try out the script")
    study.add_options(parser)
    args = parser.parse_args()
    stages = args.stages.split(",")
    try:
        if not set(stages) <= set(study.STAGES):
            raise manifest.ManifestError(f"--stages takes {', '.join(study.STAGES)}")
        found = run.find_binaries({"engines": [{"kind": "kosh"}, {"kind": "redis"}]}, args.build, args.redis)
        about = environment.describe(found, args.build, sorted(environment.online_cpus()))
        given = (args.server_cpus, args.generator_cpus)
        cpus = [sorted(cpu_list(c)) for c in given] if all(given) else layout(about)
        if cpus is None or len(cpus[0]) < 2 or len(cpus[1]) < Sizes.generator_threads or set(cpus[0]) & set(cpus[1]):
            raise manifest.ManifestError(f"needs 2 server CPUs and {Sizes.generator_threads} others for the generator: "
                                         "give --server-cpus and --generator-cpus")
        if study.MAX_SERVER_CPUS:
            cpus = cpus[0][-study.MAX_SERVER_CPUS:], cpus[1]
        args.threads = getattr(args, "threads", None)
        if args.threads is not None and not 2 <= args.threads <= len(cpus[0]):
            raise manifest.ManifestError(f"--threads must be from 2 to {len(cpus[0])}")
        problems = environment.warnings({"engines": []}, about)
        if problems and not args.quick:
            raise manifest.ManifestError("not starting: " + "; ".join(problems))
        out = run.prepare_output(args.out)
    except manifest.ManifestError as error:
        print(f"{parser.prog}: {error}", file=sys.stderr)
        return 2
    if not args.quick:
        load = wait_until_quiet()
        if load > 1:
            print(f"{parser.prog}: not starting: something else is running (load average {load})", file=sys.stderr)
            return 2
    args.out = str(out)
    run.write_json(out / "environment.json", about)
    calibration = study(args, *cpus)
    code = calibration.run(stages)
    print(f"\n{out / 'summary.md'}")
    return code


if __name__ == "__main__":
    sys.exit(main())
