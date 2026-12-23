#!/usr/bin/env python3
"""Plants bugs in the LoadLab analysis and checks that its tests notice.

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

# (name, file in bench/loadlab/, original, replacement)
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
    ("a thread's forwarded commands count as its own", "analyze.py", '- (a["forwarded_out"] - b["forwarded_out"])', ""),
    ("bundles from different programs are mixed", "analyze.py", "if seen[part].setdefault(name, value) != value:", "if False:"),
    ("bundles with different seeds are mixed", "analyze.py", 'if k not in ("rates", "repeats", "engines", "question")}',
     'if k not in ("rates", "repeats", "engines", "question", "seed")}'),
    ("the warnings aren't shown", "report.py", '    if a["warnings"]:\n', "    if False:\n"),
]


def tests_pass(bench):
    return subprocess.run([sys.executable, str(REPO / "bench/loadlab/tests/test_analyze.py")],
                          env={**os.environ, "LOADLAB": str(bench / "loadlab"), "PYTHONDONTWRITEBYTECODE": "1"},
                          capture_output=True, timeout=120).returncode == 0


def main():
    if len(sys.argv) != 1:
        sys.exit(__doc__)
    with tempfile.TemporaryDirectory() as tmp:
        def copy(number, bug=None):
            bench = pathlib.Path(tmp) / str(number) / "bench"
            (bench / "loadlab").mkdir(parents=True)
            shutil.copy(REPO / "bench/benchlib.py", bench)
            for path in (REPO / "bench/loadlab").glob("*.py"):
                shutil.copy(path, bench / "loadlab")
            if bug:
                name, file, original, replacement = bug
                path = bench / "loadlab" / file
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
