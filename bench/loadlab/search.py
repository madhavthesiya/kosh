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


class Search:
    """One search, a round at a time, so that several can take turns"""

    def __init__(self, scenario, out, build, redis):
        self.scenario, self.out, self.build, self.redis = scenario, out, build, redis
        self.rates = {e["name"]: e["rates"] for e in scenario["engines"]}
        self.bundles, self.result = [], None        # result: the last analysis, or None if there is none

    @property
    def settled(self):
        return not any(self.rates.values())

    def next_scenario(self):
        return round_scenario(self.scenario, self.rates, len(self.bundles) + 1)

    def seconds(self):
        return manifest.seconds(self.next_scenario())

    def round(self):
        """Runs the next rates and chooses the ones after them. Returns run.py's exit status."""
        this_round = self.next_scenario()
        number = len(self.bundles) + 1
        print(f"\n== {self.scenario['name']}, round {number}: " + ", ".join(f"{name} at {', '.join(f'{r:,}' for r in rs)}"
                                                   for name, rs in self.rates.items() if rs), flush=True)
        self.bundles.append(self.out / f"round-{number}")
        code = run.run_bundle(this_round, self.bundles[-1], self.build, self.redis)
        if code not in (0, 1):      # 1: some runs aren't evidence, which the analysis takes into account
            return code
        try:
            self.result = analyze.analyze(self.bundles)
            analyze.write(self.result, self.out)
        except run.Interrupted:
            return 130
        print(report.capacity_table(self.result), flush=True)
        self.rates = {name: next_rates(e["ladder"], self.scenario["repeats"]) for name, e in self.result["engines"].items()}
        return code


def search(scenario, out, build, redis, max_rounds=20, max_minutes=90):
    """Searches into the directory `out`. Returns the exit status and the last
    analysis, or None if there is none."""
    started = time.monotonic()
    one = Search(scenario, out, build, redis)
    for number in range(1, max_rounds + 1):
        minutes = (time.monotonic() - started + one.seconds()) / 60
        if minutes > max_minutes:
            print(f"search.py: stopping, as round {number} would take it to {minutes:.0f} minutes", file=sys.stderr)
            return (1 if one.bundles else 2), one.result
        code = one.round()
        if code not in (0, 1):
            return code, one.result
        if one.settled:
            print(f"\nSettled after {number} rounds and {(time.monotonic() - started) / 60:.0f} minutes: {out / 'report.md'}")
            return 0, one.result
    print(f"search.py: not settled after {max_rounds} rounds", file=sys.stderr)
    return 1, one.result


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
