#!/usr/bin/env python3
"""Plants bugs in INFO threads and --routing-seed and checks that the tests notice.

The server is compiled once; each bug then recompiles the one file it changes,
in a copy, and links it with the rest. The working tree isn't touched. The
unmodified server must pass the same tests first.

Usage: thread_diagnostics_bugs.py        (about a minute and a half; Linux)
"""

import concurrent.futures
import os
import pathlib
import subprocess
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[2]
THREADS, AOF = "test_threads", "test_shard_aof"
FORWARD = "    batch.items.push_back(item);\n    stats_.forwarded_out++;\n"

# (name, file in src/, original, replacement, test file, its tests that must fail)
BUGS = [
    ("commands sent away aren't counted", "EventLoop.cpp", FORWARD, "    batch.items.push_back(item);\n",
     THREADS, ["test_info_threads_names_the_right_thread"]),
    ("a command is counted at the wrong end", "EventLoop.cpp", FORWARD,
     "    batch.items.push_back(item);\n    stats_.ran_for_others++;\n", THREADS, ["test_info_threads_names_the_right_thread"]),
    ("a transaction counts as one command there", "EventLoop.cpp", "stats_.ran_for_others += item.commands;",
     "stats_.ran_for_others++;", THREADS, ["test_info_threads_adds_up"]),
    ("INFO's own messages are counted", "EventLoop.cpp", "if(!batch.requests.empty()) stats_.batches_in++;",
     "stats_.batches_in++;", THREADS, ["test_info_threads_adds_up"]),
    ("INFO resets the counters", "EventLoop.cpp", "            const InfoData info = localInfo(own);\n",
     "            const InfoData info = localInfo(own);\n            stats_.ran_for_others = 0;\n", THREADS, ["test_info_threads_adds_up"]),
    ("clients that left are still counted", "EventLoop.cpp", "    clients_.erase(fd);\n    stats_.clients = clients_.size();\n",
     "    clients_.erase(fd);\n", THREADS, ["test_info_threads_adds_up"]),
    ("a thread's numbers are shown under another's name", "EventLoop.cpp", "gather.threads[part] = info;",
     "gather.threads[(part + 1) % loops_] = info;", THREADS, ["test_info_threads_adds_up", "test_info_threads_names_the_right_thread"]),
    ("the main thread is renamed too", "Server.cpp", "    loops_[0]->run();\n",
     "    pthread_setname_np(pthread_self(), \"kosh-loop-0\");\n    loops_[0]->run();\n", THREADS, ["test_threads_have_names"]),
    ("the seed is ignored", "server_main.cpp", "config.routingSeed ? *config.routingSeed : SipKey::random();",
     "SipKey::random();", THREADS, ["test_routing_seed_fixes_the_placement"]),
    ("a bad seed's text is printed", "server_main.cpp", 'must be 32 hexadecimal digits\\n"', 'must be 32 hexadecimal digits: " << value << "\\n"',
     THREADS, ["test_options_for_shards"]),
    ("a seed that doesn't match the files is accepted", "server_main.cpp",
     "if(config.routingSeed && !(*config.routingSeed == layout.routing_key)) {", "if(false) {",
     AOF, ["test_a_routing_seed_must_match_the_files"]),
    ("the manifest records another key", "server_main.cpp", "formatManifest(config.threads, routingKey)",
     "formatManifest(config.threads, SipKey::random())", AOF, ["test_a_routing_seed_must_match_the_files"]),
]


def compile_file(source, output):
    done = subprocess.run(["g++", "-std=c++17", "-O1", "-I", str(REPO / "src"), "-c", str(source), "-o", str(output)],
                          capture_output=True, text=True)
    if done.returncode != 0:
        sys.exit(f"{source} doesn't compile:\n{done.stderr}")


def tests_pass(server, test_file, names):
    runner = ("import sys; sys.argv = ['t', sys.argv[1], *sys.argv[2:]]; sys.path.insert(0, 'tests/integration'); "
              f"import {test_file} as t; [getattr(t, n)() for n in sys.argv[2:]]; sys.exit(1 if t.failures else 0)")
    try:
        return subprocess.run([sys.executable, "-c", runner, str(server), *names], cwd=REPO, capture_output=True,
                              text=True, timeout=60).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def main():
    if len(sys.argv) != 1:
        sys.exit(__doc__)
    sources = [p for p in sorted((REPO / "src").glob("*.cpp")) if p.name != "main.cpp"]
    with tempfile.TemporaryDirectory() as tmp, \
            concurrent.futures.ThreadPoolExecutor(max(1, min(6, (os.cpu_count() or 2) // 2))) as pool:
        tmp = pathlib.Path(tmp)
        objects = {p.name: tmp / (p.stem + ".o") for p in sources}
        list(pool.map(lambda p: compile_file(p, objects[p.name]), sources))

        def build(job):
            number, bug = job
            linked = dict(objects)
            if bug is not None:
                name, file, original, replacement, _, _ = bug
                text = (REPO / "src" / file).read_text(encoding="utf-8")
                if text.count(original) != 1:
                    sys.exit(f"'{name}' no longer fits {file}: update this script")
                changed = tmp / f"{number}-{file}"
                changed.write_text(text.replace(original, replacement), encoding="utf-8")
                linked[file] = tmp / f"{number}.o"
                compile_file(changed, linked[file])
            # A test checks the process's name, so each server is called what the real one is
            server = tmp / f"server-{number}" / "kosh-server"
            server.parent.mkdir()
            subprocess.run(["g++", *map(str, linked.values()), "-o", str(server), "-pthread"], check=True)
            return server

        servers = list(pool.map(build, enumerate([None, *BUGS])))
        for test_file in (THREADS, AOF):
            names = sorted({name for bug in BUGS if bug[4] == test_file for name in bug[5]})
            if not tests_pass(servers[0], test_file, names):
                sys.exit(f"The unmodified server must pass {test_file} first")
        passed = list(pool.map(lambda pair: tests_pass(pair[0], pair[1][4], pair[1][5]), zip(servers[1:], BUGS)))
    for bug, missed in zip(BUGS, passed):
        print(f"{'MISSED' if missed else 'caught':7} {bug[0]}")
    print(f"{passed.count(False)} of {len(BUGS)} planted bugs caught")
    sys.exit(1 if any(passed) else 0)


if __name__ == "__main__":
    main()
