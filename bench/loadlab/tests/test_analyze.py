#!/usr/bin/env python3
"""The LoadLab analysis, on made-up runs whose right answer is known.

Usage: test_analyze.py
"""

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree

LOADLAB = pathlib.Path(os.environ.get("LOADLAB", pathlib.Path(__file__).resolve().parents[1]))
sys.path[:0] = [str(LOADLAB), str(LOADLAB.parent)]

import analyze
import manifest
import report

SUB_BITS = 7
SECOND = 10**9
OUTCOMES = ("good", "late", "wrong", "server_error", "never_sent", "no_reply", "connection_lost")


def bucket_of(value):
    if value < 1 << SUB_BITS:
        return value
    shift = value.bit_length() - 1 - SUB_BITS
    return ((shift + 1) << SUB_BITS) + (value >> shift) - (1 << SUB_BITS)


def histogram(values):
    """[(latency, how many)] as the generator writes it"""
    return sorted([bucket_of(value), count] for value, count in values)


def measured(name, scheduled, lag_ns=1000, latencies=None, p99="ok", **outcomes):
    """One class's part of the generator's JSON. Requests not named otherwise are good."""
    counts = {**dict.fromkeys(OUTCOMES, 0), **outcomes}
    counts["good"] = scheduled - sum(counts.values())
    answered = scheduled - counts["never_sent"] - counts["no_reply"] - counts["connection_lost"]
    latencies = latencies or [(200_000, answered)]
    value = analyze.quantile(histogram(latencies), SUB_BITS, 990, scheduled)
    rows = [{"name": n, "status": p99 if n != "p50" else "ok", "value_ns": value or 0} for n in ("p50", "p90", "p99", "p99.9", "p99.99")]
    return {"name": name, "scheduled": scheduled, "outcomes": counts, "intended": rows,
            "histograms": {"sub_bits": SUB_BITS, "intended": histogram(latencies), "actual": [],
                           "lag": histogram([(lag_ns, scheduled)])}}


def scenario(**changes):
    raw = {"schema_version": 1, "name": "test", "question": "?", "seed": 1, "deadline_us": 5000, "warmup_s": 0,
           "duration_s": 10, "repeats": 3, "rates": [1000, 1250],
           "classes": [{"name": "main", "share": 1, "connections": 4, "threads": 1, "keys": 100, "value_size": 64, "set_ratio": 0}],
           "engines": [{"name": "kosh", "kind": "kosh", "server_cpus": "0", "generator_cpus": "1"}]}
    raw.update(changes)
    return raw


class BundleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="loadlab analysis ")
        self.addCleanup(self.tmp.cleanup)
        self.dir = pathlib.Path(self.tmp.name)

    def bundle(self, raw, behave, name="bundle", **environment):
        """Writes a bundle. `behave(run)` returns the classes' measurements,
        optionally with how busy the server was, or a status that isn't ok."""
        checked = manifest.check(raw)
        runs = manifest.plan(checked)
        path = self.dir / name
        (path / "runs").mkdir(parents=True)
        about = {"schema_version": 1, "cpu": "Test CPU", "kernel": "6", "cpus_online": "0-1", "smt": "off", "turbo_off": "0",
                 "power_profile": "performance", "virtual_machine": None, "git_commit": "c" * 40, "compiler": "cc",
                 "build_type": "Release", "clock_ticks_per_second": 100, "warnings": [],
                 "binaries": {"kosh": {"version": "kosh-server 1", "sha256": "k"}, "kosh-loadgen": {"version": "", "sha256": "g"}}}
        about.update(environment)
        (path / "environment.json").write_text(json.dumps(about))
        (path / "manifest.json").write_text(json.dumps({"schema_version": 1, "scenario": checked, "runs": runs}))
        for run in runs:
            did = behave(run)
            if did is None:
                continue        # never started
            directory = path / "runs" / run["id"]
            directory.mkdir()
            if isinstance(did, str):
                (directory / "status.json").write_text(json.dumps({"status": did, "reasons": [] if did == "running" else ["because"]}))
                continue
            classes, busy = did if isinstance(did, tuple) else (did, 0.5)
            (directory / "status.json").write_text(json.dumps({"status": "ok", "reasons": []}))
            duration = checked["duration_s"]
            samples = [{"t_ns": s * SECOND, "ticks": {"11": int(s * 100 * busy), "12": 0}, "mhz": 3000 if s else None}
                       for s in range(-1, duration + 3)]
            counters = {"total_commands_processed": 0, "threads": []}
            (directory / "result.json").write_text(json.dumps({
                **run, "server_commands": [["kosh-server"]], "generator_command": ["kosh-loadgen"],
                "counters_before": [counters], "counters_after": [{**counters, "total_commands_processed": 5}],
                "cpu_samples": samples,
                "loadgen": {"measured_from_ns": 0, "duration_s": duration, "deadline_us": checked["deadline_us"], "classes": classes}}))
        return path

    def analyze(self, raw, behave):
        return analyze.analyze([self.bundle(raw, behave)])

    def healthy(self, run, **changes):
        return [measured("main", run["rate"] * 10, **changes)]

    def failing(self, run, share=0.05, **changes):
        return [measured("main", run["rate"] * 10, late=int(run["rate"] * 10 * share), **changes)]


