#!/usr/bin/env python3
"""The LoadLab search and calibration, against made-up servers whose capacity is
known.

Usage: test_search.py
"""

import os
import argparse
import contextlib
import io
import pathlib
import random
import sys
import tempfile
import unittest

LOADLAB = pathlib.Path(os.environ.get("LOADLAB", pathlib.Path(__file__).resolve().parents[1]))
sys.path[:0] = [str(LOADLAB), str(LOADLAB.parent)]

import analyze
import calibrate
import manifest
import search

RATES = [50_000, 75_000, 112_000, 169_000, 253_000]


def search_all(verdict, first=RATES, repeats=3, limit=60):
    """Runs the search with `verdict(rate)` in place of a server. Returns the
    ladder it ended with and the number of rounds."""
    runs, rates, rounds = [], first, 0
    while rates:
        rounds += 1
        assert rounds <= limit, f"it doesn't end: {[(r['rate'], r['verdict']) for r in runs][-8:]}"
        for rate in rates:
            v = verdict(rate)
            runs.append({"rate": rate, "verdict": v, "status": "ok" if v else "failed", "good_fraction": 0.5,
                         "busiest_thread": None, "limit": None, "owner_shares": None} if v else
                        {"rate": rate, "verdict": analyze.INCONCLUSIVE, "status": "failed", "limit": None})
        ladder = [analyze.analyze_rate(rate, [r for r in runs if r["rate"] == rate], []) for rate in sorted({r["rate"] for r in runs})]
        rates = search.next_rates(ladder, repeats)
    return ladder, rounds


def repeats_at(ladder, rate):
    return next(step["repeats"] for step in ladder if step["rate"] == rate)


class SearchTest(unittest.TestCase):
    def test_a_sharp_limit_is_bracketed_within_10_percent(self):
        for limit in (3_000, 49_000, 51_000, 100_000, 168_000, 254_000, 700_000):
            ladder, rounds = search_all(lambda rate: "PASS" if rate <= limit else "FAIL")
            c = analyze.capacity(ladder)
            self.assertLessEqual(c["lower"], limit)
            self.assertGreater(c["upper"], limit)
            self.assertLessEqual(c["upper"] / c["lower"], 1.101, limit)
            self.assertEqual((repeats_at(ladder, c["lower"]), repeats_at(ladder, c["upper"])), (3, 3))
            self.assertLessEqual(rounds, 14, limit)

    def test_a_blurred_limit_still_ends_with_confirmed_bounds(self):
        # Within 8% of 200,000, a run passes or fails by chance
        for seed in range(300):
            chance = random.Random(seed)
            ladder, _ = search_all(lambda rate: "PASS" if rate < 200_000 * chance.uniform(0.92, 1.08) else "FAIL")
            c = analyze.capacity(ladder)
            if c["lower"] is None:      # one bound contradicts another: said, not hidden
                self.assertIn("not monotonic", " ".join(c["notes"]))
                continue
            self.assertGreaterEqual(repeats_at(ladder, c["lower"]), 3)
            self.assertTrue(140_000 < c["lower"] < 216_000, (seed, c))
            if c["upper"] is not None:
                self.assertTrue(184_000 < c["upper"] < 260_000, (seed, c))

    def test_one_hiccup_far_below_the_limit_is_looked_at_again(self):
        hiccups = [112_000]

        def verdict(rate):
            if rate in hiccups:
                hiccups.remove(rate)
                return "FAIL"
            return "PASS" if rate <= 200_000 else "FAIL"
        ladder, _ = search_all(verdict)
        c = analyze.capacity(ladder)
        self.assertTrue(180_000 < c["lower"] <= 200_000 < c["upper"] < 220_000, c)

    def test_the_generators_limit_gives_only_a_lower_bound(self):
        ladder, _ = search_all(lambda rate: "PASS" if rate <= 180_000 else "INCONCLUSIVE")
        c = analyze.capacity(ladder)
        self.assertIsNone(c["upper"])
        self.assertTrue(164_000 < c["lower"] <= 180_000)
        self.assertEqual(repeats_at(ladder, c["lower"]), 3)

    def test_a_broken_engine_is_given_up(self):
        _, rounds = search_all(lambda rate: None)
        self.assertEqual(rounds, 1)

    def test_a_server_that_never_passes_ends_too(self):
        ladder, _ = search_all(lambda rate: "FAIL")
        self.assertIsNone(analyze.capacity(ladder)["lower"])

    def test_each_round_has_its_own_order_but_the_same_traffic(self):
        scenario = manifest.check({
            "schema_version": 1, "name": "t", "question": "?", "seed": 5, "deadline_us": 5000, "duration_s": 1, "repeats": 3,
            "rates": RATES,
            "classes": [{"name": "main", "share": 1, "connections": 1, "threads": 1, "keys": 10, "value_size": 1, "set_ratio": 0}],
            "engines": [{"name": n, "kind": "kosh", "server_cpus": "0", "generator_cpus": "1"} for n in ("a", "b", "c")]})
        rounds = [search.round_scenario(scenario, {"a": RATES, "b": [7], "c": []}, n) for n in (1, 2, 3)]
        for r in rounds:
            self.assertEqual((r["seed"], r["repeats"], [e["name"] for e in r["engines"]]), (5, 1, ["a", "b"]))
        orders = {tuple((p["engine"], p["rate"]) for p in manifest.plan(r)) for r in rounds}
        self.assertGreater(len(orders), 1)
        self.assertEqual(len({frozenset(o) for o in orders}), 1)


