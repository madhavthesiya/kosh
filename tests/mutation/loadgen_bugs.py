#!/usr/bin/env python3
"""Plants bugs in kosh-loadgen and checks that the tests notice.

Each bug is one edit to a copy of the sources; the working tree isn't touched.
A bug is caught if the sources still build and the named test then fails. The
unmodified sources must pass the same tests first, or a failure would prove
nothing.

Usage: loadgen_bugs.py path/to/kosh-server     (about a minute; Linux)
"""

import concurrent.futures
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[2]
CORE, WORKLOAD, TOOL = "bench/LoadgenCore.h", "bench/LoadgenWorkload.h", "bench/loadgen.cpp"
UNIT, WORKLOAD_UNIT = "test_loadgen", "test_loadgen_workload"

# (name, file, original, replacement, what must fail: a unit test program, or one
# test of tests/integration/test_loadgen.py)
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
    ("growing the in-flight queue reorders it", CORE, "bigger[i] = items_[(head_ + i) & (items_.size() - 1)];",
     "bigger[i] = items_[i];", UNIT),
    ("requests due after a connection died vanish", TOOL, "Conn& c = conns_[schedule_.take()];",
     "Conn& c = conns_[schedule_.take()];\n            if(c.dead) continue;", "OutcomeTest.test_server_killed_mid_run"),
    ("a reply is judged as if every request were a GET", TOOL, "judge(reply, request.isSet,", "judge(reply, false,",
     "OutcomeTest.test_healthy_run_is_all_good"),

    ("a connection takes its neighbour's slots", WORKLOAD, "else n_ += step_;", "else n_ += step_ + 1;", WORKLOAD_UNIT),
    ("a request carries the next one's due time", WORKLOAD, "        r.due = arrivals_.due();\n",
     "        arrivals_.advance();\n        r.due = arrivals_.due();\n", WORKLOAD_UNIT),
    ("each connection sends at the whole class's rate", WORKLOAD, " / static_cast<double>(sharing);", ";", WORKLOAD_UNIT),
    ("the random numbers ignore the connection", WORKLOAD, "+ trafficClass) + connection)", "+ trafficClass))", WORKLOAD_UNIT),
    ("the random numbers ignore the class", WORKLOAD, "mix64(mix64(seed) + trafficClass)", "mix64(mix64(seed))", WORKLOAD_UNIT),
    ("the hot keys aren't shuffled", WORKLOAD, "for(uint64_t i = keys - 1; i > 0; i--) std::swap", "for(uint64_t i = 0; i > 0; i--) std::swap", WORKLOAD_UNIT),
    ("the first Zipf rank counts twice", WORKLOAD, "std::pow(static_cast<double>(rank + 1), -s)",
     "std::pow(static_cast<double>(std::max<uint64_t>(rank, 1)), -s)", WORKLOAD_UNIT),
    ("every server gets the same rate, whatever its keys", WORKLOAD, "return keys_.shareOf(instance, phaseOf(from))",
     "return 1.0 / static_cast<double>(keys_.instances())", WORKLOAD_UNIT),
    ("the hot set moves, the servers' rates don't", WORKLOAD, "return keys_.shareOf(instance, phaseOf(from))",
     "return keys_.shareOf(instance, phaseOf(from * 0))", WORKLOAD_UNIT),
    ("the hot set moves without the warm-up", WORKLOAD, "due >= warmupNs_ + config_.shiftAt * 1000000000u ?",
     "due >= config_.shiftAt * 500000000u ?", WORKLOAD_UNIT),
    ("a thread serves only one of two servers", WORKLOAD, "dealt[turn++ % threads].push_back(i)", "dealt[i % threads].push_back(i)", WORKLOAD_UNIT),
    ("the steps ignore the warm-up", WORKLOAD, "times.push_back(warmupNs_ + step.first * 1000000000u)",
     "times.push_back(step.first * 1000000000u)", WORKLOAD_UNIT),
    ("the classes share one result", TOOL, "results[classOf[t]].add(", "results[0].add(",
     "WorkloadTest.test_classes_keep_their_own_keys_sizes_and_counts"),
    ("a class's connections go to the wrong server", TOOL, "config.ports[plans[k].instanceOf(i)]",
     "config.ports[(plans[k].instanceOf(i) + 1) % config.ports.size()]", "WorkloadTest.test_zipf_over_two_servers_sends_each_its_share"),
    ("keys are drawn when they are sent, not by position", TOOL, "builder_.build(c.out, request.key, request.isSet);",
     "builder_.build(c.out, mix64(nowNs()) % plan_.config().keys, request.isSet);",
     "WorkloadTest.test_a_full_socket_does_not_change_the_requests"),
]


