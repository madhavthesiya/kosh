#!/usr/bin/env python3
"""Plants bugs in the LoadLab runner and checks that its tests notice.

Each bug goes into a copy of bench/, never into the working tree. The
unmodified copy must pass the same tests first.

Usage: loadlab_runner_bugs.py BUILD_DIR redis-server        (under a minute; Linux)
"""

import concurrent.futures
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[2]
EVIDENCE = "RunTest.test_both_engines_leave_the_same_evidence"
SIGNAL = "RunTest.test_a_signal_mid_run_leaves_no_process_behind"

# (name, file in bench/loadlab/, original, replacement, the test that must fail)
BUGS = [
    ("evicted keys don't matter", "run.py", '("evicted_keys", "keys were evicted"), ', "",
     "RunTest.test_keys_evicted_by_the_server_make_the_run_invalid"),
    ("missing keys don't matter", "run.py", "    if misses:\n", "    if False:\n",
     "EvidenceTest.test_what_makes_a_run_invalid"),
    ("an absent counter reads as zero", "engines.py", "int(values[name]) for name in COUNTERS",
     "int(values.get(name, 0)) for name in COUNTERS", "EvidenceTest.test_a_missing_counter_is_an_error_not_a_zero"),
    ("servers aren't stopped after a run", "run.py", "        finally:\n            engines.stop_everything()\n",
     "        finally:\n            pass\n", "RunTest.test_each_run_stops_its_servers_itself"),
    ("a signal doesn't stop the children", "run.py",
     "        raise\n    except engines.CleanupFailed", "        os._exit(130)\n    except engines.CleanupFailed", SIGNAL),
    ("SIGTERM isn't handled", "run.py", "    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):\n        signal.signal(s, on_signal)",
     "    for s in (signal.SIGINT,):\n        signal.signal(s, on_signal)", SIGNAL),
    ("a second Ctrl-C breaks off the clean-up", "run.py", "signal.signal(s, signal.SIG_IGN)", "signal.signal(s, signal.SIG_DFL)", SIGNAL),
    ("children outlive a killed runner", "engines.py", "_libc.prctl(PR_SET_PDEATHSIG, signal.SIGKILL)", "pass",
     "RunTest.test_even_a_killed_runner_leaves_no_process_behind"),
    ("each port is asked for by itself", "../benchlib.py", "    sockets = []\n    try:\n",
     "    if count > 1:\n        return [free_ports(1)[0] for _ in range(count)]\n    sockets = []\n    try:\n",
     "RunTest.test_no_two_servers_get_the_same_port"),
    ("a dead server goes unnoticed", "engines.py", "            if code is not None:\n                log",
     "            if False:\n                log", "RunTest.test_a_server_that_dies_mid_run_is_a_failed_run"),
    ("one failed run ends the sitting", "run.py", "    except Exception as error:      # one bad run mustn't cost the sitting\n",
     "    except ZeroDivisionError as error:\n", "RunTest.test_a_server_that_does_not_start_costs_only_its_own_run"),
    ("the prefill is part of the measurement", "run.py", 'argv += ["--no-prefill", "--json", str(json_path)]',
     'argv += ["--json", str(json_path)]', EVIDENCE),
    ("CPU time isn't sampled during the load", "run.py", '+ scenario["drain_s"] + 60, sample)', '+ scenario["drain_s"] + 60)', EVIDENCE),
    ("results overwrite older ones", "run.py", "if out.exists() and (not out.is_dir() or any(out.iterdir())):",
     "if False:", "RunTest.test_results_are_never_overwritten"),
    ("a dry run runs", "run.py", "        print(describe_plan(scenario, manifest.plan(scenario)))\n        return 0\n",
     "        print(describe_plan(scenario, manifest.plan(scenario)))\n", "RunTest.test_a_dry_run_starts_and_writes_nothing"),
    ("unknown fields are ignored", "manifest.py", "        if name not in table:\n", "        if False:\n",
     "ManifestTest.test_a_bad_field_is_refused_by_name"),
    ("room for the keys on average is enough", "manifest.py", 'e["maxkeys"] < keys * e["threads"]', 'e["maxkeys"] < keys',
     "ManifestTest.test_a_bad_engine_is_refused"),
    ("runs aren't shuffled", "manifest.py", "        order.shuffle(block)\n", "",
     "PlanTest.test_each_repeat_runs_everything_once_in_an_order_the_seed_decides"),
    ("the seed isn't used", "manifest.py", 'random.Random(scenario["seed"] if scenario["order_seed"] is None else scenario["order_seed"])', "random.Random()",
     "PlanTest.test_each_repeat_runs_everything_once_in_an_order_the_seed_decides"),
    ("looking for changes locks the repository", "environment.py", '"--no-optional-locks", ', "",
     "EvidenceTest.test_looking_for_changes_takes_no_lock"),
    ("commands from other threads count twice", "analyze.py",
     'done = [a["commands"] - b["commands"] for', 'done = [a["commands"] - b["commands"] + a["ran_for_others"] - a["forwarded_out"] for',
     "RunTest.test_the_thread_with_the_only_key_did_all_the_work"),
    ("a link to a program is followed", "run.py", "pathlib.Path(path).absolute()", "pathlib.Path(path).resolve()",
     "RunTest.test_a_program_keeps_the_name_it_is_called_by"),
]


