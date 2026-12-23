#!/usr/bin/env python3
"""Plants bugs in kosh-loadgen's accounting and checks that the tests notice.

Each bug is one edit to a copy of the sources; the working tree isn't touched.
A bug is caught if the sources still build and the named test then fails. The
unmodified sources must pass the same tests first, or a failure would prove
nothing.

Usage: loadgen_accounting.py path/to/kosh-server     (about a minute; Linux)
"""

import concurrent.futures
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[2]
CORE, TOOL = "bench/LoadgenCore.h", "bench/loadgen.cpp"
UNIT = "unit"

# (name, file, original, replacement, what must fail: the unit tests, or one
# test of OutcomeTest in tests/integration/test_loadgen.py)
BUGS = [
    ("the measured group starts one request late", CORE, "due >= from &&", "due > from &&", UNIT),
    ("the measured group ends one request late", CORE, "&& due < to;", "&& due <= to;", UNIT),
    ("a missing key counts as good", CORE, "reply.kind == ReplyKind::Bulk && reply.length == valueSize;",
     "reply.kind == ReplyKind::Nil || (reply.kind == ReplyKind::Bulk && reply.length == valueSize);", UNIT),
    ("a late reply counts as good", CORE, "Verdict::Good : Verdict::Late;", "Verdict::Good : Verdict::Good;", UNIT),
    ("the deadline itself is late", CORE, "latency <= deadline", "latency < deadline", UNIT),
    ("a dead connection's unsent requests count twice", CORE, "all.connectionLost = scheduled_ - answered_;",
     "all.connectionLost = scheduled_ - answered_; all.neverSent = scheduled_ - sent_;", UNIT),
    ("never sent is reported as no reply", CORE, "all.neverSent = scheduled_ - sent_;",
     "all.noReply += scheduled_ - sent_;", UNIT),
    ("a connection takes its neighbour's slots", CORE, "n_ += step_;", "n_ += step_ + 1;", UNIT),
    ("growing the in-flight queue reorders it", CORE, "bigger[i] = items_[(head_ + i) & (items_.size() - 1)];",
     "bigger[i] = items_[i];", UNIT),
    ("a request carries the next one's due time", TOOL, "c.writing.due = c.toSend.due();\n                c.toSend.advance();",
     "c.toSend.advance();\n                c.writing.due = c.toSend.due();", "test_missing_keys_are_wrong"),
    ("requests due after a connection died vanish", TOOL, "Conn& c = conns_[schedule_.take()];",
     "Conn& c = conns_[schedule_.take()];\n            if(c.dead) continue;", "test_server_killed_mid_run"),
    ("a reply is judged as if every request were a GET", TOOL, "judge(reply, request.isSet,", "judge(reply, false,", "test_healthy_run_is_all_good"),
]


def build(tree, suite):
    source, output = ("tests/test_loadgen.cpp", "test_loadgen") if suite == UNIT else (TOOL, "kosh-loadgen")
    done = subprocess.run(["g++", "-std=c++17", "-O1", source, "-o", output, "-pthread"], cwd=tree,
                          capture_output=True, text=True)
    return done.returncode == 0, done.stderr


def suite_passes(tree, suite, server):
    if suite == UNIT:
        command = ["./test_loadgen"]
    else:
        runner = ("import sys, unittest; sys.path.insert(0, 'tests/integration'); import test_loadgen as t, test_server; "
                  "t.LOADGEN, test_server.SERVER_BINARY = sys.argv[1:3]; "
                  "unittest.main(module=t, argv=['t'] + ['OutcomeTest.' + n for n in sys.argv[3:]])")
        command = [sys.executable, "-c", runner, "./kosh-loadgen", server, *suite.split()]
    try:
        return subprocess.run(command, cwd=tree, capture_output=True, text=True, timeout=30).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def copy_sources(tree):
    for folder in ("bench", "tests/integration"):
        (tree / folder).mkdir(parents=True)
        for path in (REPO / folder).iterdir():
            if path.suffix in (".cpp", ".h", ".py"):
                shutil.copy(path, tree / folder)
    shutil.copy(REPO / "tests/test_loadgen.cpp", tree / "tests")


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    server = os.path.abspath(sys.argv[1])
    with tempfile.TemporaryDirectory() as tmp:
        integration = " ".join(bug[4] for bug in BUGS if bug[4] != UNIT)
        jobs = [("no bug", None, None, None, suite) for suite in (UNIT, integration)] + BUGS
        trees = []
        for i, (name, file, original, replacement, _) in enumerate(jobs):
            tree = pathlib.Path(tmp) / str(i)
            copy_sources(tree)
            if file is not None:
                text = (tree / file).read_text(encoding="utf-8")
                if text.count(original) != 1:
                    sys.exit(f"'{name}' no longer fits {file}: update this script")
                (tree / file).write_text(text.replace(original, replacement), encoding="utf-8")
            trees.append(tree)

        # Builds share the CPUs; the runs don't, since a spinning generator needs a core
        with concurrent.futures.ThreadPoolExecutor(max(1, min(4, (os.cpu_count() or 2) // 2))) as pool:
            builds = list(pool.map(build, trees, [job[4] for job in jobs]))

        missed = 0
        for (name, file, _, _, suite), tree, (built, errors) in zip(jobs, trees, builds):
            if not built:
                sys.exit(f"'{name}' doesn't compile:\n{errors}")
            passed = suite_passes(tree, suite, server)
            ok = passed == (file is None)
            missed += not ok
            verdict = ("passes" if passed else "FAILS") if file is None else ("caught" if not passed else "MISSED")
            print(f"{verdict:7} {name}  [{suite}]", flush=True)
            if file is None and not passed:
                sys.exit("The unmodified sources must pass first")
        print(f"{len(BUGS) - missed} of {len(BUGS)} planted bugs caught")
        sys.exit(1 if missed else 0)


if __name__ == "__main__":
    main()
