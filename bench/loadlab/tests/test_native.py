#!/usr/bin/env python3
"""The rerun of the published benchmarks, against made-up results of the scripts it starts.

Usage: test_native.py
"""

import argparse
import contextlib
import csv
import io
import json
import os
import pathlib
import resource
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

LOADLAB = pathlib.Path(os.environ.get("LOADLAB", pathlib.Path(__file__).resolve().parents[1]))
sys.path[:0] = [str(LOADLAB), str(LOADLAB.parent)]

import native
import shard_bench


def row(run, server, rps, cpu=100, seconds=10, client=120, aof="off", test="GET"):
    return {"run": str(run), "server": server, "aof": aof, "test": test, "rps": str(rps), "server_cpu_pct": str(cpu),
            "seconds": str(seconds), "client_cpu_pct": str(client), "started_s": str(100 * run)}


def cell(server, ops, cores=1, io=0, limited=False, workload=("GET", 16, 1600), aof=False):
    return {"round": 0, "config": [server, cores, io], "workload": list(workload), "aof": aof, "ops": ops, "cpu_us_per_op": 1.0, "client_limited": limited,
            "started_ns": 100 * 10**9, "seconds": 10}


class ReadingTest(unittest.TestCase):
    def test_runs_are_compared_within_their_round(self):
        rows = [row(1, "kosh", 120), row(1, "redis", 100), row(2, "redis", 130), row(2, "kosh", 125), row(3, "kosh", 140, client=195), row(3, "redis", 90),
                row(4, "kosh", 999)]        # broken off
        found = native.pairs(rows)["off", "GET"]
        self.assertEqual((found["rounds"], found["kosh_ahead_in"], found["kosh"], found["redis"]), (3, 2, 125, 100))
        self.assertAlmostEqual(found["ratio"], 1.25)
        self.assertAlmostEqual(found["client_cpus"], 1.95)

    def test_cpu_per_request_doesnt_depend_on_how_long_a_run_took(self):
        rows = [r for n in (1, 2, 3) for r in (row(n, "kosh", 200, cpu=60, seconds=10), row(n, "redis", 100, cpu=40, seconds=20))]
        self.assertAlmostEqual(native.pairs(rows)["off", "GET"]["cpu_ratio"], 6 / 8)

    def test_tests_and_aof_stay_apart(self):
        rows = [r for aof in ("on", "off") for test in ("SET", "GET") for r in (row(1, "kosh", 2, aof=aof, test=test), row(1, "redis", 1, aof=aof, test=test))]
        self.assertEqual(len(native.pairs(rows)), 4)

    def test_the_better_number_of_io_threads_is_shown(self):
        lines = [cell("redis8", ops, 4, io) for io, all_ops in ((4, (100, 900, 110)), (3, (200, 210, 190))) for ops in all_ops]
        found = native.cells(lines)["GET, pipeline 16", "redis8", 4]
        self.assertEqual((found["ops"], found["low"], found["high"], found["io_threads"]), (200, 190, 210, 3), "by their medians, not by one lucky run")

    def test_failures_and_a_full_client_are_kept(self):
        failed = {k: v for k, v in cell("kosh", 0).items() if k not in ("ops", "cpu_us_per_op", "client_limited")}
        lines = [cell("kosh", 100), cell("kosh", 100, limited=True), {**failed, "error": "x"}, {**failed, "config": ["valkey", 1, 1], "error": "x"},
                 cell("kosh", 50, aof=True)]
        found = native.cells(lines)
        one = found["GET, pipeline 16", "kosh", 1]
        self.assertEqual((one["rounds"], one["failed"], one["client_limited"]), (2, 1, True))
        self.assertIsNone(found["GET, pipeline 16", "valkey", 1])
        self.assertEqual(found["GET, pipeline 16, AOF in RAM", "kosh", 1]["ops"], 50)

    def test_the_clock_is_the_fastest_cpus(self):
        samples = [(t, dict(zip("ab", mhz))) for t, mhz in enumerate([(2000, 400), (1990, 2000), (1500, 1500), (2000, 2000)])]
        self.assertEqual(native.fallen(samples, 2000), 0.25)
        self.assertIsNone(native.fallen([(0, {}), (1, {})], 2000))

    def test_a_run_has_the_clock_of_its_own_seconds(self):
        # Kosh's runs start at 100, 200 and 300 s and Redis's halfway between; each takes 10 s
        samples = [(t, {"3": 400, "6": 1800 if t % 100 < 50 else 2000}) for t in range(100, 400)]
        rows = [r for n in (1, 2, 3) for r in (row(n, "kosh", 2), {**row(n, "redis", 1), "started_s": str(100 * n + 50)})]
        self.assertEqual(native.pairs(rows, samples)["off", "GET"]["mhz"], [1800, 2000])
        self.assertEqual(native.cells([cell("kosh", 1)], samples)["GET, pipeline 16", "kosh", 1]["mhz"], 1800)
        self.assertEqual(native.pairs(rows)["off", "GET"]["mhz"], [None, None], "a VM doesn't say")

    def test_a_server_with_another_clock_is_named(self):
        found = native.cells([cell("kosh", 1), cell("redis8", 1), {**cell("valkey", 1), "started_ns": 200 * 10**9}],
                             [(t, {"6": 2000 if t < 150 else 1800}) for t in range(100, 300)])
        rows = [{"workload": w, "server": s, "cores": c, **r} for (w, s, c), r in found.items()]
        text = "\n".join(native.sections({"scaling": {"rows": rows}}))
        self.assertIn("usually ran at 2,000 MHz, but not in these", text)
        self.assertIn("- GET, pipeline 16, valkey, 1: 1,800 MHz", text)
        self.assertNotIn("kosh, 1: ", text)


