#!/usr/bin/env python3
"""Study A: can a small share of large values hurt the small requests while the
total throughput still looks fine?

  clock, health, repeat    calibrate.py's checks of the machine, on 2 server CPUs
  small    capacity with small values alone
  large    small values at half of that, and next to them GETs of 256 KiB in
           four rising steps

The small requests have their own connections and generator threads, and only
they are judged. A step on which they have none next to them is the baseline.

Hypotheses, on record before the first run:
  H1  Yes: on some step the small requests' p99 at least doubles while 99% of
      all requests offered are still answered.
  H2  A thread serves one request after another, so a small one waits for the
      large reply before it. The CPU time of a large reply then sets the scale:
      on the first step the p99 grows by at most three times that.
  H3  Kosh with 2 threads: large keys on the other thread help the small ones
      by less than half. That thread looks the value up and copies it, but the
      thread of the connection writes it to the socket, and each thread has
      half of the small connections too.
  H4  On one CPU the p99 grows more with Kosh than with Redis, at every step. In
      a trial under WSL2 a large reply took Kosh 276 us of CPU time and Redis
      164, as Kosh copies the value on its way out. That trial is why this is
      expected; it is no result.

Decided before the runs:
  1 ms    At 5 ms the small requests alone need more than the 4 generator
          threads they have here (see bench/results/loadlab-capacity). How many
          were answered within 5 ms is stated next to it.
  2 threads    As in skew.py.
  Tags    decide which thread owns the keys: the routing seed is fixed, and
          every run's counters are checked for where the commands really ran.
  GET only    Large SETs follow if the GETs raise a question about them.

Every round runs every server with every step once, in an order of its own.

Usage: large.py --out DIR [--build DIR] [--redis PATH]       about 50 minutes
       large.py --out DIR --quick --server-cpus 0-1 --generator-cpus 8-13
                                      tries out the script; its numbers mean nothing
Output and exit status as calibrate.py.
"""

import json
import random
import statistics
import sys

import analyze
import calibrate
import manifest
import run
from analyze import three_digits
from report import duration, percent, table

DEADLINE_US = 1000
ALSO_WITHIN_US = 5000
VALUE = 256 * 1024
SMALL_TAG = "small"
# Under calibrate.ROUTING_SEED and 2 threads "small" belongs to one thread, and these to:
LARGE_TAGS = {"same": "large-a", "other": "large-b"}
SMALL = {"connections": 64, "threads": 4, "keys": 100_000, "value_size": 64, "set_ratio": 0.1, "tag": SMALL_TAG}
LARGE = {"name": "large", "connections": 16, "threads": 2, "keys": 1000, "value_size": VALUE, "set_ratio": 0, "judged": False}
LARGE_RATES = [250, 750, 1500, 3000]     # up to 786 MB/s: by the trial, more than half a CPU
LOAD_FACTOR = 0.5
FIRST_RATES = {"kosh-1": [300_000, 500_000], "kosh-2": [400_000, 650_000], "redis-1": [300_000, 500_000]}
# (name, engine, where its large keys are)
CASES = [("kosh-1", "kosh-1", "same"), ("redis-1", "redis-1", "same"),
         ("kosh-2-same", "kosh-2", "same"), ("kosh-2-other", "kosh-2", "other")]
ROUNDS = 3
LOAD = {"warmup_s": 3, "duration_s": 15}

QUICK_LOAD = {"warmup_s": 0, "duration_s": 1}
QUICK_RATES = [20, 40]


# ---------------------------------------------------------------- what a run shows

def within(measured, limit_us):
    """The part of the requests answered within `limit_us`, from the histogram:
    never more than it really was, as a bucket counts only if all of it is within"""
    h = measured["histograms"]
    good = sum(n for bucket, n in h["intended"] if analyze.upper_edge(bucket, h["sub_bits"]) <= limit_us * 1000)
    return good / measured["scheduled"]


def server_cpu(result, ticks_per_second):
    """The CPUs' worth of time all server threads used in the measured seconds"""
    start = result["loadgen"]["measured_from_ns"]
    end = start + result["loadgen"]["duration_s"] * 10**9
    inside = [s for s in result["cpu_samples"] if start <= s["t_ns"] <= end]
    if len(inside) < 2:
        return None
    first, last = inside[0], inside[-1]
    used = sum(ticks - first["ticks"].get(tid, 0) for tid, ticks in last["ticks"].items())
    return used / ticks_per_second / ((last["t_ns"] - first["t_ns"]) / 1e9)


