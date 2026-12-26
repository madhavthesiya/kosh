#!/usr/bin/env python3
"""The LoadLab runner: bad scenarios are refused, every run is recorded, and
nothing it starts outlives it.

Usage: test_run.py BUILD_DIR [path/to/redis-server]
"""

import copy
import json
import os
import pathlib
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

LOADLAB = pathlib.Path(os.environ.get("LOADLAB", pathlib.Path(__file__).resolve().parents[1]))
sys.path[:0] = [str(LOADLAB), str(LOADLAB.parent)]

import analyze
import engines
import environment
import manifest
import run as runner

BUILD = REDIS = None    # set from the command line in __main__
CPUS = sorted(os.sched_getaffinity(0))
SERVER_CPU, GENERATOR_CPU = str(CPUS[0]), str(CPUS[-1])


def scenario(**changes):
    result = {
        "schema_version": 1, "name": "test", "question": "Does it work?", "seed": 7, "deadline_us": 5000,
        "warmup_s": 0, "duration_s": 1, "drain_s": 2, "repeats": 1, "rates": [500],
        "classes": [{"name": "main", "share": 1, "connections": 2, "threads": 1, "keys": 100, "value_size": 10,
                     "set_ratio": 0.5}],
        "engines": [{"name": "kosh", "kind": "kosh", "server_cpus": SERVER_CPU, "generator_cpus": GENERATOR_CPU}],
    }
    result.update(changes)
    return result


def redis_engine(**changes):
    return {"name": "redis", "kind": "redis", "server_cpus": SERVER_CPU, "generator_cpus": GENERATOR_CPU, **changes}


