#!/usr/bin/env python3
"""The large-value study, against made-up servers in which a large reply has a known cost.

Usage: test_large.py
"""

import argparse
import contextlib
import io
import json
import os
import pathlib
import sys
import tempfile
import unittest

LOADLAB = pathlib.Path(os.environ.get("LOADLAB", pathlib.Path(__file__).resolve().parents[1]))
sys.path[:0] = [str(LOADLAB), str(LOADLAB.parent)]

import analyze
import large
import manifest
import run
from test_analyze import SECOND, histogram, measured

US = 1000


def step(p99=100 * US, answered=1.0, grew=None, cost=None, factor=None):
    return {"value_ns": p99, "answered_of_offered": answered, "p99_grew_ns": grew, "cpu_per_large_ns": cost, "p99_factor": factor}


class RunTest(unittest.TestCase):
    def test_a_share_within_a_limit_is_never_too_high(self):
        c = measured("small", 100, latencies=[(900 * US, 90), (4900 * US, 5)], never_sent=5)
        self.assertEqual((large.within(c, 1000), large.within(c, 5000), large.within(c, 800)), (0.90, 0.95, 0))
        edge = analyze.upper_edge(histogram([(1000 * US, 1)])[0][0], 7)
        self.assertGreater(edge, 1000 * US)
        self.assertEqual(large.within(measured("small", 100, latencies=[(1000 * US, 100)]), 1000), 0, "its bucket ends after the limit")

    def test_cpu_time_is_that_of_all_threads_in_the_measured_seconds(self):
        samples = [{"t_ns": s * SECOND, "ticks": {"1": 100 * s + 50, "2": 30 * s}} for s in range(1, 9)]
        samples[-1]["ticks"] = {"1": 9999, "2": 9999}
        result = {"loadgen": {"measured_from_ns": 2 * SECOND, "duration_s": 5}, "cpu_samples": samples}
        self.assertAlmostEqual(large.server_cpu(result, 100), 1.3)
        self.assertIsNone(large.server_cpu({**result, "cpu_samples": samples[:2]}, 100))

    def test_commands_on_the_wrong_thread_are_noticed(self):
        self.assertTrue(large.placed([1_000_000, 3], 1000, 10, "same"), "the runner's own INFO")
        self.assertFalse(large.placed([990_000, 10_000], 990, 10, "same"))
        self.assertTrue(large.placed([10_100, 989_900], 990, 10, "other"))
        self.assertFalse(large.placed([1_000_000, 3], 990, 10, "other"))
        self.assertFalse(large.placed([500_000, 500_000], 990, 10, "other"), "small ones there too")

    def test_what_isnt_known_isnt_compared(self):
        base = {"value_ns": 100, "server_cpus": 0.4}
        loaded = {"value_ns": 300, "server_cpus": 0.5, "busiest_thread": 0.5, "large_per_s": 1000}
        self.assertEqual({k: round(v) for k, v in large.compared(base, loaded).items()}, {"p99_factor": 3, "p99_grew_ns": 200, "cpu_per_large_ns": 100_000})
        self.assertIsNone(large.compared(base, {**loaded, "busiest_thread": 0.95})["cpu_per_large_ns"], "a full thread puts work off")
        refused = large.compared(base, {**loaded, "value_ns": None})
        self.assertEqual((refused["p99_factor"], refused["p99_grew_ns"]), (None, None))

    def test_the_verdicts(self):
        def h1(*steps):
            return large.verdicts({"a": {"steps": {str(i): s for i, s in enumerate(steps)}}})["H1"]["a"]
        self.assertEqual(h1(step(factor=1.5), step(factor=2.0, answered=0.995)), "yes")
        self.assertEqual(h1(step(factor=1.5), step(factor=9, answered=0.8)), "no", "then the total suffers too")
        self.assertEqual(h1(step(factor=1.5), step(factor=None)), "undecided")
        self.assertEqual(h1(step(factor=2.5), step(factor=None)), "yes")
        self.assertEqual(h1(step(factor=None)), "undecided")

        def h2(grew, cost):     # the first step decides, by its number and not by its first digit
            return large.verdicts({"a": {"steps": {"1000": step(grew=9999, cost=1), "250": step(grew=grew, cost=cost)}}})["H2"]["a"]
        self.assertEqual((h2(300, 100), h2(301, 100), h2(None, 100), h2(5, None)), ("yes", "no", "undecided", "undecided"))

        def between(name, one, two, a, b):
            return large.verdicts({one: {"steps": {"250": step(grew=a)}}, two: {"steps": {"250": step(grew=b)}}})[name]["250"]
        h3 = [between("H3", "kosh-2-same", "kosh-2-other", 100, b) for b in (51, 50, None)]
        self.assertEqual(h3, ["yes", "no", "undecided"])
        h4 = [between("H4", "kosh-1", "redis-1", a, 100) for a in (101, 100, None)]
        self.assertEqual(h4, ["yes", "no", "undecided"])