class VerdictTest(BundleTest):
    def one(self, behave, **changes):
        run, = self.analyze(scenario(repeats=1, rates=[1000], **changes), behave)["runs"]
        return run

    def test_the_edge_of_the_target(self):
        # 10,000 requests: 9,900 good is 99%, 9,899 isn't
        self.assertEqual(self.one(lambda r: self.healthy(r, late=100))["verdict"], "PASS")
        self.setUp()
        run = self.one(lambda r: self.healthy(r, late=101))
        self.assertEqual((run["verdict"], run["reason"]), ("FAIL", "98.99% good"))

    def test_98_percent_success_never_passes(self):
        for i, outcome in enumerate(OUTCOMES[1:]):
            self.setUp()
            run = self.one(lambda r: self.healthy(r, **{outcome: 200}))
            self.assertEqual(run["verdict"], "FAIL", outcome)
            self.assertAlmostEqual(run["good_fraction"], 0.98, msg=outcome)

    def test_few_errors_are_too_many(self):
        self.assertEqual(self.one(lambda r: self.healthy(r, server_error=10))["verdict"], "PASS")
        self.setUp()
        run = self.one(lambda r: self.healthy(r, wrong=4, server_error=4, connection_lost=3))
        self.assertEqual(run["verdict"], "FAIL")
        self.assertIn("errors", run["reason"])

    def test_a_late_generator_excuses_a_failure_but_not_a_pass(self):
        # On time means at most 500 us late, a tenth of the deadline
        self.assertEqual(self.one(lambda r: self.failing(r, lag_ns=490_000))["verdict"], "FAIL")
        self.setUp()
        run = self.one(lambda r: self.failing(r, lag_ns=520_000))
        self.assertEqual((run["verdict"], run["limit"]), ("INCONCLUSIVE", "generator"))
        self.setUp()
        self.assertEqual(self.one(lambda r: self.healthy(r, lag_ns=520_000))["verdict"], "PASS")

    def test_a_rate_that_was_not_sent_is_no_pass(self):
        def behave(run, sent):
            return [measured("main", sent)]
        even = [{**scenario()["classes"][0], "arrivals": "constant"}]
        self.assertEqual(self.one(lambda r: behave(r, 9910), classes=even)["verdict"], "PASS")
        self.setUp()
        run = self.one(lambda r: behave(r, 9890), classes=even)
        self.assertEqual(run["verdict"], "INCONCLUSIVE")
        self.assertIn("989 requests/s were sent, not 1,000", run["reason"])
        self.assertIsNone(run["limit"], "it met the target, so nothing limited it")
        # Of 10,000 random arrivals, 300 more or fewer are chance
        for sent, verdict in ((9710, "PASS"), (10290, "PASS"), (9690, "INCONCLUSIVE"), (10310, "INCONCLUSIVE")):
            self.setUp()
            self.assertEqual(self.one(lambda r: behave(r, sent))["verdict"], verdict, sent)

    def test_chance_excuses_less_the_more_is_sent(self):
        # 1% of 1,000,000 is far more than chance explains, so the 1% decides
        for sent, verdict in ((990_100, "PASS"), (989_000, "INCONCLUSIVE")):
            self.setUp()
            run, = self.analyze(scenario(repeats=1, rates=[100_000]), lambda r: [measured("main", sent)])["runs"]
            self.assertEqual(run["verdict"], verdict, sent)

    def test_who_was_the_limit(self):
        for lag, busy, limit in ((1000, 0.95, "server"), (10**7, 0.95, "unclear: server and generator both"),
                                 (10**7, 0.5, "generator"), (1000, 0.5, "unexplained: neither was busy")):
            self.setUp()
            run = self.one(lambda r: (self.failing(r, lag_ns=lag), busy))
            self.assertEqual(run["limit"], limit)
            self.assertAlmostEqual(run["busiest_thread"], busy, places=2)
        self.setUp()
        self.assertIsNone(self.one(lambda r: (self.healthy(r), 0.95))["limit"])

    def test_outcomes_that_do_not_add_up_are_refused(self):
        def behave(run):
            classes = self.healthy(run)
            classes[0]["outcomes"]["never_sent"] += 1
            return classes
        with self.assertRaises(analyze.BadBundle):
            self.one(behave)

    def test_every_judged_class_must_pass(self):
        classes = [scenario()["classes"][0], {"name": "large", "rate": 10, "connections": 1, "threads": 1, "keys": 5,
                                              "value_size": 100000, "set_ratio": 0, "tag": "large"}]
        engine = {**scenario()["engines"][0], "generator_cpus": "1-2"}

        def behave(run):
            return [measured("main", 10000), measured("large", 100, late=50)]
        run = self.one(behave, classes=classes, engines=[engine])
        self.assertEqual((run["verdict"], run["reason"]), ("FAIL", "large: 50.00% good"))
        self.setUp()
        run = self.one(behave, classes=[classes[0], {**classes[1], "judged": False}], engines=[engine])
        self.assertEqual(run["verdict"], "PASS")
        self.assertEqual(run["classes"]["large"]["verdict"], "FAIL", "it is still shown")


