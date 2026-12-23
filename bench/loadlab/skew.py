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

Usage: skew.py --out DIR [--build DIR] [--redis PATH]       about 90 minutes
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
SKEWS = (None, 1.5, 2.0)
TARGETS_US = (1000, 5000)
# Where each search starts: around what the calibration's runs suggest
FIRST_RATES = {
    1000: {"kosh-1": [300_000, 500_000], "kosh-2": [400_000, 650_000],
           "redis-1": [300_000, 500_000], "redis-2x": [600_000, 1_000_000]},
    5000: {"kosh-2": [700_000, 950_000], "redis-2x": [900_000, 1_300_000]},
}
LOAD = {"warmup_s": 3, "duration_s": 15}
MAX_ROUNDS, MAX_MINUTES = 20, 80
SHIFT = {"warmup_s": 3, "duration_s": 60, "shift_at_s": 30}
SHIFT_BY = 1            # with this seed the hottest key then belongs to the other thread, and the other process
SHIFT_LOAD = 0.8        # of what the server could take with these hot keys

QUICK_LOAD = {"warmup_s": 0, "duration_s": 1}
QUICK_SHIFT = {"warmup_s": 0, "duration_s": 4, "shift_at_s": 2}


def skew_name(zipf_s):
    return "uniform" if zipf_s is None else f"Zipf {zipf_s}"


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
    """{skew: {engine: what was found and what H1 predicts}} from {skew: an analysis}, uniform keys first"""
    found = {}
    for zipf_s, result in results.items():
        found[skew_name(zipf_s)] = level = {}
        for engine, e in result["engines"].items():
            level[engine] = entry = {k: e["capacity"][k] for k in ("lower", "upper", "notes")}
            entry["share"] = busiest_share(result, engine)
            even = found["uniform"].get(engine)
            if zipf_s is not None and even and None not in (entry["share"], even["share"]):
                entry["predicted"] = predicted(even, even["share"], entry["share"])
                entry["verdict"] = compare(entry["predicted"], entry)
    return found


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
        searches = {}
        for target in TARGETS_US:
            for zipf_s in SKEWS:
                name = f"{target // 1000}ms-" + re.sub("[^a-z0-9]", "-", skew_name(zipf_s).lower())
                scenario = self.scenario(name, f"How much traffic with these keys can each server take with 99% of requests within {target // 1000} ms?",
                                         self.engines(FIRST_RATES[target]), [1], QUICK_LOAD if self.args.quick else LOAD, 3,
                                         deadline_us=target, zipf_s=zipf_s)
                searches[target, zipf_s] = search.Search(scenario, run.prepare_output(self.out / name), self.args.build, self.args.redis)
        self.summary["stages"]["skew"] = stage = {"targets": {}, "settled": False}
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
            for target in TARGETS_US:
                results = {z: searches[target, z].result for z in SKEWS if searches[target, z].result}
                if None in results:
                    stage["targets"][str(target)] = findings(results)
            self.save()
            if not turn:
                break
        stage["settled"] = all(s.settled for s in searches.values())
        return not self.check_clock("during the searches", [str(b.relative_to(self.out)) for s in searches.values() for b in s.bundles])

    def shift(self):
        target, zipf_s = TARGETS_US[0], SKEWS[-1]
        known = self.summary["stages"].get("skew", {}).get("targets", {}).get(str(target), {}).get(skew_name(zipf_s), {})
        rates = {name: [three_digits(SHIFT_LOAD * known[name]["lower"])] for name in ("kosh-2", "redis-2x")
                 if known.get(name, {}).get("lower")}
        if self.args.quick:
            rates = {"kosh-2": [500], "redis-2x": [500]}
        if not rates:
            raise RuntimeError("no capacity is known for these hot keys")
        sizes = QUICK_SHIFT if self.args.quick else SHIFT
        engines = [{**e, "rates": rates[e["name"]]} for e in self.engines(rates)]
        scenario = self.scenario("shift", "What happens in the seconds after the hot keys change owners?", engines, [1], sizes, 3,
                                 deadline_us=target, zipf_s=zipf_s, shift_at_s=sizes["shift_at_s"], shift_by=SHIFT_BY)
        self.summary["stages"]["shift"] = stage = {"rates": {name: r[0] for name, r in rates.items()}, "shift_at_s": sizes["shift_at_s"], "runs": []}
        for r in self.bundle(scenario, "shift"):
            windows = self.measured("shift", r["id"])["classes"][0]["windows"]
            stage["runs"].append({"engine": r["engine"], "id": r["id"], "verdict": r["verdict"], "reason": r["reason"],
                                  **timeline(windows, sizes["shift_at_s"])})
        return not self.check_clock("during the shifts", ["shift"])

    def markdown(self):
        return "\n\n".join([super().markdown().replace("# Calibration", "# Hot keys", 1).rstrip("\n"), *sections(self.summary["stages"])]) + "\n"


# ---------------------------------------------------------------- the summary

def rounded(rate):
    return "not reached" if rate is None else f"{three_digits(rate):,}"


def sections(stages):
    out = []
    for target, levels in stages.get("skew", {}).get("targets", {}).items():
        rows = []
        for engine in levels["uniform"]:
            for skew, level in levels.items():
                e = level[engine]
                p = e.get("predicted")
                rows.append((engine, skew, percent(e["share"]), rounded(e["lower"]), rounded(e["upper"]),
                             f"{rounded(p['lower'])} – {rounded(p['upper'])}" if p and any(p.values()) else "–", e.get("verdict", "–"), "; ".join(e["notes"]) or "–"))
        out += [f"## Hot keys, 99% within {int(target) // 1000} ms",
                table(["Server", "Keys", "Busiest owner's share", "Every run passed at", "Fails at", "H1 predicts", "Capacity is", "Notes"], rows, "llrrrrll")]
    if "targets" in stages.get("skew", {}) and not stages["skew"]["settled"]:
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
    sys.exit(calibrate.main(SkewStudy, "Finds what hot keys do to the capacity."))
