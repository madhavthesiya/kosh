#!/usr/bin/env python3
"""Finds each engine's capacity: runs a scenario in rounds and chooses the next
rates from what the rounds so far have shown.

First the scenario's own rates, once each, wide apart. Then the middle between
the highest rate that passed and the lowest that didn't, until they are within
10% of each other. Then both again until each has as many runs as the scenario
has repeats. If a repeat contradicts a bound, the search goes on from the next
one. All engines share every round, so each is measured throughout the sitting.

  OUT/round-<n>/       a bundle of run.py for each round, every one kept
  OUT/report.md, ...   analyze.py's report on all of them, renewed after each round

Usage: search.py SCENARIO --out DIR [--build DIR] [--redis PATH]
                 [--max-rounds 20] [--max-minutes 90]

Exit status: 0 every engine is settled, 1 stopped before that, 2 nothing was
started, 130 interrupted.
"""

import argparse
import copy
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import analyze
import manifest
import report
import run

BOUNDS_WITHIN = 1.1     # nearer than this, repeats tell more than another rate
CLIMB = 1.5


def next_rates(ladder, repeats):
    """The rates one engine should run next, once each; none if it is settled.

    Each tested rate passes, fails or is undecided (analyze.analyze_rate). The
    search closes in on the edge between the highest pass and whatever comes
    after it. An undecided rate there is a wall just like a failure: past the
    generator's own limit nothing can be learned either."""
    if not any(step["good_fraction"] for step in ladder):
        return []           # nothing it did was evidence: it is broken, not slow
    fails = [step["rate"] for step in ladder if step["state"] == "fails"]
    passes = [step["rate"] for step in ladder if step["state"] == "passes" and step["rate"] < min(fails, default=float("inf"))]
    lower = max(passes, default=0)
    wall = min((step["rate"] for step in ladder if step["rate"] > lower and step["state"] != "passes"), default=None)
    if wall is None:
        return [analyze.three_digits(lower * CLIMB)]
    if not lower:
        lowest = analyze.three_digits(wall / CLIMB)
        return [lowest] if lowest < wall else []
    if wall / lower > BOUNDS_WITHIN:
        middle = analyze.three_digits((lower * wall) ** 0.5)
        if lower < middle < wall:
            return [middle]
    done = {step["rate"]: step["repeats"] for step in ladder}
    return [rate for rate in (lower, wall) if done[rate] < repeats]


def round_scenario(scenario, rates, number):
    """The scenario of one round: each engine's own rates once, in an order of its own"""
    result = copy.deepcopy(scenario)
    result["engines"] = [{**e, "rates": rates[e["name"]]} for e in result["engines"] if rates.get(e["name"])]
    result.update(repeats=1, order_seed=scenario["seed"] + number)
    return manifest.recheck(result)


def search(scenario, out, build, redis, max_rounds=20, max_minutes=90):
    """Searches into the directory `out`. Returns the exit status and the last
    analysis, or None if there is none."""
    started = time.monotonic()
    rates = {e["name"]: e["rates"] for e in scenario["engines"]}
    bundles, result = [], None
    for number in range(1, max_rounds + 1):
        this_round = round_scenario(scenario, rates, number)
        minutes = (time.monotonic() - started + manifest.seconds(this_round)) / 60
        if minutes > max_minutes:
            print(f"search.py: stopping, as round {number} would take it to {minutes:.0f} minutes", file=sys.stderr)
            return (1 if bundles else 2), result
        print(f"\n== round {number}: " + ", ".join(f"{name} at {', '.join(f'{r:,}' for r in rs)}"
                                                   for name, rs in rates.items() if rs), flush=True)
        bundles.append(out / f"round-{number}")
        code = run.run_bundle(this_round, bundles[-1], build, redis)
        if code not in (0, 1):      # 1: some runs aren't evidence, which the analysis takes into account
            return code, result
        try:
            result = analyze.analyze(bundles)
            analyze.write(result, out)
        except run.Interrupted:
            return 130, result
        print(report.capacity_table(result), flush=True)
        rates = {name: next_rates(e["ladder"], scenario["repeats"]) for name, e in result["engines"].items()}
        if not any(rates.values()):
            print(f"\nSettled after {number} rounds and {(time.monotonic() - started) / 60:.0f} minutes: {out / 'report.md'}")
            return 0, result
    print(f"search.py: not settled after {max_rounds} rounds", file=sys.stderr)
    return 1, result


def main():
    parser = argparse.ArgumentParser(description="Finds each engine's capacity.")
    parser.add_argument("scenario")
    parser.add_argument("--out", required=True)
    run.add_program_options(parser)
    parser.add_argument("--max-rounds", type=int, default=20)
    parser.add_argument("--max-minutes", type=float, default=90)
    args = parser.parse_args()
    try:
        scenario = manifest.load(args.scenario)
        out = run.prepare_output(args.out)
    except manifest.ManifestError as error:
        print(f"search.py: {error}", file=sys.stderr)
        return 2
    return search(scenario, out, args.build, args.redis, args.max_rounds, args.max_minutes)[0]


if __name__ == "__main__":
    sys.exit(main())
