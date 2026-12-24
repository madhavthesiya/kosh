#!/usr/bin/env python3
"""Study B: what do hot keys do to the traffic a server with one thread per part
of the keys can take?

Kosh with 2 threads and 2 Redis processes both give every key one owner. With hot
keys the owner of the hottest gets more than half of the commands. The question
is whether that alone decides how much the server can still take.

  clock, health, repeat    calibrate.py's checks of the machine, on 2 server CPUs
  skew     capacity with uniform keys and two levels of skew
  shift    the hot keys change owners in the middle of a run

Hypotheses, on record before the first run:
  H1  The busiest owner sets the limit: capacity falls as its share of the
      commands grows, to  uniform capacity x (uniform share / share).
  H2  Kosh loses less than that. Reading, parsing and writing happen on the
      thread of the connection, which stays evenly loaded; only the work on the
      key moves to the hot thread.
  Two Redis processes are the control: everything about a key happens in its
  process, so they should lose what H1 says. If they don't, H1 is wrong, and
  nothing follows about Kosh.
  Kosh and Redis on one CPU have only one owner, so H1 says they lose nothing.

Decided before the runs:
  2 threads   The laptop can't feed 4 busy ones and the generator (see
              bench/results/loadlab-capacity).
  Zipf 1.5 and 2.0    With 2 owners the usual 0.99 gives the busiest 51% to 53%
              of the commands, and 1.2 gives Kosh's 54%. H1 then predicts less
              than the 10% to which a search closes in.
  1 ms next to 5 ms   At 5 ms two Redis processes reach the generator's limit
              before their own, so the control would have no capacity to compare.

The searches of all skews and targets take turns, a round each, so that none is
measured only at the start or the end of the sitting.

The first sitting (2026-12-23, bench/results/loadlab-skew) left two questions,
which --again asks. On record before that run:
  owners   Again Kosh with 2 threads and 2 Redis processes, now with 99% within
           0.5 ms. At 1 ms the control reached the generator's limit even with
           uniform keys; at 0.5 ms its own comes first. H1 and H2 as above.
  cache    Hot keys made Kosh on one CPU 48% faster. If that is the CPU cache,
           uniform traffic over 1,000 keys must be as fast as Zipf 2.0 over
           100,000: at least 90% of its capacity. Redis runs next to it.

Usage: skew.py --out DIR [--build DIR] [--redis PATH]       about 75 minutes
       skew.py --out DIR --again                            about 50 minutes
       skew.py --out DIR --quick --server-cpus 0-1 --generator-cpus 8-13
                                      tries out the script; its numbers mean nothing
Output and exit status as calibrate.py.
"""

import random
import re
import statistics
import sys
import time

import calibrate
import manifest
import run
import search
from analyze import TARGET_GOOD, three_digits
from report import percent, table

THREADS = 2
# What a class of traffic has besides the study's usual settings
LEVELS = {"uniform": {}, "Zipf 1.5": {"zipf_s": 1.5}, "Zipf 2.0": {"zipf_s": 2.0}, "uniform, 1,000 keys": {"keys": 1000}}
SKEWS = ("uniform", "Zipf 1.5", "Zipf 2.0")
# Where each search starts: around what the calibration's runs suggest
FIRST_RATES = {
    1000: {"kosh-1": [300_000, 500_000], "kosh-2": [400_000, 650_000],
           "redis-1": [300_000, 500_000], "redis-2x": [600_000, 1_000_000]},
    5000: {"kosh-2": [700_000, 950_000], "redis-2x": [900_000, 1_300_000]},
}
OWNERS_FIRST_RATES = {500: {"kosh-2": [400_000, 600_000], "redis-2x": [450_000, 700_000]}}
CACHE_FIRST_RATES = {1000: {"kosh-1": [400_000, 600_000], "redis-1": [380_000, 500_000]}}
CACHE_LEVELS = ("uniform", "Zipf 2.0", "uniform, 1,000 keys")
CACHE_EXPLAINS = 0.9    # of the capacity with hot keys, reached with few keys
LOAD = {"warmup_s": 3, "duration_s": 15}
MAX_ROUNDS, MAX_MINUTES = 20, 80
SHIFT = {"warmup_s": 3, "duration_s": 60, "shift_at_s": 30}
SHIFT_BY = 1            # with this seed the hottest key then belongs to the other thread, and the other process
SHIFT_LOAD = 0.8        # of what the server could take with these hot keys

