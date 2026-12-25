#!/usr/bin/env python3
"""Plants bugs in the LoadLab analysis, search, calibration and studies,
and checks that their tests notice.

Each bug goes into a copy of bench/, never into the working tree. The
unmodified copy must pass first.

Usage: loadlab_analyzer_bugs.py        (a few seconds)
"""

import concurrent.futures
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[2]

# (name, file in bench/loadlab/ or bench/, original, replacement)
BUGS = [
    ("unsent requests aren't in the denominator", "analyze.py", '"good_fraction": outcomes["good"] / scheduled if scheduled else 0.0',
     '"good_fraction": outcomes["good"] / (scheduled - outcomes["never_sent"]) if scheduled else 0.0'),
    ("unanswered requests aren't in the denominator", "analyze.py", '"good_fraction": outcomes["good"] / scheduled if scheduled else 0.0',
     '"good_fraction": outcomes["good"] / (scheduled - outcomes["no_reply"]) if scheduled else 0.0'),
    ("wrong replies are no errors", "analyze.py", 'errors = outcomes["wrong"] + ', "errors = "),
    ("the target itself isn't enough", "analyze.py", 'result["good_fraction"] >= TARGET_GOOD and', 'result["good_fraction"] > TARGET_GOOD and'),
    ("errors don't matter", "analyze.py", ' and result["error_fraction"] <= MAX_ERRORS\n', "\n"),
    ("a late generator's failure counts", "analyze.py", "    elif on_time:\n", "    elif True:\n"),
    ("the generator's lateness is taken as zero", "analyze.py", 'measured["histograms"]["sub_bits"], 990)', 'measured["histograms"]["sub_bits"], 990) and 0'),
    ("the rate sent isn't checked", "analyze.py", "if off <= max(SENT_WITHIN, by_chance) else", "if True else"),
    ("chance excuses any missing requests", "analyze.py", "** 0.5 if poisson else 0", "** 0.1 if poisson else 0"),
    ("evenly spaced requests get the allowance too", "analyze.py", "** 0.5 if poisson else 0", "** 0.5"),
    ("one passing class is enough", "analyze.py", "FAIL if FAIL in verdicts else", "PASS if PASS in verdicts else FAIL if FAIL in verdicts else"),
    ("a class that isn't judged decides", "analyze.py", 'for c in scenario["classes"] if c["judged"]]', 'for c in scenario["classes"]]'),
    ("most repeats passing is enough", "analyze.py", "if verdicts[PASS] == len(runs):", "if 2 * verdicts[PASS] > len(runs):"),
    ("one failed repeat is an upper bound", "analyze.py", "elif 3 * verdicts[FAIL] >= 2 * len(runs):", "elif verdicts[FAIL]:"),
    ("inconclusive runs are an upper bound", "analyze.py", "elif 3 * verdicts[FAIL] >= 2 * len(runs):",
     "elif 3 * (verdicts[FAIL] + verdicts[INCONCLUSIVE]) >= 2 * len(runs):"),
    ("missing runs are left out", "analyze.py", '        for planned in bundle["runs"]:\n            directory = bundle["path"] / "runs" / planned["id"]\n',
     '        for planned in bundle["runs"]:\n            directory = bundle["path"] / "runs" / planned["id"]\n            if not directory.exists():\n                continue\n'),
    ("invalid runs are analysed", "analyze.py", '    if status["status"] != "ok":', '    if status["status"] not in ("ok", "invalid"):'),
    ("a failure below a pass isn't mentioned", "analyze.py", "        if doubts:\n", "        if False:\n"),
    ("contradicting bounds are reported", "analyze.py", "and upper < lower:", "and False:"),
    ("p99s are averaged", "analyze.py", '{"value_ns": value, "low_ns"', '{"value_ns": sum(stated) // len(stated), "low_ns"'),
    ("a refused percentile counts as zero", "analyze.py", 'if q["status"] == "ok" else None for q', 'if q["status"] == "ok" else 0 for q'),
    ("unanswered requests aren't in the percentile", "analyze.py", "total = recorded if total is None else total", "total = recorded"),
    ("N/A is printed as zero", "report.py", '    if ns is None:\n        return "N/A"\n', "    if ns is None:\n        ns = 0\n"),
    ("99.996% is printed as 100%", "report.py", "math.floor(fraction * 10000) / 100", "fraction * 100"),
    ("CPU time is divided by the whole run", "analyze.py", 'seconds = (last["t_ns"] - first["t_ns"]) / 1e9',
     'seconds = (result["cpu_samples"][-1]["t_ns"] - result["cpu_samples"][0]["t_ns"]) / 1e9'),
    ("commands from other threads count twice", "analyze.py", 'done = [a["commands"] - b["commands"] for', 'done = [a["commands"] - b["commands"] + a["ran_for_others"] - a["forwarded_out"] for'),
    ("bundles from different programs are mixed", "analyze.py", "if seen[part].setdefault(name, value) != value:", "if False:"),
    ("bundles with different seeds are mixed", "analyze.py", 'if k not in ("rates", "repeats", "engines", "question", "order_seed")}',
     'if k not in ("rates", "repeats", "engines", "question", "order_seed", "seed")}'),
    ("the warnings aren't shown", "report.py", '    if a["warnings"]:\n', "    if False:\n"),
    # The search and the calibration
    ("the search stops at bounds 25% apart", "search.py", "BOUNDS_WITHIN = 1.1 ", "BOUNDS_WITHIN = 1.25 "),
    ("the bounds aren't repeated", "search.py", "if done[rate] < repeats]", "if False]"),
    ("only the lower bound is repeated", "search.py", "for rate in (lower, wall) if", "for rate in (lower,) if"),
    ("a pass above a failure counts", "search.py", ' and step["rate"] < min(fails, default=float("inf"))]', "]"),
    ("the search climbs past the generator's limit", "search.py", 'and step["state"] != "passes"), default=None)', 'and step["state"] == "fails"), default=None)'),
    ("a broken engine is tried forever", "search.py", 'if not any(step["good_fraction"] for step in ladder):', "if False:"),
    ("every round has the same order", "search.py", 'order_seed=scenario["seed"] + number', 'order_seed=scenario["seed"]'),
    ("every round has other traffic", "search.py", 'order_seed=scenario["seed"] + number', 'seed=scenario["seed"] + number'),
    ("a capacity without a limit agrees with any", "calibrate.py", "    if None in (full[\"lower\"], full[\"upper\"], half[\"lower\"], half[\"upper\"]):\n        return False\n", '    if None in (full["upper"], half["upper"]):\n        return True\n'),
    ("the fewest threads are chosen", "calibrate.py", "    for n in sorted(tried, reverse=True):\n        full, half", "    for n in sorted(tried):\n        full, half"),
    ("a p99 that couldn't be stated is ignored", "calibrate.py", '        return False, f"stated in', '        return True, f"stated in'),
    ("repeats may be 20% apart", "calibrate.py", "REPEAT_SPREAD = 0.10", "REPEAT_SPREAD = 0.20"),
    ("a fallen clock isn't seen", "calibrate.py", 'return min(seconds) if part == "server"', 'return max(seconds) if part == "server"'),
    ("one slow second of the server is averaged away", "calibrate.py", 'return min(seconds) if part == "server" else mean(seconds)', "return mean(seconds)"),
    ("one slow second of the generator spoils a run", "calibrate.py", 'return min(seconds) if part == "server" else mean(seconds)', "return min(seconds)"),
    ("a clock faster than the others is fine", "calibrate.py", " if mean(seconds) > reference * (1 + CLOCK_WITHIN) else None", " if False else None"),
    ("the generator's clock isn't checked", "calibrate.py", '"generator": clocks(result, self.generator_cpus, spinning)}', '"generator": clocks(result, self.generator_cpus, 1)}'),
    ("a CPU at rest counts as a fallen clock", "calibrate.py", "[busy - 1] for second in inside]", "[-1] for second in inside]"),
    ("the clock is judged after the load too", "calibrate.py", 'if start <= s["t_ns"] < end]', 'if start <= s["t_ns"]]'),
    ("an unknown clock counts as held", "calibrate.py", "    if not inside or not all(str(c) in second for second in inside for c in cpus):\n", "    if not inside or not all(str(c) in second for second in inside for c in cpus):\n        return [2000]\n    if False:\n"),
    ("a cool laptop is measured if its clock can't be fixed", "calibrate.py", '[s["rate"]], s, 1), "clock-hot")', '[s["rate"]], {**s, "duration_s": 1}, 1), "clock-hot")'),
    ("the clock has no margin", "calibrate.py", "if mhz < held[0]), held[0])", "if mhz <= held[0]), held[0])"),
    ("the clock stays fixed at the end", "calibrate.py", "        finally:\n            self.free_clock()\n", "        finally:\n            pass\n"),
    ("a clock that wasn't set goes unnoticed", "calibrate.py", "if any(not is_held(khz / 1000, mhz) or khz > mhz * 1050 for khz in now):", "if False:"),
    ("only the upper end of the clock is set", "calibrate.py", '            write("scaling_min_freq", mhz * 1000)\n', ""),
    ("a clock that can't be set stops the sitting", "calibrate.py", 'if name in ("health", "repeat") and', 'if name in ("clock", "health", "repeat") and'),
    ("a bad day is measured anyway", "calibrate.py", 'if name in ("health", "repeat") and not self.args.quick:', "if False:"),
    ("an interrupted calibration goes on", "calibrate.py", "                self.save()\n                return 130\n", "                self.save()\n                continue\n"),
    ("the generator gets the very slow cores", "calibrate.py", "    slow = [c for c in slow if int(about[\"max_khz\"].get(c) or 0) == top]\n", ""),
    ("one-CPU engines run on different CPUs", "calibrate.py", "self.server_cpus[-cpus:])", "self.server_cpus[-cpus:] if kind == 'kosh' else self.server_cpus[:cpus])"),
    ("a new round forgets the ones before", "search.py", "self.result = analyze.analyze(self.bundles)", "self.result = analyze.analyze(self.bundles[-1:])"),
    ("H1 forgets how even uniform keys were", "skew.py", "uniform[end] * uniform_share / share", "uniform[end] / share"),
    ("overlapping bounds count as a difference", "skew.py", 'found["lower"] >= expected["upper"]', 'found["lower"] > expected["lower"]'),
    ("a loss beyond H1 goes unnoticed", "skew.py", 'found["upper"] <= expected["lower"]', "False"),
    ("a missing bound counts as agreement", "skew.py", '        return "undecided: a bound is missing"\n', '        return "as H1 predicts"\n'),
    ("the quieter owner's share is used", "skew.py", 'max(r["owner_shares"])', 'min(r["owner_shares"])'),
    ("one good second counts as recovered", "skew.py", "recovered = bad[-1] + 1 if bad else 0", "recovered = bad[0] + 1 if bad else 0"),
    ("a run that ends badly counts as recovered", "skew.py", "recovered if recovered < len(after) else None", "recovered"),
    ("one skew is measured after the other", "skew.py", "turn = [s for s in searches.values() if not s.settled]", "turn = [s for s in searches.values() if not s.settled][:1]"),
    ("every turn has the same order", "skew.py", "            order.shuffle(turn)\n", ""),
    ("the study has no end", "skew.py", "if minutes > MAX_MINUTES:", "if False:"),
    ("an unfinished search looks finished", "skew.py", 'stage["settled"] = all(s.settled for s in searches.values())', 'stage["settled"] = True'),
    ("few keys that are slower still explain it", "skew.py", 'few["lower"] >= CACHE_EXPLAINS * hot["lower"]', 'few["lower"] >= 0.5 * hot["lower"]'),
    ("the second sitting measures the first one's targets", "skew.py", "    FIRST_RATES = OWNERS_FIRST_RATES\n", ""),
    ("the shift runs at the limit itself", "skew.py", "SHIFT_LOAD = 0.8", "SHIFT_LOAD = 1.0"),
    ("both targets are judged by 5 ms", "skew.py", "deadline_us=target, **LEVELS[level])\n                searches", "**LEVELS[level])\n                searches"),
    ("a request at the limit's bucket counts as within it", "large.py", 'h["sub_bits"]) <= limit_us * 1000)', 'h["sub_bits"]) <= limit_us * 1010)'),
    ("late replies aren't in the throughput", "large.py", '(measured["outcomes"]["good"] + measured["outcomes"]["late"])', 'measured["outcomes"]["good"]'),
    ("CPU time of the drain counts", "large.py", 'if start <= s["t_ns"] <= end]', 'if start <= s["t_ns"]]'),
    ("keys on the wrong thread go unnoticed", "large.py", 'stage["misplaced"].append(f"{name}/{r[\'id\']}")', "pass"),
    ("a full thread's cost is stated", "large.py", ' and loaded["busiest_thread"] < analyze.BUSY:', ":"),
    ("a hurt total still counts as hidden", "large.py", ' and s["answered_of_offered"] >= 0.99 for', " for"),
    ("a refused p99 counts as no", "large.py", '"no" if len(known) == len(hidden) else "undecided"', '"no"'),
    ("the first step is found by its first digit", "large.py", "min(steps(case), key=int)", "min(steps(case))"),
    ("small requests are at their limit", "large.py", "LOAD_FACTOR = 0.5", "LOAD_FACTOR = 1.0"),
    ("the large requests are judged too", "large.py", '"set_ratio": 0, "judged": False}', '"set_ratio": 0}'),
    ("every round has the cases in the same order", "large.py", "            order.shuffle(names)\n", ""),
    ("every round has the steps in the same order", "large.py", '"order_seed": calibrate.SEED + number}', '"order_seed": calibrate.SEED}'),
    ("both cases have their large keys on one thread", "large.py", '("kosh-2-other", "kosh-2", "other")', '("kosh-2-other", "kosh-2", "same")'),
    ("a run without its partner counts", "native.py", "for r in rounds.values() if len(r) == 2]", "for r in rounds.values() if 'kosh' in r for r in [{'redis': r['kosh'], **r}]]"),
    ("CPU time is compared as a percentage", "native.py", '/ 100 * float(r["seconds"])\n', "\n"),
    ("the luckiest number of io-threads wins", "native.py", 'key=lambda t: t["ops"]) if tried', 'key=lambda t: t["high"]) if tried'),
    ("a full client is only mentioned if it always was", "native.py", 'any(r["client_limited"] for r in good)', 'all(r["client_limited"] for r in good)'),
    ("lost runs are forgotten", "native.py", 'sum(r["ops"] is None for r in rows)', "0"),
    ("a resting CPU counts as a fallen clock", "native.py", "is_held(max(mhz.values()), reference)", "is_held(min(mhz.values()), reference)"),
    ("an AOF in RAM looks like one on a disk", "native.py", '", AOF in RAM"', '", AOF"'),
    ("the servers get the first CPUs", "shard_bench.py", "SERVER_CPUS[-cores:]", "SERVER_CPUS[:cores]"),
    ("a run gets the clock of the whole benchmark", "native.py", "if start <= t < start + seconds and mhz]", "if mhz]"),
    ("the client's clock is shown as the server's", "native.py", "[server])     #", "self.server_cpus)     #"),
    ("a resting CPU's clock is shown", "native.py", "seen = [max(mhz.values())", "seen = [min(mhz.values())"),
    ("a server with another clock isn't named", "native.py", "> usual * calibrate.CLOCK_WITHIN]", "> usual]"),
    ("the clock's reference is taken while the machine is slow", "calibrate.py", "if all(is_held(low, mhz) for low in lowest.values()):\n                    self", "if True:\n                    self"),
    ("the clock is never lowered for a reference", "calibrate.py", "for mhz in [c for c in CLOCKS_MHZ if c <= chosen]:", "for mhz in [chosen]:"),
    ("the client can't open its connections", "shard_bench.py", "resource.setrlimit(resource.RLIMIT_NOFILE, (wanted, hard))", "pass"),
    ("the client's names of columns are its result", "shard_bench.py", 'if r and r[0] != "test"]', "if r]"),
    ("more cores are measured than there are", "shard_bench.py", "for cores in [c for c in CORES if c <= len(SERVER_CPUS)]:", "for cores in CORES:"),
]