class ManifestTest(unittest.TestCase):
    def refused(self, raw, *words):
        with self.assertRaises(manifest.ManifestError) as caught:
            manifest.check(raw)
        for word in words:
            self.assertIn(word, str(caught.exception))

    def test_the_defaults_are_filled_in(self):
        checked = manifest.check(scenario())
        self.assertEqual(checked["classes"][0]["arrivals"], "poisson")
        self.assertEqual(checked["engines"][0]["rates"], [500])
        self.assertEqual(checked["engines"][0]["maxkeys"], 2_000_000)

    def test_every_scenario_in_the_repository_is_valid(self):
        files = sorted((LOADLAB / "scenarios").glob("*.json"))
        self.assertTrue(files)
        for path in files:
            manifest.load(path)

    def test_a_bad_field_is_refused_by_name(self):
        for change, *words in (
                ({"schema_version": 2}, "schema_version"),
                ({"repeat": 3}, "no field 'repeat'"),
                ({"name": "../escape"}, "name"),
                ({"name": "a/b"}, "name"),
                ({"duration_s": 0}, "duration_s"),
                ({"duration_s": "10"}, "duration_s"),
                ({"repeats": True}, "repeats"),
                ({"rates": []}, "rates"),
                ({"rates": [100, -1]}, "rates"),
                ({"rates": [100, 100]}, "same rate twice"),
                ({"classes": []}, "classes"),
                ({"engines": [5]}, "engine 1", "object")):
            self.refused(scenario(**change), *words)
        missing = scenario()
        del missing["seed"]
        self.refused(missing, "'seed' is missing")

    def test_a_bad_class_is_refused(self):
        def with_class(**changes):
            raw = scenario()
            raw["classes"][0].update(changes)
            return raw
        self.refused(with_class(rate=5), "either 'share' or 'rate'")
        self.refused(with_class(share=0.5), "add up to 1")
        self.refused(with_class(threads=3), "needs a connection")
        self.refused(with_class(keys=0), "keys")
        self.refused(with_class(shift_at_s=1), "go together")
        self.refused(with_class(shift_at_s=1, shift_by=5), "zipf_s")
        self.refused(with_class(colour="red"), "no field 'colour'")
        two = scenario()
        two["classes"].append({**two["classes"][0], "name": "other", "rate": 5})
        del two["classes"][1]["share"]
        self.refused(two, "share their keys")
        two["classes"][1].update(tag="other", name="main")
        self.refused(two, "two classes are named 'main'")

    def test_a_bad_engine_is_refused(self):
        def with_engine(**changes):
            raw = scenario()
            raw["engines"][0].update(changes)
            return raw
        self.refused(with_engine(kind="memcached"), "kind")
        self.refused(with_engine(name="a b"), "name")
        self.refused(with_engine(io_threads=2), "io_threads", "kosh")
        self.refused(scenario(engines=[redis_engine(maxkeys=5)]), "maxkeys", "redis")
        self.refused(with_engine(generator_cpus=SERVER_CPU), "share CPUs")
        self.refused(with_engine(server_cpus="0;reboot"), "server_cpus")
        self.refused(with_engine(flags=["--port", "6379"]), "the runner sets --port")
        self.refused(with_engine(flags=["--appendonly=yes"]), "the runner sets --appendonly=yes")
        self.refused(with_engine(routing_seed="12"), "routing_seed")
        self.refused(with_engine(routing_seed="0" * 32), "more than one thread")
        self.refused(with_engine(instances=2), "2 instances")
        # One thread may own every key, so each needs room for all of them
        self.refused(with_engine(threads=4, maxkeys=399), "at least 400")
        manifest.check(with_engine(threads=4, maxkeys=400))
        twice = scenario()
        twice["engines"].append(copy.deepcopy(twice["engines"][0]))
        self.refused(twice, "two engines are named 'kosh'")

    def test_a_file_that_is_not_a_scenario(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "s.json"
            for text, word in (("{", "isn't JSON"), ("[]", "object"), ('{"seed": 1, "seed": 2}', "given twice")):
                path.write_text(text)
                with self.assertRaises(manifest.ManifestError) as caught:
                    manifest.load(path)
                self.assertIn(word, str(caught.exception))
            with self.assertRaises(manifest.ManifestError):
                manifest.load(pathlib.Path(tmp) / "missing.json")


class PlanTest(unittest.TestCase):
    def test_each_repeat_runs_everything_once_in_an_order_the_seed_decides(self):
        raw = scenario(repeats=3, rates=[100, 200, 300, 400])
        raw["engines"].append(redis_engine(rates=[50, 60]))
        plan = manifest.plan(manifest.check(raw))
        self.assertEqual(len(plan), 18)
        self.assertEqual(len({r["id"] for r in plan}), 18)
        blocks = [[(r["engine"], r["rate"]) for r in plan[i:i + 6]] for i in (0, 6, 12)]
        everything = sorted([("kosh", r) for r in (100, 200, 300, 400)] + [("redis", 50), ("redis", 60)])
        for i, block in enumerate(blocks):
            self.assertEqual(sorted(block), everything)
            self.assertEqual({r["repeat"] for r in plan[6 * i:6 * i + 6]}, {i + 1})
        self.assertGreater(len(set(map(tuple, blocks))), 1, "each repeat has its own order")
        self.assertEqual(plan, manifest.plan(manifest.check(raw)))
        self.assertNotEqual(plan, manifest.plan(manifest.check({**raw, "seed": 8})))

    def test_a_class_with_its_own_rate_keeps_it(self):
        self.assertEqual(manifest.class_rate({"rate": 70, "share": None}, 5000), 70)
        self.assertEqual(manifest.class_rate({"rate": None, "share": 0.25}, 5000), 1250)

    def test_a_part_of_a_scenario(self):
        raw = scenario()
        raw["engines"] += [redis_engine(), redis_engine(name="other")]
        part = runner.narrowed(manifest.check(raw), "redis,kosh", "700,800")
        self.assertEqual({(r["engine"], r["rate"]) for r in manifest.plan(part)},
                         {(e, r) for e in ("kosh", "redis") for r in (700, 800)})
        for only, rates in (("nobody", None), (None, "fast"), (None, "0")):
            with self.assertRaises(manifest.ManifestError):
                runner.narrowed(manifest.check(raw), only, rates)


class EvidenceTest(unittest.TestCase):
    def problems(self, **after):
        before = {"keys": 100, "evicted_keys": 0, "expired_keys": 0, "keyspace_misses": 3}
        return runner.broken_setup(manifest.check(scenario()), [before], [{**before, **after}])

    def test_what_makes_a_run_invalid(self):
        self.assertEqual(self.problems(), [])
        self.assertIn("5 keys were evicted", self.problems(evicted_keys=5)[0])
        self.assertIn("2 keys expired", self.problems(expired_keys=2)[0])
        self.assertIn("1 reads found no key", self.problems(keyspace_misses=4)[0])
        short = {"keys": 99, "evicted_keys": 0, "expired_keys": 0, "keyspace_misses": 0}
        self.assertIn("99 keys after the prefill, not 100",
                      runner.broken_setup(manifest.check(scenario()), [short], [short])[0])

    def test_a_missing_counter_is_an_error_not_a_zero(self):
        text = "".join(f"{name}:0\r\n" for name in engines.COUNTERS)
        self.assertEqual(engines.counters(text)["keys"], 0)
        with self.assertRaises(engines.RunFailed):
            engines.counters(text.replace("evicted_keys:0\r\n", ""))

    def test_a_virtual_machine_is_called_one(self):
        about = {"virtual_machine": "WSL2", "smt": None, "on_mains_power": ["0"], "power_profile": "balanced",
                 "uncommitted_changes": True, "build_type": "Debug", "sanitizers": "address"}
        said = " ".join(environment.warnings(manifest.check(scenario()), about))
        for word in ("virtual machine", "plugged in", "balanced", "uncommitted", "address"):
            self.assertIn(word, said)

    def test_looking_for_changes_takes_no_lock(self):
        """A plain "git status" rewrites the index under .git/index.lock, and killed
        in that moment it leaves the lock behind"""
        with tempfile.TemporaryDirectory() as repo:
            def git(*argv):
                subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.com", *argv], check=True, capture_output=True)
            file, index = pathlib.Path(repo) / "file", pathlib.Path(repo) / ".git" / "index"
            file.write_text("a")
            git("init")
            git("add", "file")
            git("commit", "-m", "x")
            os.utime(file, (1, 1))      # the same content with another time: the index wants a refresh
            before = index.read_bytes()
            self.assertFalse(environment.uncommitted_changes(repo))
            self.assertEqual(index.read_bytes(), before)
            file.write_text("b")
            self.assertTrue(environment.uncommitted_changes(repo))


class RunTest(unittest.TestCase):
    """The real programs, copied to a directory of this test's own, so that any
    process still running from there afterwards is one the runner left behind."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="loadlab test ")      # with a space, on purpose
        self.addCleanup(self.tmp.cleanup)
        self.dir = pathlib.Path(self.tmp.name)
        self.addCleanup(lambda: [os.kill(pid, signal.SIGKILL) for pid in self.ours()])  # if a test failed
        # The servers' data goes here too, so a killed runner leaves nothing in /tmp
        self.environment = {**os.environ, "TMPDIR": str(self.dir)}
        self.build = self.dir / "a build"
        self.build.mkdir()
        for name in ("kosh-server", "kosh-loadgen", "CMakeCache.txt"):
            shutil.copy(pathlib.Path(BUILD) / name, self.build)
        self.redis = self.dir / "redis-server"
        if REDIS:
            shutil.copy(REDIS, self.redis)
        self.out = self.dir / "the results"

    def command(self, raw, *options):
        path = self.dir / "scenario.json"
        path.write_text(json.dumps(raw))
        return [sys.executable, str(LOADLAB / "run.py"), str(path), "--out", str(self.out), "--build", str(self.build),
                "--redis", str(self.redis), *options]

    def run_it(self, raw, *options):
        return subprocess.run(self.command(raw, *options), capture_output=True, text=True, timeout=120,
                              env=self.environment)

    def ours(self, name=""):
        """Processes running a program from this test's directory"""
        found = []
        for path in pathlib.Path("/proc").glob("[0-9]*/exe"):
            try:
                target = os.readlink(path)
            except OSError:
                continue
            if target.startswith(str(self.dir)) and name in target:
                found.append(int(path.parent.name))
        return found

    def wait_until(self, condition, what):
        deadline = time.time() + 60       # far more than it takes, for a busy machine
        while not condition():
            self.assertLess(time.time(), deadline, what)
            time.sleep(0.02)

    def statuses(self):
        return {p.parent.name: json.loads(p.read_text()) for p in sorted(self.out.glob("runs/*/status.json"))}

    def test_a_dry_run_starts_and_writes_nothing(self):
        done = self.run_it(scenario(repeats=2), "--dry-run")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("001-kosh-500-r1", done.stdout)
        self.assertIn("002-kosh-500-r2", done.stdout)
        self.assertFalse(self.out.exists())

    def test_a_bad_scenario_starts_nothing(self):
        for raw, word in ((scenario(rates=[0]), "rates"),
                          (scenario(engines=[{**scenario()["engines"][0], "server_cpus": "4000"}]), "no CPU 4000")):
            done = self.run_it(raw)
            self.assertEqual(done.returncode, 2, done.stdout)
            self.assertIn(word, done.stderr)
            self.assertNotIn("Traceback", done.stderr)
            self.assertFalse(self.out.exists())

    def test_results_are_never_overwritten(self):
        self.out.mkdir()
        (self.out / "precious").write_text("x")
        done = self.run_it(scenario())
        self.assertEqual(done.returncode, 2)
        self.assertIn("never overwritten", done.stderr)
        self.assertEqual([p.name for p in self.out.iterdir()], ["precious"])

    def test_the_thread_with_the_only_key_did_all_the_work(self):
        """What the real server counts, not what its documentation says it does"""
        raw = scenario()
        raw["classes"][0].update(keys=1, connections=8)     # dealt to both threads
        raw["engines"][0].update(threads=2, routing_seed="0123456789abcdef" * 2)
        done = self.run_it(raw)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        result = json.loads(next(self.out.glob("runs/*/result.json")).read_text())
        self.assertGreater(sum(t["forwarded_out"] for t in result["counters_after"][0]["threads"]), 50)
        shares = analyze.key_owner_shares(result)
        self.assertGreater(max(shares), 0.99)       # the INFO before it may be the other thread's
        self.assertLessEqual(max(shares), 1)

    def test_no_two_servers_get_the_same_port(self):
        """The second server of a run couldn't start. Of 400 ports asked for one by one, some are nearly always equal"""
        self.assertEqual(len(set(engines.free_ports(400))), 400)

    def test_a_program_keeps_the_name_it_is_called_by(self):
        """Ubuntu's redis-server is a link to redis-check-rdb, which decides by its name what it is"""
        link = self.dir / "link" / "redis-server"
        link.parent.mkdir()
        link.symlink_to(sys.executable)
        wanted = {"engines": [{"kind": "redis"}]}
        self.assertEqual(runner.find_binaries(wanted, BUILD, str(link))["redis"], link)

    def test_both_engines_leave_the_same_evidence(self):
        raw = scenario(warmup_s=1, duration_s=2)
        raw["classes"][0]["arrivals"] = "constant"      # exactly 500 a second
        raw["engines"][0].update(threads=2, routing_seed="0123456789abcdef" * 2)
        if REDIS:
            raw["engines"].append(redis_engine())
        done = self.run_it(raw)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.ours(), [])
        self.assertEqual({s["status"] for s in self.statuses().values()}, {"ok"})

        saved = json.loads((self.out / "manifest.json").read_text())
        self.assertEqual([r["id"] for r in saved["runs"]], list(self.statuses()))
        about = json.loads((self.out / "environment.json").read_text())
        self.assertRegex(about["binaries"]["kosh"]["sha256"], "^[0-9a-f]{64}$")
        self.assertIn("kosh", about["binaries"]["kosh"]["version"].lower())

        results = [json.loads(p.read_text()) for p in sorted(self.out.glob("runs/*/result.json"))]
        self.assertEqual(len(results), 2 if REDIS else 1)
        for r in results:
            self.assertEqual(set(r), set(results[0]), "one schema for every engine")
            self.assertEqual(set(r["counters_after"][0]), set(results[0]["counters_after"][0]))
            self.assertEqual(r["loadgen"]["deadline_us"], 5000)
            self.assertEqual(r["loadgen"]["outcomes"]["wrong"], 0)
            # The prefill is in neither the counters nor the CPU time: the
            # server ran 3 seconds of load, and an INFO counts once it is answered
            ran = r["counters_after"][0]["total_commands_processed"] - r["counters_before"][0]["total_commands_processed"]
            self.assertEqual(ran, 1500 + 1)
            self.assertEqual(r["counters_before"][0]["keys"], 100)
            # Samples on the generator's clock, one a second, from before its
            # first measured second to its last reply, due 2 ms before the end
            times = [s["t_ns"] for s in r["cpu_samples"]]
            self.assertLess(times[0], r["loadgen"]["measured_from_ns"])
            self.assertGreater(times[-1], r["loadgen"]["measured_from_ns"] + 19 * 10**8)
            self.assertGreaterEqual(len(times), 4)
            for earlier, later in zip(r["cpu_samples"], r["cpu_samples"][1:]):
                for tid, ticks in earlier["ticks"].items():
                    self.assertGreaterEqual(later["ticks"].get(tid, ticks), ticks, "CPU time only grows")
            known = {str(t["tid"]) for t in r["server_threads"]}
            self.assertTrue(set(r["cpu_samples"][0]["ticks"]) & known)
        kosh = next(r for r in results if r["engine_kind"] == "kosh")
        self.assertIn("kosh-loop-1", [t["name"] for t in kosh["server_threads"]])
        self.assertEqual(len(kosh["counters_after"][0]["threads"]), 2)
        self.assertIn("--routing-seed", kosh["server_commands"][0])

    def test_the_commands_in_the_readme(self):
        """smoke.json as it is, then the report. Nothing here depends on how fast the machine is"""
        raw = json.loads((LOADLAB / "scenarios" / "smoke.json").read_text())
        if len(os.sched_getaffinity(0)) < 4:
            self.skipTest("smoke.json names CPUs 0 to 3")
        if not REDIS:
            raw["engines"] = [e for e in raw["engines"] if e["kind"] == "kosh"]
        done = self.run_it(raw)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual({s["status"] for s in self.statuses().values()}, {"ok"})
        self.assertEqual(len(self.statuses()), 2 * len(raw["engines"]))
        for path in self.out.glob("runs/*/result.json"):
            load = json.loads(path.read_text())["loadgen"]
            self.assertEqual(sum(load["outcomes"].values()), load["scheduled"], "every request has one outcome")
            self.assertEqual(load["outcomes"]["wrong"] + load["outcomes"]["server_error"], 0)
        done = subprocess.run([sys.executable, str(LOADLAB / "analyze.py"), str(self.out)], capture_output=True, text=True,
                              timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        written = (self.out / "report.md").read_text(encoding="utf-8")
        for engine in raw["engines"]:
            self.assertIn(engine["name"], written)

    def test_a_search_goes_on_from_what_it_has_seen(self):
        raw = scenario(rates=[300], repeats=2, deadline_us=60_000_000)      # nothing can be too late
        command = self.command(raw, "--max-rounds", "2")
        command[1] = str(LOADLAB / "search.py")
        done = subprocess.run(command, capture_output=True, text=True, timeout=120, env=self.environment)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("not settled after 2 rounds", done.stderr)
        self.assertIn("round 2: kosh at 450", done.stdout, "300 passed, so it goes higher")
        self.assertIn("round-2/001-kosh-450-r1", (self.out / "report.md").read_text(encoding="utf-8"))
        self.assertEqual(self.ours(), [])

    def test_a_signal_stops_a_search(self):
        command = self.command(scenario(duration_s=60))
        command[1] = str(LOADLAB / "search.py")
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=self.environment)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.kill)
        self.wait_until(lambda: self.ours("kosh-loadgen") and list(self.out.glob("*/runs/*/info-before-1.txt")), "the load began")
        process.send_signal(signal.SIGINT)
        self.assertEqual(process.wait(timeout=30), 130)
        self.assertEqual(self.ours(), [])
        self.assertFalse((self.out / "round-2").exists())

    def test_a_server_that_does_not_start_costs_only_its_own_run(self):
        raw = scenario()
        raw["engines"].append({**raw["engines"][0], "name": "broken", "flags": ["--nonsense", "1"]})
        done = self.run_it(raw)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        by_engine = {name.split("-")[1]: s for name, s in self.statuses().items()}
        self.assertEqual(by_engine["kosh"]["status"], "ok")
        self.assertEqual(by_engine["broken"]["status"], "failed")
        self.assertIn("stopped by itself", by_engine["broken"]["reasons"][0])
        self.assertEqual(self.ours(), [])

    def test_keys_evicted_by_the_server_make_the_run_invalid(self):
        if not REDIS:
            self.skipTest("needs redis-server")
        raw = scenario(engines=[redis_engine(flags=["--maxmemory", "6mb", "--maxmemory-policy", "allkeys-lru"])])
        raw["classes"][0].update(keys=2000, value_size=10000)
        done = self.run_it(raw)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        status, = self.statuses().values()
        self.assertEqual(status["status"], "invalid")
        self.assertIn("evicted", " ".join(status["reasons"]))
        self.assertTrue(list(self.out.glob("runs/*/result.json")), "it stays in the bundle")

    def start_long_run(self):
        process = subprocess.Popen(self.command(scenario(duration_s=60, repeats=2)), stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, text=True, env=self.environment)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        self.wait_until(lambda: list(self.out.glob("runs/*/info-before-1.txt")) and self.ours("kosh-loadgen"),
                        "the load began")
        self.assertEqual(len(self.ours()), 2)
        return process

    def test_each_run_stops_its_servers_itself(self):
        """Called directly, so that the runner's own exit, which takes the
        children with it, can't hide that a run left one behind"""
        checked = manifest.check(scenario())
        binaries = {"kosh": self.build / "kosh-server", "kosh-loadgen": self.build / "kosh-loadgen"}
        status = runner.supervised_run(checked, checked["engines"][0], manifest.plan(checked)[0], binaries, self.dir / "one")
        self.assertEqual(status["status"], "ok", status)
        self.assertEqual(self.ours(), [])

    def test_a_signal_mid_run_leaves_no_process_behind(self):
        for number in (signal.SIGINT, signal.SIGTERM):
            with self.subTest(number.name):
                process = self.start_long_run()
                # A frozen server can't stop yet, so the second, impatient Ctrl-C
                # surely arrives during the clean-up
                server, = self.ours("kosh-server")
                os.kill(server, signal.SIGSTOP)
                process.send_signal(number)
                self.wait_until(lambda: not self.ours("kosh-loadgen") or process.poll() is not None, "the clean-up began")
                process.send_signal(signal.SIGINT)
                time.sleep(0.2)
                self.assertIsNone(process.poll(), "it still waits for the server")
                os.kill(server, signal.SIGCONT)
                self.assertEqual(process.wait(timeout=30), 130)
                self.assertEqual(self.ours(), [])
                status, = self.statuses().values()          # and the second run never began
                self.assertEqual(status["status"], "interrupted")
                shutil.rmtree(self.out)

    def test_even_a_killed_runner_leaves_no_process_behind(self):
        process = self.start_long_run()
        process.kill()
        process.wait()
        self.wait_until(lambda: not self.ours(), "the children went with it")
        status, = self.statuses().values()
        self.assertEqual(status["status"], "running", "so the analysis can tell that it never finished")

    def test_a_server_that_dies_mid_run_is_a_failed_run(self):
        raw = scenario(duration_s=2)
        process = subprocess.Popen(self.command(raw), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                   env=self.environment)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.kill)
        self.wait_until(lambda: self.ours("kosh-loadgen") and list(self.out.glob("runs/*/info-before-1.txt")),
                        "the load began")
        time.sleep(0.3)
        for pid in self.ours("kosh-server"):
            os.kill(pid, signal.SIGKILL)
        self.assertEqual(process.wait(timeout=60), 1)
        status, = self.statuses().values()
        self.assertEqual(status["status"], "failed")
        self.assertIn("SIGKILL", status["reasons"][0])
        self.assertEqual(self.ours(), [])


if __name__ == "__main__":
    BUILD = sys.argv[1]
    REDIS = sys.argv[2] if len(sys.argv) > 2 else None
    if len(CPUS) < 2:
        sys.exit("these tests need 2 CPUs")
    unittest.main(argv=[sys.argv[0]], verbosity=2)