class CapacityTest(BundleTest):
    def capacity(self, behave, rates, repeats=3):
        result = self.analyze(scenario(rates=rates, repeats=repeats), behave)
        return result["engines"]["kosh"]["capacity"], result

    def up_to(self, limit):
        return lambda r: self.healthy(r) if r["rate"] <= limit else self.failing(r)

    def test_both_bounds(self):
        c, _ = self.capacity(self.up_to(1250), [1000, 1250, 1560, 1950])
        self.assertEqual((c["lower"], c["upper"], c["notes"]), (1250, 1560, []))
        self.assertEqual(c["next_rates"], [1400])

    def test_everything_passes_or_nothing_does(self):
        c, _ = self.capacity(self.up_to(9999), [1000, 1250])
        self.assertEqual((c["lower"], c["upper"], c["next_rates"]), (1250, None, [1560]))
        self.assertIn("the real limit is higher", c["notes"][0])
        self.setUp()
        c, _ = self.capacity(self.up_to(0), [1000, 1250])
        self.assertEqual((c["lower"], c["upper"], c["next_rates"]), (None, 1000, [800]))

    def test_close_bounds_need_no_more_runs(self):
        c, result = self.capacity(self.up_to(1000), [1000, 1040])
        self.assertEqual(c["next_rates"], [])
        self.assertIn("more rates wouldn't tell much more", report.markdown(result))

    def test_one_failed_repeat_decides_nothing(self):
        c, result = self.capacity(lambda r: self.failing(r) if r["rate"] > 1250 or (r["rate"], r["repeat"]) == (1250, 2)
                                  else self.healthy(r), [1000, 1250, 1560])
        self.assertEqual((c["lower"], c["upper"]), (1000, 1560))
        self.assertIn("undecided: 1,250", c["notes"])
        # Two of three do
        self.setUp()
        c, _ = self.capacity(lambda r: self.failing(r) if r["rate"] >= 1250 and r["repeat"] > 1 else self.healthy(r), [1000, 1250])
        self.assertEqual((c["lower"], c["upper"]), (1000, 1250))

    def test_a_generator_at_its_limit_is_no_upper_bound(self):
        c, result = self.capacity(lambda r: self.healthy(r) if r["rate"] < 1500 else self.failing(r, lag_ns=10**7), [1000, 1560])
        self.assertEqual((c["lower"], c["upper"]), (1000, None))
        self.assertEqual(result["engines"]["kosh"]["ladder"][1]["verdicts"], {"PASS": 0, "FAIL": 0, "INCONCLUSIVE": 3})

    def test_a_failure_below_a_pass_is_shown(self):
        c, _ = self.capacity(lambda r: self.failing(r) if (r["rate"], r["repeat"]) == (1000, 1) else self.healthy(r), [1000, 1250])
        self.assertEqual(c["lower"], 1250)
        self.assertIn("not monotonic: a run failed at 1,000", c["notes"][0])
        self.setUp()
        c, _ = self.capacity(lambda r: self.failing(r) if r["rate"] == 1000 else self.healthy(r), [1000, 1250])
        self.assertEqual((c["lower"], c["upper"], c["next_rates"]), (None, None, [1000, 1250]))

    def test_a_partial_bundle(self):
        """Runs that failed or never happened count for nothing, but they are listed"""
        def behave(run):
            if run["rate"] == 1250:
                return {1: "failed", 2: "running", 3: None}[run["repeat"]]
            return self.healthy(run) if run["repeat"] < 3 else "invalid"
        c, result = self.capacity(behave, [1000, 1250])
        self.assertEqual((c["lower"], c["upper"]), (None, None))
        self.assertEqual(sorted(c["next_rates"]), [1000, 1250])
        page = report.markdown(result)
        for text in ("failed: because", "running: the runner itself was killed", "it never ran", "invalid: because"):
            self.assertIn(text, page)

    def test_fewer_repeats_are_a_first_look(self):
        c, _ = self.capacity(self.up_to(1000), [1000, 1250], repeats=1)
        self.assertEqual((c["lower"], c["upper"]), (1000, 1250))
        self.assertIn("a first look, not a result", c["notes"][0])