def answered(measured):
    """Requests per second answered rightly, however late"""
    return (measured["outcomes"]["good"] + measured["outcomes"]["late"]) / measured["duration_s"]


def placed(commands, small, large, where):
    """Whether the commands, counted by thread, ran where the tags should have
    put them: all on one thread, or the large ones on the other. Chance decides
    how many large ones there were, and the runner asks for INFO itself."""
    expected = sum(commands) * large / (small + large) if where == "other" else 0
    return abs(min(commands) - expected) <= 0.05 * expected + 4 * expected ** 0.5 + 5


def ran_by_thread(result):
    before, after = result["counters_before"][0]["threads"], result["counters_after"][0]["threads"]
    return [a["commands"] - b["commands"] for b, a in zip(before, after)]


def step(results, analysed, ticks_per_second):
    """What the repeats of one case at one rate show of the small requests"""
    small = [{**r["loadgen"]["classes"][0], "duration_s": r["loadgen"]["duration_s"]} for r in results]
    both = [[{**c, "duration_s": r["loadgen"]["duration_s"]} for c in r["loadgen"]["classes"]] for r in results]
    offered = [sum(c["scheduled"] for c in classes) / classes[0]["duration_s"] for classes in both]
    busy = [server_cpu(r, ticks_per_second) for r in results]
    return {
        **analysed["classes"]["small"]["p99"],
        "good_fraction": analysed["good_fraction"],
        "within_5ms": min(within(s, ALSO_WITHIN_US) for s in small),
        "state": analysed["state"], "verdicts": analysed["verdicts"],
        "answered_of_offered": min(sum(map(answered, classes)) / o for classes, o in zip(both, offered)),
        "large_bytes_per_s": statistics.median(sum(answered(c) for c in classes if c["name"] == "large") for classes in both) * VALUE,
        "large_per_s": statistics.median(sum(answered(c) for c in classes if c["name"] == "large") for classes in both),
        "server_cpus": statistics.median(busy) if None not in busy else None,
        "busiest_thread": analysed["busiest_thread"],
    }


def compared(base, loaded):
    """A step next to the baseline. The CPU time of a large reply is what the
    server used more, for each: that says nothing once a thread is full, as
    work is then put off."""
    result = {"p99_factor": None, "p99_grew_ns": None, "cpu_per_large_ns": None}
    if None not in (base["value_ns"], loaded["value_ns"]):
        result.update(p99_factor=loaded["value_ns"] / base["value_ns"], p99_grew_ns=loaded["value_ns"] - base["value_ns"])
    if None not in (base["server_cpus"], loaded["server_cpus"], loaded["busiest_thread"]) and loaded["large_per_s"] and loaded["busiest_thread"] < analyze.BUSY:
        result["cpu_per_large_ns"] = (loaded["server_cpus"] - base["server_cpus"]) / loaded["large_per_s"] * 1e9
    return result


def verdicts(cases):
    """What the hypotheses are worth: {name: {case: yes, no or undecided}}"""
    def steps(case):
        return cases.get(case, {}).get("steps", {})

    def judge(values):
        known = [v for v in values if v is not None]
        return "undecided" if not known else known
    found = {"H1": {}, "H2": {}, "H3": {}, "H4": {}}
    for case in cases:
        hidden = [None if s["p99_factor"] is None else s["p99_factor"] >= 2 and s["answered_of_offered"] >= 0.99 for s in steps(case).values()]
        known = judge(hidden)
        found["H1"][case] = known if known == "undecided" else "yes" if any(known) else "no" if len(known) == len(hidden) else "undecided"
        first = steps(case)[min(steps(case), key=int)] if steps(case) else None
        if first is None or None in (first["p99_grew_ns"], first["cpu_per_large_ns"]):
            found["H2"][case] = "undecided"
        else:
            found["H2"][case] = "yes" if first["p99_grew_ns"] <= 3 * first["cpu_per_large_ns"] else "no"
    for name, one, two, holds in (
            ("H3", "kosh-2-same", "kosh-2-other", lambda a, b: b["p99_grew_ns"] > 0.5 * a["p99_grew_ns"]),
            ("H4", "kosh-1", "redis-1", lambda a, b: a["p99_grew_ns"] > b["p99_grew_ns"])):
        for rate in sorted(steps(one).keys() & steps(two).keys(), key=int):
            a, b = steps(one)[rate], steps(two)[rate]
            found[name][rate] = "undecided" if None in (a["p99_grew_ns"], b["p99_grew_ns"]) else "yes" if holds(a, b) else "no"
    return found