class StudyTest(unittest.TestCase):
    """A thread takes 1 us for a small request and COST for a large one. The
    small p99 is 50 us and one large reply, or two thirds of that if the large
    keys are on the other thread."""
    COST = {"kosh": 200 * US, "redis": 100 * US}
    LIMIT = {"kosh-1": 420_000, "kosh-2": 600_000, "redis-1": 400_000}

    def study(self, stages=("small", "large"), stop_after=None, wrong_thread=False):
        order, test = [], self

        def result(scenario, engine, planned):
            seconds, classes, small, big = scenario["duration_s"], [], 0, 0
            for c in scenario["classes"]:
                rate = manifest.class_rate(c, planned["rate"])
                small, big = (rate, big) if c["name"] == "small" else (small, rate)
            other = any(c["tag"] == large.LARGE_TAGS["other"] for c in scenario["classes"]) and engine["threads"] == 2 and not wrong_thread
            p99 = 50 * US + (test.COST[engine["kind"]] * 2 // (3 if other else 2) if big else 0)
            for c in scenario["classes"]:
                n = manifest.class_rate(c, planned["rate"]) * seconds
                bad = {"late": n // 2} if c["name"] == "large" or small > test.LIMIT[engine["name"]] else {}
                classes.append(measured(c["name"], n, latencies=[(p99, n)], **bad))
            cpus = 0.1 + small / 1e6 + big * test.COST[engine["kind"]] / 1e9
            ran = [small * seconds + (0 if other else big * seconds), big * seconds if other else 0]
            before = [{"commands": 0}, {"commands": 0}] if engine["threads"] == 2 else []
            after = [{"commands": c} for c in ran] if before else []
            return {**planned, "server_commands": [], "generator_command": [], "cpu_samples": [
                        {"t_ns": s * SECOND, "ticks": {"1": round(s * 100 * cpus)}, "mhz": 2000} for s in range(seconds + 1)],
                    "counters_before": [{"total_commands_processed": 0, "threads": before}],
                    "counters_after": [{"total_commands_processed": sum(ran), "threads": after}],
                    "loadgen": {"measured_from_ns": 0, "duration_s": seconds, "deadline_us": scenario["deadline_us"], "classes": classes}}

        def run_bundle(scenario, out, build, redis):
            if stop_after is not None and len(order) == stop_after:
                return 130
            scenario = manifest.recheck(scenario)
            order.append((out.name, scenario))
            runs = manifest.plan(scenario)
            (out / "runs").mkdir(parents=True)
            run.write_json(out / "manifest.json", {"schema_version": 1, "scenario": scenario, "runs": runs})
            run.write_json(out / "environment.json", {
                "schema_version": 1, "cpu": "Test", "kernel": "6", "cpus_online": "0-15", "smt": "off", "turbo_off": "0", "power_profile": "p",
                "virtual_machine": None, "git_commit": "c" * 40, "compiler": "cc", "build_type": "Release", "clock_ticks_per_second": 100,
                "warnings": [], "binaries": {"kosh-loadgen": {"version": "", "sha256": "g"}}})
            engines = {e["name"]: e for e in scenario["engines"]}
            for planned in runs:
                directory = out / "runs" / planned["id"]
                directory.mkdir()
                run.write_json(directory / "status.json", {"status": "ok", "reasons": []})
                run.write_json(directory / "result.json", result(scenario, engines[planned["engine"]], planned))
            return 0

        saved, run.run_bundle = run.run_bundle, run_bundle
        try:
            with tempfile.TemporaryDirectory() as out, contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                study = large.LargeStudy(argparse.Namespace(out=out, quick=False, threads=None, clock=None, build="", redis=""), [3, 6], list(range(9, 16)))
                code = study.run(stages)
                text = (pathlib.Path(out) / "summary.md").read_text(encoding="utf-8")
                json.loads((pathlib.Path(out) / "summary.json").read_text(encoding="utf-8"))
        finally:
            run.run_bundle = saved
        return study, code, order, text

    def test_it_finds_what_the_made_up_servers_do(self):
        study, code, order, text = self.study()
        self.assertEqual(code, 0, text)
        stage = study.summary["stages"]["large"]
        found = study.summary["stages"]["small"]
        self.assertEqual(stage["small_rates"], {n: analyze.three_digits(found[n]["lower"] / 2) for n in self.LIMIT})
        for name, case in stage["cases"].items():
            self.assertEqual(sorted(map(int, case["steps"])), large.LARGE_RATES)
            first = case["steps"]["250"]
            cost = self.COST[case["engine"].split("-")[0]]
            self.assertAlmostEqual(first["cpu_per_large_ns"] / cost, 1, delta=0.1, msg=name)
            self.assertAlmostEqual(first["p99_grew_ns"] / (cost * (2 / 3 if name == "kosh-2-other" else 1)), 1, delta=0.02, msg=name)
            self.assertAlmostEqual(first["large_bytes_per_s"], 250 * 262144)
        self.assertEqual(stage["verdicts"]["H1"], dict.fromkeys(("kosh-1", "redis-1", "kosh-2-same", "kosh-2-other"), "yes"))
        self.assertEqual({v for h in ("H2", "H3", "H4") for v in stage["verdicts"][h].values()}, {"yes"})
        self.assertIn("| kosh-2-other | 3,000 | 786 |", text)

    def test_the_small_requests_are_the_same_with_and_without_large_ones(self):
        study, _, order, _ = self.study()
        rates = study.summary["stages"]["large"]["small_rates"]
        measured_with = [s for name, s in order if not name.startswith("round-")]
        self.assertEqual(len(measured_with), 3 * (4 + 3), "four cases and three baselines, three times")
        for s in measured_with:
            small = s["classes"][0]
            offered = small["rate"] or s["engines"][0]["rates"][0]
            self.assertEqual(offered, rates[s["engines"][0]["name"]], s["name"])
            self.assertEqual({k: small[k] for k in large.SMALL}, large.SMALL)
            self.assertEqual([c["judged"] for c in s["classes"]], [True, False][:len(s["classes"])])

    def test_every_round_has_every_case_in_its_own_order(self):
        _, _, order, _ = self.study()
        names = [name.rsplit("-", 1)[0] for name, s in order if not name.startswith("round-")]
        rounds = [names[i:i + 7] for i in range(0, 21, 7)]
        self.assertEqual([len(set(r)) for r in rounds], [7, 7, 7])
        self.assertNotEqual(rounds[0], rounds[1])
        seeds = {s["order_seed"] for name, s in order if not name.startswith("round-")}
        self.assertEqual(len(seeds), 3, "the steps are in another order too")

    def test_keys_on_the_wrong_thread_fail_the_study(self):
        study, code, _, text = self.study(wrong_thread=True)
        self.assertEqual(code, 1)
        self.assertEqual({m.split("/")[0] for m in study.summary["stages"]["large"]["misplaced"]}, {"kosh-2-other"})
        self.assertIn("**FAIL**", text)

    def test_an_interruption_keeps_the_rounds_done(self):
        _, _, order, _ = self.study()
        searched = sum(name.startswith("round-") for name, _ in order)
        study, code, _, text = self.study(stop_after=searched + 7)
        self.assertEqual(code, 130)
        self.assertEqual(len(study.summary["stages"]["large"]["cases"]), 4)
        self.assertIn("next to large ones", text)

    def test_nothing_without_a_capacity(self):
        _, code, _, text = self.study(stages=("large",))
        self.assertEqual(code, 1)
        self.assertIn("no server's capacity is known", text)


if __name__ == "__main__":
    unittest.main()