class MergeTest(BundleTest):
    def merged(self, behave, **changes):
        result = self.analyze(scenario(rates=[1000], **changes), behave)
        return result["engines"]["kosh"]["ladder"][0]["classes"]["main"]["p99"], result

    def test_p99s_are_never_averaged(self):
        # Two repeats at 100 us, one with 4% at 4 ms. The p99s are 100, 100 and
        # 4,000 us and average to 1.4 ms, but 1.33% of all requests took 4 ms
        slow = [(100_000, 9600), (4_000_000, 400)]
        p99, _ = self.merged(lambda r: self.healthy(r, latencies=slow if r["repeat"] == 2 else [(100_000, 10000)]))
        self.assertAlmostEqual(p99["value_ns"], 4_000_000, delta=40_000)
        self.assertAlmostEqual(p99["low_ns"], 100_000, delta=1000)
        self.assertAlmostEqual(p99["high_ns"], 4_000_000, delta=40_000)
        # With 2% it is 0.67% of all, so the p99 of all is 100 us
        self.setUp()
        slow = [(100_000, 9800), (4_000_000, 200)]
        p99, _ = self.merged(lambda r: self.healthy(r, latencies=slow if r["repeat"] == 2 else [(100_000, 10000)]))
        self.assertAlmostEqual(p99["value_ns"], 100_000, delta=1000)

    def test_a_percentile_nobody_could_state_is_not_a_zero(self):
        p99, result = self.merged(lambda r: self.healthy(r, p99="client_late" if r["repeat"] == 3 else "ok"))
        self.assertEqual(p99, {"value_ns": None, "low_ns": None, "high_ns": None})
        row = next(line for line in report.markdown(result).splitlines() if line.startswith("| 1,000 |"))
        self.assertTrue(row.endswith("| N/A |"), row)
        self.assertNotIn(" 0 ns", row)

    def test_unanswered_requests_are_slower_than_all_others(self):
        self.assertEqual(analyze.quantile([[5, 98]], SUB_BITS, 990, 98), 5)
        self.assertIsNone(analyze.quantile([[5, 98]], SUB_BITS, 990, 100))
        self.assertEqual(analyze.quantile([[5, 99]], SUB_BITS, 990, 100), 5)
        self.assertIsNone(analyze.quantile([], SUB_BITS, 990))

    def test_buckets_are_the_generators(self):
        for value in (0, 1, 127, 128, 129, 255, 256, 5_000_000, 2**40 + 12345):
            edge = analyze.upper_edge(bucket_of(value), SUB_BITS)
            self.assertGreaterEqual(edge, value)
            self.assertLessEqual(edge, value * (1 + 1 / 128))
            self.assertEqual(bucket_of(edge), bucket_of(value))
            self.assertEqual(bucket_of(edge + 1), bucket_of(value) + 1)

    def test_more_repeats_from_another_bundle(self):
        first = self.bundle(scenario(rates=[1000], repeats=2), self.healthy, "first")
        second = self.bundle(scenario(rates=[1000, 1250], repeats=1), lambda r: self.failing(r) if r["rate"] == 1250 else self.healthy(r), "second")
        result = analyze.analyze([first, second])
        ladder = result["engines"]["kosh"]["ladder"]
        self.assertEqual([(s["rate"], s["repeats"]) for s in ladder], [(1000, 3), (1250, 1)])
        self.assertIn("second/", report.markdown(result))

    def test_bundles_that_differ_are_not_mixed(self):
        first = self.bundle(scenario(), self.healthy, "first")
        others = [(scenario(deadline_us=9000), {}, "deadline_us"), (scenario(seed=2), {}, "seed"),
                  (scenario(), {"smt": "on"}, "smt"),
                  (scenario(), {"binaries": {"kosh": {"version": "", "sha256": "other"}}}, "kosh differs (checksums)"),
                  (scenario(engines=[{**scenario()["engines"][0], "threads": 2}]), {}, "kosh differs (engines)")]
        for i, (raw, environment, word) in enumerate(others):
            other = self.bundle(raw, self.healthy, f"other-{i}", **environment)
            with self.assertRaises(analyze.BadBundle) as caught:
                analyze.analyze([first, other])
            self.assertIn(word, str(caught.exception))