# ---------------------------------------------------------------- the study

class LargeStudy(calibrate.Calibration):
    STAGES = ("clock", "health", "repeat", "small", "large")
    MAX_SERVER_CPUS = 2

    def server(self, name, rates):
        kind, cpus = name.split("-")
        return self.engine(kind, int(cpus), name=name, rates=rates)

    def small_class(self, **more):
        return {"name": "small", "arrivals": "poisson", **SMALL, "keys": self.sizes.keys, **more}

    def study_scenario(self, name, question, engines, classes, repeats):
        load = QUICK_LOAD if self.args.quick else LOAD
        return manifest.check({
            "schema_version": 1, "name": name, "question": question, "seed": calibrate.SEED, "deadline_us": DEADLINE_US,
            "warmup_s": load["warmup_s"], "duration_s": load["duration_s"], "drain_s": 3, "repeats": repeats,
            "rates": engines[0]["rates"], "classes": classes, "engines": engines})

    def small(self):
        engines = [self.server(name, [500, 1000] if self.args.quick else rates) for name, rates in FIRST_RATES.items()]
        scenario = self.study_scenario("small", "How many small requests alone can each server take with 99% within 1 ms?",
                                       engines, [self.small_class(share=1)], 3)
        self.summary["stages"]["small"] = self.capacity("small", scenario, self.sizes.rounds, 30)
        return not self.check_clock("during the small requests alone", [f"small/{p.name}" for p in sorted((self.out / "small").glob("round-*"))])

    def cells(self, rates):
        """{(case or engine, baseline or not): its scenario for one round}"""
        large_rates = QUICK_RATES if self.args.quick else LARGE_RATES
        cells = {}
        for name, engine, where in CASES:
            if engine not in rates:
                continue
            cells[f"{engine}-alone"] = self.study_scenario(
                f"{engine}-alone", "How long do the small requests take alone?", [self.server(engine, [rates[engine]])],
                [self.small_class(share=1)], 1)
            cells[name] = self.study_scenario(
                name, "And next to large ones?", [self.server(engine, large_rates)],
                [self.small_class(rate=rates[engine]), {"arrivals": "poisson", **LARGE, "share": 1, "tag": LARGE_TAGS[where],
                                                        "keys": 20 if self.args.quick else LARGE["keys"]}], 1)
        return cells

    def large(self):
        known = self.summary["stages"].get("small", {})
        rates = {name: three_digits(LOAD_FACTOR * known[name]["lower"]) for name in FIRST_RATES if known.get(name, {}).get("lower")}
        if self.args.quick:
            rates = {name: 500 for name in FIRST_RATES}
        if not rates:
            raise RuntimeError("no server's capacity is known")
        self.summary["stages"]["large"] = stage = {"small_rates": rates, "cases": {}}
        cells, bundles, order = self.cells(rates), {}, random.Random(calibrate.SEED)
        for number in range(1, (1 if self.args.quick else ROUNDS) + 1):
            names = list(cells)
            order.shuffle(names)
            for name in names:
                out = self.out / "large" / f"{name}-{number}"
                print(f"\n== {name}, round {number}", flush=True)
                code = run.run_bundle({**cells[name], "order_seed": calibrate.SEED + number}, out, self.args.build, self.args.redis)
                if code == 130:
                    raise run.Interrupted()
                if code not in (0, 1):
                    raise RuntimeError(f"{out.name}: run.py ended with {code}")
                bundles.setdefault(name, []).append(out)
            # After every round, so that an interruption keeps what is known
            self.evaluate(stage, cells, bundles)
            self.save()
        misplaced = stage["misplaced"]
        right = self.check("the commands ran on the threads chosen", not misplaced, ", ".join(misplaced) or "in every run", "in every run")
        wrong = self.check_clock("next to large requests", [str(b.relative_to(self.out)) for bs in bundles.values() for b in bs])
        return right and not wrong

    def evaluate(self, stage, cells, bundles):
        stage["misplaced"], steps = [], {}
        for name, paths in bundles.items():
            analysis = analyze.analyze(paths)
            analyze.write(analysis, self.out / "large" / name)
            engine, = analysis["engines"]
            where = next((w for n, _, w in CASES if n == name), "same")
            ticks = analysis["environment"]["clock_ticks_per_second"]
            steps[name] = {}
            for one in analysis["engines"][engine]["ladder"]:
                results = [json.loads((self.out / "large" / r["bundle"] / "runs" / r["directory"] / "result.json").read_text(encoding="utf-8"))
                           for r in analysis["runs"] if r["rate"] == one["rate"] and r["status"] == "ok"]
                if not results:
                    continue
                steps[name][str(one["rate"])] = step(results, one, ticks)
                alone = name.endswith("-alone")
                small, large = (one["rate"], 0) if alone else (stage["small_rates"][engine], one["rate"])
                for r in results:
                    commands = ran_by_thread(r)
                    if len(commands) > 1 and not placed(commands, small, large, where):
                        stage["misplaced"].append(f"{name}/{r['id']}")
        for name, engine, _ in CASES:
            base = next(iter(steps.get(f"{engine}-alone", {}).values()), None)
            if base and name in steps:
                stage["cases"][name] = {"engine": engine, "alone": base,
                                        "steps": {rate: {**s, **compared(base, s)} for rate, s in steps[name].items()}}
        stage["verdicts"] = verdicts(stage["cases"])

    def markdown(self):
        return "\n\n".join([super().markdown().replace("# Calibration", "# Large values next to small ones", 1).rstrip("\n"),
                            *sections(self.summary["stages"])]) + "\n"