def build(tree, suite):
    unit = suite in (UNIT, WORKLOAD_UNIT)
    source, output = (f"tests/{suite}.cpp", suite) if unit else (TOOL, "kosh-loadgen")
    done = subprocess.run(["g++", "-std=c++17", "-O1", source, "-o", output, "-pthread"], cwd=tree,
                          capture_output=True, text=True)
    return done.returncode == 0, done.stderr


def suite_passes(tree, suite, server):
    if suite in (UNIT, WORKLOAD_UNIT):
        command = [f"./{suite}"]
    else:
        runner = ("import sys, unittest; sys.path.insert(0, 'tests/integration'); import test_loadgen as t, test_server; "
                  "t.LOADGEN, test_server.SERVER_BINARY = sys.argv[1:3]; "
                  "unittest.main(module=t, argv=['t'] + sys.argv[3:])")
        command = [sys.executable, "-c", runner, "./kosh-loadgen", server, *suite.split()]
    try:
        return subprocess.run(command, cwd=tree, capture_output=True, text=True, timeout=45).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def copy_sources(tree):
    for folder in ("bench", "tests/integration"):
        (tree / folder).mkdir(parents=True)
        for path in (REPO / folder).iterdir():
            if path.suffix in (".cpp", ".h", ".py"):
                shutil.copy(path, tree / folder)
    for name in (UNIT, WORKLOAD_UNIT):
        shutil.copy(REPO / f"tests/{name}.cpp", tree / "tests")


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    server = os.path.abspath(sys.argv[1])
    with tempfile.TemporaryDirectory() as tmp:
        integration = " ".join(bug[4] for bug in BUGS if bug[4] not in (UNIT, WORKLOAD_UNIT))
        jobs = [("no bug", None, None, None, suite) for suite in (UNIT, WORKLOAD_UNIT, integration)] + BUGS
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

        # Four builds, and three runs, at a time: each run needs two cores of its
        # own, for the server and for the generator, which never sleeps
        cpus = os.cpu_count() or 2
        with concurrent.futures.ThreadPoolExecutor(max(1, min(4, cpus // 2))) as pool:
            builds = list(pool.map(build, trees, [job[4] for job in jobs]))
        for (name, *_), (built, errors) in zip(jobs, builds):
            if not built:
                sys.exit(f"'{name}' doesn't compile:\n{errors}")
        with concurrent.futures.ThreadPoolExecutor(max(1, min(3, cpus // 4))) as pool:
            passes = list(pool.map(suite_passes, trees, [job[4] for job in jobs], [server] * len(jobs)))

        missed = 0
        for (name, file, _, _, suite), passed in zip(jobs, passes):
            if file is None:
                print(f"{'passes' if passed else 'FAILS':7} {name}  [{suite}]")
                if not passed:
                    sys.exit("The unmodified sources must pass first")
            else:
                missed += passed
                print(f"{'MISSED' if passed else 'caught':7} {name}  [{suite}]")
        print(f"{len(BUGS) - missed} of {len(BUGS)} planted bugs caught")
        sys.exit(1 if missed else 0)


if __name__ == "__main__":
    main()