class ShareTest(unittest.TestCase):
    def test_the_owner_of_a_key_is_the_thread_that_ran_it(self):
        zero = {"commands": 10, "forwarded_out": 10, "ran_for_others": 10}
        # Thread 0's clients sent 100, of which it passed 60 on; thread 1's sent 50, and it passed 20 on
        after = [{"commands": 70, "forwarded_out": 70, "ran_for_others": 30}, {"commands": 100, "forwarded_out": 30, "ran_for_others": 70}]
        shares = analyze.key_owner_shares({"counters_before": [{"threads": [zero, zero]}], "counters_after": [{"threads": after}]})
        self.assertEqual(shares, [60 / 150, 90 / 150])

    def test_several_processes_and_one(self):
        def counters(*totals):
            return [{"total_commands_processed": n, "threads": []} for n in totals]
        self.assertEqual(analyze.key_owner_shares({"counters_before": counters(5, 5), "counters_after": counters(15, 35)}), [0.25, 0.75])
        self.assertEqual(analyze.key_owner_shares({"counters_before": counters(5), "counters_after": counters(9)}), [1.0])
        self.assertIsNone(analyze.key_owner_shares({"counters_before": counters(5), "counters_after": counters(5)}))


class ReportTest(BundleTest):
    def test_numbers_are_not_rounded_into_better_ones(self):
        self.assertEqual(report.percent(0.99996), "99.99%")
        self.assertEqual(report.percent(1), "100%")
        self.assertEqual(report.percent(0.98999), "98.99%")
        self.assertEqual(report.duration(None), "N/A")
        self.assertEqual([report.duration(n) for n in (999, 1500, 5_000_000, 2 * SECOND)], ["999 ns", "1.5 µs", "5 ms", "2 s"])

    def test_the_program_writes_everything_and_changes_no_evidence(self):
        path = self.bundle(scenario(rates=[1000, 1250, 1560]), lambda r: self.failing(r, 0.3) if r["rate"] > 1250 else self.healthy(r),
                           warnings=["this is a test"])
        before = {p: p.read_bytes() for p in path.rglob("*") if p.is_file()}
        done = subprocess.run([sys.executable, str(LOADLAB / "analyze.py"), str(path)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("| kosh | 1,250 | 1,560 |", done.stdout)
        for p, content in before.items():
            self.assertEqual(p.read_bytes(), content, p)
        self.assertEqual(sorted(p.name for p in path.iterdir() if p not in before and p.is_file()),
                         ["analysis.json", "capacity-dark.svg", "capacity-light.svg", "report.md"])
        json.loads((path / "analysis.json").read_text())
        page = (path / "report.md").read_text(encoding="utf-8")
        self.assertIn("**Warning:** this is a test.", page)
        self.assertIn("--engines kosh --rates 1400", page)
        for run in manifest.plan(manifest.check(scenario(rates=[1000, 1250, 1560]))):
            self.assertIn(run["id"], page, "every run is listed")
        for theme in ("light", "dark"):
            xml.etree.ElementTree.fromstring((path / f"capacity-{theme}.svg").read_text(encoding="utf-8"))
        # The report's command to run it again: a bundle's manifest is a scenario
        self.assertEqual(manifest.load(path / "manifest.json"), manifest.check(scenario(rates=[1000, 1250, 1560])))

    def test_a_directory_that_is_no_bundle(self):
        done = subprocess.run([sys.executable, str(LOADLAB / "analyze.py"), str(self.dir)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 2)
        self.assertNotIn("Traceback", done.stderr)

    def test_a_sixth_engine_gets_no_second_hand_colour(self):
        engines = [{**scenario()["engines"][0], "name": f"e{i}"} for i in range(6)]
        result = self.analyze(scenario(engines=engines, repeats=1), self.healthy)
        self.assertIn("not drawn: e5", report.chart(result, "light"))
        self.assertIn("### e5", report.markdown(result))


if __name__ == "__main__":
    unittest.main(verbosity=2)