QUICK_LOAD = {"warmup_s": 0, "duration_s": 1}
QUICK_SHIFT = {"warmup_s": 0, "duration_s": 4, "shift_at_s": 2}


def milliseconds(target_us):
    return f"{target_us / 1000:g} ms"


# ---------------------------------------------------------------- the model

def predicted(uniform, uniform_share, share):
    """H1's bounds for a skew, from those with uniform keys. An unknown one stays unknown."""
    return {end: None if uniform[end] is None else uniform[end] * uniform_share / share for end in ("lower", "upper")}


def compare(expected, found):
    """What two pairs of bounds say about each other. A capacity lies between
    its bounds, so it is surely higher only if even its lower bound is no lower
    than the other's upper one."""
    if None not in (found["lower"], expected["upper"]) and found["lower"] >= expected["upper"]:
        return "more than H1 predicts"
    if None not in (found["upper"], expected["lower"]) and found["upper"] <= expected["lower"]:
        return "less than H1 predicts"
    if None in (*(expected[e] for e in ("lower", "upper")), *(found[e] for e in ("lower", "upper"))):
        return "undecided: a bound is missing"
    return "as H1 predicts"


def busiest_share(result, engine):
    """The busiest owner's share of the commands, over all runs of an engine"""
    shares = [max(r["owner_shares"]) for r in result["runs"] if r["engine"] == engine and r.get("owner_shares")]
    return statistics.median(shares) if shares else None


def findings(results):
    """{level: {engine: what was found and what H1 predicts}} from {level: an analysis}, uniform keys first"""
    found = {}
    for name, result in results.items():
        found[name] = level = {}
        for engine, e in result["engines"].items():
            level[engine] = entry = {k: e["capacity"][k] for k in ("lower", "upper", "notes")}
            entry["share"] = busiest_share(result, engine)
            even = found["uniform"].get(engine)
            if name != "uniform" and even and None not in (entry["share"], even["share"]):
                entry["predicted"] = predicted(even, even["share"], entry["share"])
                entry["verdict"] = compare(entry["predicted"], entry)
    return found


def cache_verdict(levels, engine):
    """Whether few keys are as fast as hot ones, from the bounds of both"""
    hot, few = (levels.get(name, {}).get(engine, {}) for name in CACHE_LEVELS[1:])
    if None not in (few.get("lower"), hot.get("lower")) and few["lower"] >= CACHE_EXPLAINS * hot["lower"]:
        return "yes: few keys are as fast as hot ones"
    if None not in (few.get("upper"), hot.get("lower")) and few["upper"] <= CACHE_EXPLAINS * hot["lower"]:
        return "no: few keys are slower than hot ones"
    return "undecided"


def timeline(windows, shift_at, target=TARGET_GOOD):
    """What a change of the hot keys did, from the good requests of each second.
    `recovered_after_s`: seconds until every later one met the target again, or
    None if the last one didn't."""
    good = [g / s if s else 1.0 for s, g in zip(windows["scheduled"], windows["good"])]
    before, after = good[:shift_at], good[shift_at:]
    bad = [i for i, fraction in enumerate(after) if fraction < target]
    recovered = bad[-1] + 1 if bad else 0
    return {"good_by_second": [round(g, 5) for g in good],
            "bad_seconds_before": sum(g < target for g in before), "bad_seconds_after": len(bad),
            "worst_before": min(before), "worst_after": min(after),
            "recovered_after_s": recovered if recovered < len(after) else None}


# ---------------------------------------------------------------- the study