def tests_pass(bench):
    def passes(test):
        try:
            return subprocess.run([sys.executable, str(REPO / "bench/loadlab/tests" / test)],
                                  env={**os.environ, "LOADLAB": str(bench / "loadlab"), "PYTHONDONTWRITEBYTECODE": "1"},
                                  capture_output=True, timeout=60).returncode == 0
        except subprocess.TimeoutExpired:
            return False
    return passes("test_analyze.py") and passes("test_search.py") and passes("test_skew.py") and passes("test_large.py") and passes("test_native.py")


def main():
    if len(sys.argv) != 1:
        sys.exit(__doc__)
    with tempfile.TemporaryDirectory() as tmp:
        def copy(number, bug=None):
            bench = pathlib.Path(tmp) / str(number) / "bench"
            (bench / "loadlab").mkdir(parents=True)
            for name in ("benchlib.py", "shard_bench.py"):
                shutil.copy(REPO / "bench" / name, bench)
            for path in (REPO / "bench/loadlab").glob("*.py"):
                shutil.copy(path, bench / "loadlab")
            if bug:
                name, file, original, replacement = bug
                path = bench / "loadlab" / file if (bench / "loadlab" / file).exists() else bench / file
                text = path.read_text(encoding="utf-8")
                if text.count(original) != 1:
                    sys.exit(f"'{name}' no longer fits {file}: update this script")
                path.write_text(text.replace(original, replacement), encoding="utf-8")
            return bench

        copies = [copy(i, bug) for i, bug in enumerate([None, *BUGS])]
        with concurrent.futures.ThreadPoolExecutor(max(1, (os.cpu_count() or 2) // 2)) as pool:
            passed = list(pool.map(tests_pass, copies))
    if not passed.pop(0):
        sys.exit("The unmodified analysis must pass first")
    for bug, missed in zip(BUGS, passed):
        print(f"{'MISSED' if missed else 'caught':7} {bug[0]}")
    print(f"{passed.count(False)} of {len(BUGS)} planted bugs caught")
    sys.exit(1 if any(passed) else 0)


if __name__ == "__main__":
    main()