def bounds(lower, upper):
    return {"lower": lower, "upper": upper, "notes": []}


class CalibrationTest(unittest.TestCase):
    def test_the_layout_of_the_laptop_the_studies_run_on(self):
        # As it reported itself in the pilot: SMT off, two of ten slow cores slower still
        about = {"cpus_online": "0-1,3,6,8-17", "fast_cores": "0-1,3,6", "slow_cores": "8-17",
                 "max_khz": {**{c: "4500000" for c in (0, 1, 3, 6)}, **{c: "3600000" for c in range(8, 16)},
                             16: "2500000", 17: "2500000"}}
        self.assertEqual(calibrate.layout(about), ([0, 1, 3, 6], [9, 10, 11, 12, 13, 14, 15]))
        self.assertIsNone(calibrate.layout({**about, "fast_cores": None}))

    def test_repeats_must_be_stated_and_close(self):
        self.assertTrue(calibrate.repeat_check([50_000, 52_000, 55_000])[0])
        self.assertFalse(calibrate.repeat_check([50_000, 52_000, 55_100])[0])
        passed, why = calibrate.repeat_check([50_000, None, 50_000])
        self.assertFalse(passed)
        self.assertIn("2 of 3", why)

    def test_two_capacities_agree_only_if_both_have_a_limit(self):
        self.assertTrue(calibrate.agree(bounds(400, 440), bounds(420, 460)))
        self.assertTrue(calibrate.agree(bounds(400, 440), bounds(440, 480)))
        self.assertFalse(calibrate.agree(bounds(400, 440), bounds(300, 330)))
        self.assertFalse(calibrate.agree(bounds(400, 440), bounds(300, None)), "the generator gave up first")
        self.assertFalse(calibrate.agree(bounds(400, None), bounds(400, None)))

    def test_the_most_threads_the_generator_can_load_are_chosen(self):
        limited, good, less = bounds(600, None), bounds(400, 440), bounds(250, 270)
        self.assertEqual(calibrate.choose_threads({4: (good, good), 3: (less, less)})[:2], (4, True))
        self.assertEqual(calibrate.choose_threads({4: (limited, None), 3: (good, less), 2: (less, less)})[:2], (2, True))
        self.assertEqual(calibrate.choose_threads({4: (limited, None), 3: (good, less), 2: (less, limited)})[:2], (3, False))
        self.assertEqual(calibrate.choose_threads({4: (limited, None), 2: (limited, None)})[:2], (2, False))

    def stages(self, results, quick=False):
        """The stages that ran, the exit status and the page, if each stage ends as `results` says"""
        with tempfile.TemporaryDirectory() as out:
            c = calibrate.Calibration(argparse.Namespace(out=out, quick=quick, threads=None), [0, 1], [2])
            ran = []

            def stage(name):
                def body():
                    ran.append(name)
                    if isinstance(results.get(name), BaseException):
                        raise results[name]
                    return results.get(name, True)
                return body
            for name in calibrate.STAGES:
                setattr(c, name, stage(name))
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                code = c.run(calibrate.STAGES)
            return ran, code, (pathlib.Path(out) / "summary.md").read_text(encoding="utf-8")

    def test_no_capacity_is_measured_on_a_bad_day(self):
        self.assertEqual(self.stages({})[:2], (list(calibrate.STAGES), 0))
        for bad in (False, RuntimeError("a server died")):
            for name, expected in (("health", ["health"]), ("repeat", ["health", "repeat"])):
                ran, code, page = self.stages({name: bad})
                self.assertEqual((ran, code), (expected, 1))
                self.assertIn("no capacity was measured", page)

    def test_a_stage_that_breaks_leaves_the_others_running(self):
        ran, code, page = self.stages({"threads": RuntimeError("a server died")})
        self.assertEqual((ran, code), (list(calibrate.STAGES), 1))
        self.assertIn("a server died", page)

    def test_an_interrupt_ends_it(self):
        ran, code, _ = self.stages({"repeat": calibrate.run.Interrupted()})
        self.assertEqual((ran, code), (["health", "repeat"], 130))

    def test_every_scenario_it_makes_is_valid(self):
        args = argparse.Namespace(out="unused", quick=False, threads=None, build="", redis="")
        c = calibrate.Calibration(args, [0, 1, 3, 6], [9, 10, 11, 12, 13, 14, 15])
        made = []
        c.capacity = lambda name, scenario, *_: made.append(scenario) or {
            e["name"]: {**bounds(100_000, 110_000), "settled": True} for e in scenario["engines"]}
        c.save = lambda: None
        with contextlib.redirect_stdout(io.StringIO()):
            c.threads()
            c.baseline()
        self.assertEqual([s["classes"][0]["threads"] for s in made], [6, 3, 6])
        self.assertEqual(made[1]["rates"], [100_000, 110_000], "half the generator starts at the limit found")
        engines = {e["name"]: e for e in made[2]["engines"]}
        self.assertEqual(list(engines), ["kosh-1", "kosh-4", "redis-1", "redis-4x", "redis-io4"])
        self.assertEqual({e["server_cpus"] for n, e in engines.items() if n.endswith("-1")}, {"6"})
        self.assertEqual({e["server_cpus"] for n, e in engines.items() if not n.endswith("-1")}, {"0,1,3,6"})
        self.assertEqual({e["generator_cpus"] for e in engines.values()}, {"9,10,11,12,13,14,15"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