class PinningTest(unittest.TestCase):
    """shard_bench.py's part: which CPUs the servers get"""
    def setUp(self):
        saved = shard_bench.SERVER_CPUS
        self.addCleanup(lambda: setattr(shard_bench, "SERVER_CPUS", saved))
        shard_bench.SERVER_CPUS = [0, 1, 3, 6]

    def test_the_servers_get_the_last_cpus(self):
        paths = shard_bench.Paths(pathlib.Path("b"), pathlib.Path("t"))
        for cores, cpus in ((1, "6"), (2, "3,6"), (4, "0,1,3,6")):
            (argv, on, _, _), = shard_bench.server_commands(paths, ("kosh", cores, 0), False, pathlib.Path("w"))
            self.assertEqual(on, cpus)
            self.assertEqual(argv[argv.index("--threads") + 1], str(cores))
        with tempfile.TemporaryDirectory() as work:
            several = shard_bench.server_commands(paths, ("nredis", 2, 0), False, pathlib.Path(work))
        self.assertEqual([on for _, on, _, _ in several], ["3", "6"])

    def test_no_more_cores_than_there_are(self):
        self.assertEqual({c for _, c, _ in shard_bench.configs()}, {1, 2, 4})


class ClientTest(unittest.TestCase):
    """shard_bench.py's part: a client that can open its connections, or says why not"""
    def limited(self, soft, hard):
        """allow_open_files() with these limits. Returns the soft one afterwards."""
        now = [soft, hard]
        with unittest.mock.patch.object(shard_bench.resource, "getrlimit", lambda _: tuple(now)), \
             unittest.mock.patch.object(shard_bench.resource, "setrlimit", lambda _, both: now.__setitem__(slice(None), both)):
            shard_bench.allow_open_files(4096)
        self.assertEqual(now[1], hard)
        return now[0]

    def test_the_limit_of_open_files_is_raised(self):
        self.assertGreater(shard_bench.OPEN_FILES, max(w[2] for w in shard_bench.WORKLOADS) * 2)
        self.assertEqual(self.limited(1024, 1048576), 4096)
        self.assertEqual(self.limited(1024, resource.RLIM_INFINITY), 4096)
        self.assertEqual(self.limited(10240, 1048576), 10240, "never lowered")
        with self.assertRaisesRegex(RuntimeError, "no more than 2048"):
            self.limited(1024, 2048)

    def answer(self, script):
        return shard_bench.requests_per_second(subprocess.Popen(["sh", "-c", script], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))

    def test_a_failed_client_says_why(self):
        names = 'echo \'"test","rps","avg_latency_ms"\'; '
        self.assertEqual(self.answer(names + "echo '\"GET\",\"1234.5\",\"1\"'"), 1234.5)
        with self.assertRaisesRegex(RuntimeError, "Too many open files"):
            self.answer(names + "echo \"Can't create socket: Too many open files\" >&2; exit 1")
        with self.assertRaisesRegex(RuntimeError, "no result"):
            self.answer("true")


