#!/usr/bin/env python3
"""The hot-key study, against made-up servers whose capacity is known.

Usage: test_skew.py
"""

import argparse
import contextlib
import io
import os
import pathlib
import sys
import tempfile
import unittest

LOADLAB = pathlib.Path(os.environ.get("LOADLAB", pathlib.Path(__file__).resolve().parents[1]))
sys.path[:0] = [str(LOADLAB), str(LOADLAB.parent)]

import analyze
import manifest
import run
import search
import skew


def bounds(lower, upper):
    return {"lower": lower, "upper": upper}


class ModelTest(unittest.TestCase):
    def test_capacity_falls_as_the_busiest_share_grows(self):
        self.assertEqual(skew.predicted(bounds(800, 880), 0.5, 0.8), bounds(500, 550))
        self.assertEqual(skew.predicted(bounds(800, None), 0.5, 0.8), bounds(500, None))
        self.assertEqual(skew.predicted(bounds(800, 880), 1.0, 1.0), bounds(800, 880), "one owner loses nothing")

    def test_only_bounds_that_dont_overlap_differ(self):
        expected = bounds(500, 550)
        for found, verdict in ((bounds(520, 570), "as H1"), (bounds(450, 510), "as H1"), (bounds(549, 600), "as H1"),
                               (bounds(550, 600), "more"), (bounds(700, 770), "more"), (bounds(450, 500), "less"), (bounds(300, 330), "less"),
                               # The generator gave up first: enough to say more, never enough to say "as predicted"
                               (bounds(700, None), "more"), (bounds(520, None), "undecided"), (bounds(None, 520), "undecided"),
                               (bounds(None, 400), "less")):
            self.assertTrue(skew.compare(expected, found).startswith(verdict), (found, skew.compare(expected, found)))
        self.assertTrue(skew.compare(bounds(500, None), bounds(700, 770)).startswith("undecided"))

    def test_recovery_counts_until_it_stays_good(self):
        def of(*good):
            return skew.timeline({"scheduled": [100] * len(good), "good": list(good)}, 3)
        calm = of(100, 99, 100, 100, 99, 100)
        self.assertEqual((calm["bad_seconds_before"], calm["bad_seconds_after"], calm["recovered_after_s"]), (0, 0, 0))
        hit = of(100, 98, 100, 40, 100, 90, 100)       # good again for a second, then not
        self.assertEqual((hit["bad_seconds_before"], hit["bad_seconds_after"], hit["recovered_after_s"]), (1, 2, 3))
        self.assertEqual((hit["worst_before"], hit["worst_after"]), (0.98, 0.40))
        self.assertIsNone(of(100, 100, 100, 100, 50)["recovered_after_s"], "still bad at the end")