class SkewStudy(calibrate.Calibration):
    STAGES = ("clock", "health", "repeat", "skew", "shift")
    FIRST_RATES = FIRST_RATES
    MAX_SERVER_CPUS = THREADS

    def engines(self, first_rates):
        options = {"kosh-1": ("kosh", 1, {}), "kosh-2": ("kosh", THREADS, {}), "redis-1": ("redis", 1, {}),
                   "redis-2x": ("redis", THREADS, {"instances": THREADS})}
        result = []
        for name, rates in first_rates.items():
            kind, cpus, more = options[name]
            result.append(self.engine(kind, cpus, name=name, rates=[500, 1000] if self.args.quick else rates, **more))
        return result

    def skew(self):
        return self.take_turns("skew", self.FIRST_RATES, SKEWS)

    def take_turns(self, stage_name, first_rates, levels):
        """One search for each target and level, into self.summary["stages"][stage_name]"""
        searches = {}
        for target, engines in first_rates.items():
            for level in levels:
                name = re.sub("[^a-z0-9]+", "-", f"{milliseconds(target).replace(' ', '')}-{level}".lower())
                name = name if stage_name == "skew" else f"{stage_name}-{name}"
                scenario = self.scenario(name, f"How much of this traffic can each server take with 99% of requests within {milliseconds(target)}?",
                                         self.engines(engines), [1], QUICK_LOAD if self.args.quick else LOAD, 3,
                                         deadline_us=target, **LEVELS[level])
                searches[target, level] = search.Search(scenario, run.prepare_output(self.out / name), self.args.build, self.args.redis)
        self.summary["stages"][stage_name] = stage = {"targets": {}, "settled": False}
        order, started = random.Random(calibrate.SEED), time.monotonic()
        for _ in range(2 if self.args.quick else MAX_ROUNDS):
            turn = [s for s in searches.values() if not s.settled]
            order.shuffle(turn)
            for one in turn:
                minutes = (time.monotonic() - started + one.seconds()) / 60
                if minutes > MAX_MINUTES:
                    print(f"skew.py: no time for more rounds: the next would end after {minutes:.0f} minutes", file=sys.stderr)
                    turn = []
                    break
                code = one.round()
                if code == 130:
                    raise run.Interrupted()
                if code not in (0, 1):
                    raise RuntimeError(f"{one.out.name}: run.py ended with {code}")
            # After every turn, so that an interruption keeps what is known
            for target in first_rates:
                results = {level: searches[target, level].result for level in levels if searches[target, level].result}
                if "uniform" in results:
                    stage["targets"][str(target)] = findings(results)
            self.save()
            if not turn:
                break
        stage["settled"] = all(s.settled for s in searches.values())
        return not self.check_clock(f"during the searches of '{stage_name}'",
                                    [str(b.relative_to(self.out)) for s in searches.values() for b in s.bundles])

    def shift(self):
        target, level = min(self.FIRST_RATES), SKEWS[-1]
        known = self.summary["stages"].get("skew", {}).get("targets", {}).get(str(target), {}).get(level, {})
        rates = {name: [three_digits(SHIFT_LOAD * known[name]["lower"])] for name in ("kosh-2", "redis-2x")
                 if known.get(name, {}).get("lower")}
        if self.args.quick:
            rates = {"kosh-2": [500], "redis-2x": [500]}
        if not rates:
            raise RuntimeError("no capacity is known for these hot keys")
        sizes = QUICK_SHIFT if self.args.quick else SHIFT
        engines = [{**e, "rates": rates[e["name"]]} for e in self.engines(rates)]
        scenario = self.scenario("shift", "What happens in the seconds after the hot keys change owners?", engines, [1], sizes, 3,
                                 deadline_us=target, **LEVELS[level], shift_at_s=sizes["shift_at_s"], shift_by=SHIFT_BY)
        self.summary["stages"]["shift"] = stage = {"rates": {name: r[0] for name, r in rates.items()}, "shift_at_s": sizes["shift_at_s"], "runs": []}
        for r in self.bundle(scenario, "shift"):
            windows = self.measured("shift", r["id"])["classes"][0]["windows"]
            stage["runs"].append({"engine": r["engine"], "id": r["id"], "verdict": r["verdict"], "reason": r["reason"],
                                  **timeline(windows, sizes["shift_at_s"])})
        return not self.check_clock("during the shifts", ["shift"])

    def cache(self):
        same_clock = self.take_turns("cache", CACHE_FIRST_RATES, CACHE_LEVELS)
        stage = self.summary["stages"]["cache"]
        stage["verdicts"] = {engine: cache_verdict(stage["targets"].get("1000", {}), engine) for engine in CACHE_FIRST_RATES[1000]}
        return same_clock

    def markdown(self):
        return "\n\n".join([super().markdown().replace("# Calibration", "# Hot keys", 1).rstrip("\n"), *sections(self.summary["stages"])]) + "\n"