class StudyTest(unittest.TestCase):
    def study(self, fail=None, lose=False):
        """Runs the study with stand-ins for the two scripts. Returns it, the status, their command lines and the summary."""
        argvs = {}

        def benchmark(study, stage, argv, cpus):
            argv = list(map(str, argv))
            option = "--server-cpu" if stage == "one_core" else "--server-cpus"
            self.assertEqual(argv[argv.index(option) + 1], ",".join(map(str, cpus)), "the clock of other CPUs is watched")
            argvs[stage] = argv
            study.summary["stages"].setdefault(stage, {})
            if stage == fail:
                raise RuntimeError("it ended with 1")
            out = pathlib.Path(argv[argv.index("--out") + 1])
            out.mkdir()
            if stage == "one_core":
                rows = [r for aof in ("on", "off") for n in (1, 2, 3) for r in (row(n, "kosh", 900_000, aof=aof), row(n, "redis", 800_000, aof=aof))]
                with open(out / "throughput-runs.csv", "w", newline="") as f:
                    writer = csv.DictWriter(f, rows[0])
                    writer.writeheader()
                    writer.writerows(rows)
            else:
                lines = [cell("kosh", 1e6 * c, c, limited=c == 4) for c in (1, 2, 4)] + [cell("nredis", 3e6, 2)]
                if lose:
                    lines.append({"round": 0, "config": ["valkey", 1, 1], "workload": ["GET", 16, 1600], "aof": False, "error": "x"})
                (out / "peak.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
            return True

        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            tmp = pathlib.Path(tmp)
            for path in ("redis-7.0.15/src", "redis-8.10.3/src/redis-server", "valkey-8.1.11/src/valkey-server", "builds"):
                (tmp / "engines" / path).mkdir(parents=True)
            (tmp / "out").mkdir()
            study = native.NativeStudy(argparse.Namespace(out=str(tmp / "out"), engines=str(tmp / "engines"), quick=False, threads=None, clock=None, build="b",
                                                          redis=""), [0, 1, 3, 6], list(range(9, 16)))
            study.benchmark = lambda stage, argv, cpus: benchmark(study, stage, argv, cpus)
            code = study.run(("one_core", "scaling"))
            return study, code, argvs, (tmp / "out/summary.md").read_text(encoding="utf-8")

    def test_server_and_client_never_share_a_cpu(self):
        _, code, argvs, text = self.study()
        self.assertEqual(code, 0, text)

        def option(stage, name):
            return argvs[stage][argvs[stage].index(name) + 1]
        self.assertEqual((option("one_core", "--server-cpu"), option("one_core", "--client-cpus")), ("6", "1,3"))
        self.assertEqual((option("scaling", "--server-cpus"), option("scaling", "--client-cpus")), ("0,1,3,6", "9,10,11,12,13,14,15"))
        self.assertEqual((option("one_core", "--runs"), option("scaling", "--rounds")), ("3", "3"))

    def test_the_summary_says_what_it_isnt_sure_of(self):
        _, _, _, text = self.study()
        self.assertIn("| kosh | 1,000 | 2,000 | 4,000\\* |", text)
        self.assertIn("| nredis | – | 3,000 | – |", text)
        self.assertIn("| 1.12× | 3 of 3 | 1.00× |", text)

    def test_a_lost_run_is_a_failure_and_one_benchmark_doesnt_cost_the_other(self):
        _, code, _, text = self.study(lose=True)
        self.assertEqual(code, 1)
        self.assertIn("| valkey | failed | – | – |", text)
        _, code, argvs, text = self.study(fail="one_core")
        self.assertEqual((code, set(argvs)), (1, {"one_core", "scaling"}))
        self.assertIn("one_core: RuntimeError", text)
        self.assertIn("## Cores", text)


if __name__ == "__main__":
    unittest.main()