def tests_pass(bench, build, redis, names):
    code = ("import sys, unittest; sys.path.insert(0, sys.argv[1]); import test_run as t; "
            "t.BUILD, t.REDIS = sys.argv[2:4]; "
            "suite = unittest.defaultTestLoader.loadTestsFromNames(sys.argv[4:], t); "
            "sys.exit(0 if unittest.TextTestRunner(verbosity=0).run(suite).wasSuccessful() else 1)")
    try:
        return subprocess.run([sys.executable, "-c", code, str(REPO / "bench/loadlab/tests"), build, redis, *names],
                              env={**os.environ, "LOADLAB": str(bench / "loadlab"), "PYTHONDONTWRITEBYTECODE": "1"},
                              capture_output=True, text=True, timeout=120).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    build, redis = (str(pathlib.Path(a).resolve()) for a in sys.argv[1:])
    with tempfile.TemporaryDirectory() as tmp:
        def copy(number, bug=None):
            bench = pathlib.Path(tmp) / str(number) / "bench"
            (bench / "loadlab").mkdir(parents=True)
            shutil.copy(REPO / "bench/benchlib.py", bench)
            for path in (REPO / "bench/loadlab").glob("*.py"):
                shutil.copy(path, bench / "loadlab")
            shutil.copytree(REPO / "bench/loadlab/scenarios", bench / "loadlab/scenarios")
            if bug:
                name, file, original, replacement, _ = bug
                path = bench / "loadlab" / file
                text = path.read_text(encoding="utf-8")
                if text.count(original) != 1:
                    sys.exit(f"'{name}' no longer fits {file}: update this script")
                path.write_text(text.replace(original, replacement), encoding="utf-8")
            return bench

        copies = [copy(i + 1, bug) for i, bug in enumerate(BUGS)]
        if not tests_pass(copy(0), build, redis, sorted({bug[4] for bug in BUGS})):
            sys.exit("The unmodified runner must pass first")
        with concurrent.futures.ThreadPoolExecutor(max(1, min(4, (os.cpu_count() or 2) // 2))) as pool:
            passed = list(pool.map(lambda pair: tests_pass(pair[0], build, redis, [pair[1][4]]), zip(copies, BUGS)))
    for bug, missed in zip(BUGS, passed):
        print(f"{'MISSED' if missed else 'caught':7} {bug[0]}")
    print(f"{passed.count(False)} of {len(BUGS)} planted bugs caught")
    sys.exit(1 if any(passed) else 0)


if __name__ == "__main__":
    main()