class StudyTest(unittest.TestCase):
    SHARES = {None: 0.5, 1.5: 0.62, 2.0: 0.74}
    FEW_KEYS_HELP = {"kosh-1": 1.5, "redis-1": 1.0}
    UNIFORM = {"kosh-1": 420_000, "kosh-2": 600_000, "redis-1": 400_000, "redis-2x": 800_000}

    def capacity(self, engine, zipf_s):
        """Redis does what H1 says, Kosh loses only a third of that"""
        share = self.SHARES[zipf_s] if engine in ("kosh-2", "redis-2x") else 1
        loss = 1 - 0.5 / share if share < 1 else 0
        return self.UNIFORM[engine] * (1 - (loss / 3 if engine == "kosh-2" else loss))

    def study(self, stages=("skew",), stop_after=None, minutes=None, kind=skew.SkewStudy):
        """Runs the study on made-up servers. Returns it, the exit status and the names of the bundles in order."""
        order, test = [], self

        def run_bundle(scenario, out, build, redis):
            if stop_after is not None and len(order) == stop_after:
                return 130
            order.append(out.parent.name)
            target = f"{scenario['deadline_us'] / 1000:g}ms-".replace(".", "-")
            test.assertIn(target, out.parent.name, "each target with its own deadline")
            out.mkdir(parents=True)
            run.write_json(out / "manifest.json", {"schema_version": 1, "scenario": scenario, "runs": manifest.plan(scenario)})
            return 0

        def analysis(paths):
            zipf_s, runs, engines = None, [], {}
            for path in paths:
                saved = analyze.json.loads((path / "manifest.json").read_text())
                zipf_s, keys = (saved["scenario"]["classes"][0][k] for k in ("zipf_s", "keys"))
                for r in saved["runs"]:
                    share = test.SHARES[zipf_s] if r["engine"] in ("kosh-2", "redis-2x") else 1.0
                    good = r["rate"] <= test.capacity(r["engine"], zipf_s) * (
                        # On one CPU, hot keys speed Kosh up, and so do few keys
                        test.FEW_KEYS_HELP[r["engine"]] if keys == 1000 else 1.5 if zipf_s and r["engine"] == "kosh-1" and kind is skew.Again else 1)
                    runs.append({**r, "status": "ok", "verdict": "PASS" if good else "FAIL", "good_fraction": 1.0 if good else 0.5, "busiest_thread": 1,
                                 "limit": None if good else "server", "owner_shares": [share, 1 - share] if share < 1 else [1.0]})
            for name in dict.fromkeys(r["engine"] for r in runs):
                mine = [r for r in runs if r["engine"] == name]
                ladder = [analyze.analyze_rate(rate, [r for r in mine if r["rate"] == rate], []) for rate in sorted({r["rate"] for r in mine})]
                engines[name] = {"ladder": ladder, "capacity": analyze.capacity(ladder)}
            return {"runs": runs, "engines": engines}

        saved = run.run_bundle, analyze.analyze, analyze.write, skew.MAX_MINUTES
        run.run_bundle, analyze.analyze, analyze.write = run_bundle, analysis, lambda result, out: None
        if minutes is not None:
            skew.MAX_MINUTES = minutes
        try:
            with tempfile.TemporaryDirectory() as out, contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                study = kind(argparse.Namespace(out=out, quick=False, threads=None, clock=None, build="", redis=""), [3, 6], list(range(9, 16)))
                code = study.run(stages)
                text = (pathlib.Path(out) / "summary.md").read_text(encoding="utf-8")
        finally:
            run.run_bundle, analyze.analyze, analyze.write, skew.MAX_MINUTES = saved
        return study, code, order, text

    def test_the_verdicts_fit_the_made_up_servers(self):
        study, code, _, text = self.study()
        self.assertEqual(code, 0, text)
        stage = study.summary["stages"]["skew"]
        self.assertTrue(stage["settled"])
        self.assertEqual({t: sorted(levels["uniform"]) for t, levels in stage["targets"].items()},
                         {"1000": ["kosh-1", "kosh-2", "redis-1", "redis-2x"], "5000": ["kosh-2", "redis-2x"]})
        hot = stage["targets"]["1000"]["Zipf 2.0"]
        self.assertEqual({name: e["verdict"] for name, e in hot.items()},
                         {"kosh-1": "as H1 predicts", "kosh-2": "more than H1 predicts", "redis-1": "as H1 predicts", "redis-2x": "as H1 predicts"})
        for level in skew.SKEWS:
            zipf_s = skew.LEVELS[level].get("zipf_s")
            for name, e in stage["targets"]["1000"][level].items():
                self.assertTrue(e["lower"] <= self.capacity(name, zipf_s) < e["upper"], (name, zipf_s, e))
        self.assertIn("more than H1 predicts", text)
        self.assertNotIn("Not every search was settled", text)

    def test_the_searches_take_turns(self):
        _, _, order, _ = self.study()
        first, second = order[:6], order[6:12]
        self.assertEqual(len(set(first)), 6, "every skew and target once before any has a second round")
        self.assertEqual(len(set(second)), 6)
        self.assertNotEqual(first, second, "in another order each time")

    def test_what_is_known_survives_an_interruption_and_the_end_of_the_time(self):
        study, code, _, text = self.study(stop_after=14)
        self.assertEqual(code, 130)
        self.assertIn("1000", study.summary["stages"]["skew"]["targets"])
        self.assertIn("Not every search was settled", text)
        study, code, order, text = self.study(minutes=0.5)
        self.assertEqual((code, order), (0, []))
        self.assertIn("Not every search was settled", text)

    def test_the_shift_runs_at_80_percent_of_what_was_found(self):
        study, *_ = self.study()
        seen = {}
        study.bundle = lambda scenario, name: seen.update(scenario) or [
            {"id": e["name"], "engine": e["name"], "verdict": "PASS", "reason": ""} for e in scenario["engines"]]
        study.measured = lambda name, run_id: {"classes": [{"windows": {"scheduled": [10] * 60, "good": [10] * 30 + [5] + [10] * 29}}]}
        self.assertTrue(study.shift())
        found = study.summary["stages"]["skew"]["targets"]["1000"]["Zipf 2.0"]
        self.assertEqual({e["name"]: e["rates"] for e in seen["engines"]},
                         {n: [analyze.three_digits(0.8 * found[n]["lower"])] for n in ("kosh-2", "redis-2x")})
        self.assertEqual((seen["deadline_us"], seen["repeats"], seen["classes"][0]["zipf_s"], seen["classes"][0]["shift_by"]), (1000, 3, 2.0, 1))
        self.assertEqual([r["recovered_after_s"] for r in study.summary["stages"]["shift"]["runs"]], [1, 1])
        self.assertIn("The hot keys change owners at 30 s", study.markdown())

    def test_the_second_sitting_asks_what_the_first_left_open(self):
        study, code, order, text = self.study(skew.Again.STAGES[3:], kind=skew.Again)
        self.assertEqual(code, 0, text)
        self.assertEqual(set(order), {"0-5ms-uniform", "0-5ms-zipf-1-5", "0-5ms-zipf-2-0", "cache-1ms-uniform", "cache-1ms-zipf-2-0",
                                      "cache-1ms-uniform-1-000-keys"})
        stages = study.summary["stages"]
        self.assertEqual({n: e["verdict"] for n, e in stages["skew"]["targets"]["500"]["Zipf 2.0"].items()},
                         {"kosh-2": "more than H1 predicts", "redis-2x": "as H1 predicts"})
        self.assertEqual(set(stages["cache"]["verdicts"]), {"kosh-1", "redis-1"})
        self.assertTrue(stages["cache"]["verdicts"]["kosh-1"].startswith("yes"), text)
        self.assertIn("99% within 0.5 ms", text)

    def test_few_keys_must_come_close_to_hot_ones(self):
        def verdict(hot, few):
            return skew.cache_verdict({"Zipf 2.0": {"e": hot}, "uniform, 1,000 keys": {"e": few}}, "e").split(":")[0]
        self.assertEqual(verdict(bounds(600, 640), bounds(540, 580)), "yes")
        self.assertEqual(verdict(bounds(600, 640), bounds(400, 440)), "no")
        self.assertEqual(verdict(bounds(600, 640), bounds(530, 570)), "undecided")
        self.assertEqual(verdict(bounds(600, 640), bounds(None, None)), "undecided")
        self.assertEqual(verdict({}, bounds(1, 2)), "undecided")

    def test_no_shift_without_a_capacity(self):
        study, code, _, text = self.study(stages=("shift",))
        self.assertEqual(code, 1)
        self.assertIn("no capacity is known", text)


if __name__ == "__main__":
    unittest.main()