class Again(SkewStudy):
    STAGES = ("clock", "health", "repeat", "skew", "cache")
    FIRST_RATES = OWNERS_FIRST_RATES


# ---------------------------------------------------------------- the summary

def rounded(rate):
    return "not reached" if rate is None else f"{three_digits(rate):,}"


def level_rows(levels):
    return [(engine, name, level[engine]) for engine in levels["uniform"] for name, level in levels.items() if engine in level]


def sections(stages):
    out = []
    for target, levels in stages.get("skew", {}).get("targets", {}).items():
        rows = []
        for engine, name, e in level_rows(levels):
            p = e.get("predicted")
            rows.append((engine, name, percent(e["share"]), rounded(e["lower"]), rounded(e["upper"]),
                         f"{rounded(p['lower'])} – {rounded(p['upper'])}" if p and any(p.values()) else "–", e.get("verdict", "–"), "; ".join(e["notes"]) or "–"))
        out += [f"## Hot keys, 99% within {milliseconds(int(target))}",
                table(["Server", "Keys", "Busiest owner's share", "Every run passed at", "Fails at", "H1 predicts", "Capacity is", "Notes"], rows, "llrrrrll")]
    for target, levels in stages.get("cache", {}).get("targets", {}).items():
        rows = [(engine, name, rounded(e["lower"]), rounded(e["upper"]), "; ".join(e["notes"]) or "–") for engine, name, e in level_rows(levels)]
        out += [f"## Hot keys or few keys, one CPU, 99% within {milliseconds(int(target))}",
                table(["Server", "Keys", "Every run passed at", "Fails at", "Notes"], rows, "llrrl")]
        if "verdicts" in stages["cache"]:
            out.append("Does the cache explain it?\n\n" + "\n".join(f"- {engine}: {v}" for engine, v in stages["cache"]["verdicts"].items()))
    if not all(stages[name]["settled"] for name in ("skew", "cache") if "settled" in stages.get(name, {})):
        out.append("**Not every search was settled:** the bounds of some are wider than planned, or have fewer repeats.")
    if stages.get("shift", {}).get("runs"):
        s = stages["shift"]
        rows = [(r["engine"], f"{s['rates'][r['engine']]:,}", percent(r["worst_before"]), r["bad_seconds_before"], percent(r["worst_after"]),
                 r["bad_seconds_after"], "not within the run" if r["recovered_after_s"] is None else f"{r['recovered_after_s']} s")
                for r in sorted(s["runs"], key=lambda r: r["engine"])]
        out += [f"## The hot keys change owners at {s['shift_at_s']} s",
                table(["Server", "Offered req/s", "Worst second before", "Bad seconds before", "Worst second after", "Bad seconds after",
                       "Good for good after"], rows, "lrrrrrr")]
    return out


if __name__ == "__main__":
    again = "--again" in sys.argv
    if again:
        sys.argv.remove("--again")
    sys.exit(calibrate.main(Again if again else SkewStudy, "Finds what hot keys do to the capacity. --again: the questions the first sitting left."))