# ---------------------------------------------------------------- the summary

def sections(stages):
    out = []
    rows = [(name, *(f"{c[k]:,}" if c[k] is not None else "not reached" for k in ("lower", "upper")), "; ".join(c["notes"]) or "–")
            for name, c in stages.get("small", {}).items() if isinstance(c, dict)]
    if rows:
        out += [f"## Small requests alone, 99% within {DEADLINE_US // 1000} ms", table(["Server", "Every run passed at", "Fails at", "Notes"], rows, "lrrl")]
    stage = stages.get("large", {})

    def row(name, rate, s, more):
        spread = f" ({duration(s['low_ns'])} – {duration(s['high_ns'])})" if s["value_ns"] is not None else ""
        return (name, rate, f"{s['large_bytes_per_s'] / 1e6:,.0f}", duration(s["value_ns"]) + spread, percent(s["good_fraction"][0]),
                percent(s["within_5ms"]), percent(s["answered_of_offered"]), percent(s["busiest_thread"]), *more)
    rows = []
    for name, case in stage.get("cases", {}).items():
        rows.append(row(name, "0", case["alone"], ("–", "–")))
        rows += [row(name, f"{int(rate):,}", s, ("N/A" if s["p99_factor"] is None else f"{s['p99_factor']:.1f}×", duration(s["cpu_per_large_ns"])))
                 for rate, s in case["steps"].items()]
    if rows:
        out += ["## Small requests at half of that, next to large ones",
                "Small requests per second: " + ", ".join(f"{name} {rate:,}" for name, rate in stage["small_rates"].items())
                + ". Of the repeats, a p99 is that of all together (lowest – highest), and a share is the worst.",
                table(["Server", "Large/s offered", "Large MB/s", "p99 of the small", "Within 1 ms", "Within 5 ms", "All requests answered",
                       "Busiest thread", "p99 against alone", "CPU time of a large reply"], rows, "lrrrrrrrrr"),
                "Do the hypotheses hold?\n\n" + "\n".join(f"- {h}: " + ", ".join(f"{case} {v}" for case, v in found.items())
                                                          for h, found in stage["verdicts"].items() if found)]
    return out


if __name__ == "__main__":
    sys.exit(calibrate.main(LargeStudy, "Finds what large values do to small requests."))
