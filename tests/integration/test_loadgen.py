#!/usr/bin/env python3
"""kosh-loadgen against a real kosh-server. The central check: freeze the server
for a known time and compare what the tool reports with what arithmetic says.

Usage: test_loadgen.py path/to/kosh-loadgen path/to/kosh-server
"""

import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_server
from test_server import ServerProcess

LOADGEN = None  # set from the command line in __main__


def run_loadgen(port, *args, timeout=60):
    """Runs the tool and returns (exit status, parsed JSON or None, stdout)."""
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "out.json")
        done = subprocess.run(
            [LOADGEN, "--port", str(port), "--json", path, "--keyspace", "1000", *map(str, args)],
            capture_output=True, text=True, timeout=timeout)
        data = None
        if os.path.exists(path):
            with open(path) as f:
                data = json.load(f)
            check_accounting(data)
        return done.returncode, data, done.stdout


def check_accounting(data):
    """Holds for every run, whatever happened in it."""
    outcomes = data["outcomes"]
    answered = sum(outcomes[k] for k in ("good", "late", "wrong", "server_error"))
    assert sum(outcomes.values()) == data["scheduled"], data["outcomes"]
    assert answered == data["answered"], data["outcomes"]
    for c in data["classes"]:
        assert sum(c["outcomes"].values()) == c["scheduled"], c
        assert sum(count for _, count in c["histograms"]["intended"]) == c["answered"], c["name"]
        if c["arrivals"] == "constant" and not c["steps"]:
            assert c["scheduled"] == c["rate"] * data["duration_s"], c["scheduled"]
    assert sum(c["scheduled"] for c in data["classes"]) == data["scheduled"]
    assert sum(data["windows"]["scheduled"]) == data["scheduled"], data["windows"]
    assert sum(data["windows"]["good"]) == outcomes["good"], data["windows"]
    for name in ("intended", "actual"):
        assert sum(count for _, count in data["histograms"][name]) == answered, name


def bucket_of(value, sub_bits):
    """Histogram::indexOf, for reading the JSON's [bucket, count] pairs"""
    if value < 1 << sub_bits:
        return value
    shift = value.bit_length() - 1 - sub_bits
    return ((shift + 1) << sub_bits) + (value >> shift) - (1 << sub_bits)


def percentile(rows, name):
    return next(row for row in rows if row["name"] == name)


class StallTest(unittest.TestCase):
    def _stall_run(self, rate, duration, warmup, drain):
        server = ServerProcess()
        try:
            measured = {}

            def stall():
                time.sleep(warmup + 1.5)
                os.kill(server.proc.pid, signal.SIGSTOP)
                begin = time.monotonic()
                time.sleep(0.4)
                measured["stall"] = time.monotonic() - begin
                os.kill(server.proc.pid, signal.SIGCONT)

            staller = threading.Thread(target=stall)
            staller.start()
            status, data, out = run_loadgen(
                server.port, "--rate", rate, "--duration", duration, "--warmup", warmup, "--drain", drain)
            staller.join()
        finally:
            server.proc.send_signal(signal.SIGCONT)
            server.stop()
        return status, data, out, measured["stall"]

    def test_known_stall_matches_the_arithmetic(self):
        """Requests due during a stall of S seconds wait from their due time to
        its end, so their latencies spread evenly over 0..S. In T measured
        seconds a fraction S/T of all requests is in that ramp, so the
        percentile p is about S - (1 - p) * T."""
        rate, duration, warmup, drain = 5000, 4, 1, 5
        # On a busy machine the generator itself can run late, and the tool
        # then refuses the percentile: the self-check working, and no evidence
        # about the server. Rerun only for that measured reason.
        for _ in range(3):
            status, data, out, stall_s = self._stall_run(rate, duration, warmup, drain)
            if data is None or not any(r["status"] == "client_late" for r in data["intended"]):
                break

        self.assertEqual(status, 0, out)
        self.assertEqual(data["unanswered"], 0)
        self.assertEqual(data["answered"], rate * duration)

        max_s = data["max_ns"] / 1e9
        self.assertGreaterEqual(max_s, stall_s - 0.02, out)
        self.assertLessEqual(max_s, stall_s + 0.25, out)

        for name, p in (("p99", 0.99), ("p99.9", 0.999)):
            row = percentile(data["intended"], name)
            self.assertEqual(row["status"], "ok", out)
            expected = stall_s - (1 - p) * duration
            self.assertLess(abs(row["value_ns"] / 1e9 - expected), 0.10 * stall_s + 0.03,
                            f"{name}: expected about {expected:.3f} s\n{out}")
            self.assertEqual(row["windows_above"], 1, out)

        # The median is a request nowhere near the stall
        p50 = percentile(data["intended"], "p50")["value_ns"] / 1e9
        self.assertLess(p50, 0.05, out)


    def test_full_socket_still_counts_from_the_schedule(self):
        """In a plain stall the kernel keeps accepting requests, so the send
        time and the intended time agree. Here large values fill the socket
        buffers early in the stall, so later requests wait inside the
        generator. Timing from the send would lose exactly that wait, which is
        what makes this the case that separates the two clocks.
        p90 is a request due 0.4 s into the stall, well after the buffers fill."""
        rate, duration, warmup = 1000, 4, 1
        server = ServerProcess("--appendonly", "no")
        try:
            measured = {}

            def stall():
                time.sleep(warmup + 1.5)
                os.kill(server.proc.pid, signal.SIGSTOP)
                begin = time.monotonic()
                time.sleep(1.0)
                measured["stall"] = time.monotonic() - begin
                os.kill(server.proc.pid, signal.SIGCONT)

            staller = threading.Thread(target=stall)
            staller.start()
            status, data, out = run_loadgen(
                server.port, "--rate", rate, "--duration", duration, "--warmup", warmup, "--drain", 10,
                "--connections", 2, "--set-ratio", 1, "--value-size", 100000, "--keyspace", 100)
            staller.join()
        finally:
            server.proc.send_signal(signal.SIGCONT)
            server.stop()

        self.assertEqual(status, 0, out)
        intended = percentile(data["intended"], "p90")
        actual = percentile(data["actual"], "p90")
        self.assertEqual(intended["status"], "ok", out)
        # The server clears the backlog while new requests keep arriving, and
        # 100 KB values make that take a while. With load R/C = rho the latency
        # falls from S to 0 over S/(1-rho), so p is S - (1-p)*T*(1-rho): from
        # S - (1-p)*T if the backlog clears at once, up to S if it barely does.
        stall_s = measured["stall"]
        seen = intended["value_ns"] / 1e9
        self.assertGreaterEqual(seen, stall_s - 0.1 * duration - 0.03, out)
        self.assertLessEqual(seen, stall_s + 0.05, out)
        self.assertLess(actual["value_ns"], intended["value_ns"] / 2, out)

    def test_each_reply_is_timed_from_its_own_slot(self):
        """At a low rate the connections' slots are far apart (50 ms here), so
        matching a reply to the wrong slot would add tens of milliseconds."""
        server = ServerProcess("--appendonly", "no")
        try:
            status, data, out = run_loadgen(server.port, "--rate", 20, "--duration", 6, "--warmup", 0,
                                            "--connections", 4, "--no-prefill")
        finally:
            server.stop()
        self.assertEqual(status, 0, out)
        self.assertLess(percentile(data["intended"], "p50")["value_ns"] / 1e9, 0.02, out)


class OutcomeTest(unittest.TestCase):
    """run_loadgen checks that the outcomes add up in every test of this file;
    these check that each request gets the right one."""

    def _run(self, *args, server_args=("--appendonly", "no"), during=None):
        """`during` gets the server process, on another thread, as the run starts"""
        server = ServerProcess(*server_args)
        try:
            helper = threading.Thread(target=during, args=(server.proc,)) if during else None
            if helper:
                helper.start()
            result = run_loadgen(server.port, *args)
            if helper:
                helper.join()
        finally:
            if server.is_running():
                server.proc.send_signal(signal.SIGCONT)
            server.stop()
        return result

    def assertOutcomes(self, data, out, **expected):
        seen = {k: v for k, v in data["outcomes"].items() if v}
        self.assertEqual(seen, expected, out)

    def test_healthy_run_is_all_good(self):
        status, data, out = self._run("--rate", 2000, "--duration", 2, "--warmup", 1, "--set-ratio", 0.5)
        self.assertEqual(status, 0, out)
        self.assertEqual(data["schema_version"], 2)
        self.assertIsNone(data["deadline_us"])
        self.assertOutcomes(data, out, good=4000)
        self.assertEqual(data["windows"]["scheduled"], [2000, 2000])
        self.assertIn("outcomes: 4000 good, 0 late", out)

    def test_missing_keys_are_wrong(self):
        status, data, out = self._run("--rate", 500, "--duration", 1, "--warmup", 0, "--set-ratio", 0, "--no-prefill")
        self.assertEqual(status, 0, out)      # unchanged for old command lines
        self.assertOutcomes(data, out, wrong=500)

    def test_values_of_another_length_are_wrong(self):
        server = ServerProcess("--appendonly", "no")
        try:
            run_loadgen(server.port, "--rate", 100, "--duration", 1, "--warmup", 0, "--value-size", 64)
            _, data, out = run_loadgen(server.port, "--rate", 500, "--duration", 1, "--warmup", 0,
                                       "--value-size", 65, "--set-ratio", 0, "--no-prefill")
        finally:
            server.stop()
        self.assertOutcomes(data, out, wrong=500)

    def test_error_replies(self):
        # The warm-up's errors are in "errors", as before, but not in the outcomes
        status, data, out = self._run("--rate", 500, "--duration", 1, "--warmup", 1, "--no-prefill",
                                      server_args=("--requirepass", "secret"))
        self.assertEqual(status, 3, out)
        self.assertEqual(data["errors"], 1000, out)
        self.assertOutcomes(data, out, server_error=500)

    def test_deadline_nothing_can_meet(self):
        status, data, out = self._run("--rate", 500, "--duration", 1, "--warmup", 0, "--deadline-us", 1)
        self.assertEqual(status, 0, out)
        self.assertEqual(data["deadline_us"], 1)
        self.assertOutcomes(data, out, late=500)

    def test_stall_makes_the_requests_due_in_it_late(self):
        """With a stall of S and a deadline D, the requests due in its first
        S - D seconds are late. More are late while the server clears the
        backlog, and how many depends on its speed, so the exact number is
        checked against the run's own histogram instead."""
        measured = {}

        def stall(proc):
            time.sleep(1.5)
            os.kill(proc.pid, signal.SIGSTOP)
            begin = time.monotonic()
            time.sleep(0.6)
            measured["stall"] = time.monotonic() - begin
            os.kill(proc.pid, signal.SIGCONT)

        rate = 5000
        _, data, out = self._run("--rate", rate, "--duration", 3, "--warmup", 0, "--deadline-us", 200000, during=stall)
        late = data["outcomes"]["late"]
        self.assertGreaterEqual(late, int(rate * (measured["stall"] - 0.2)), out)

        # The deadline falls inside a bucket, whose samples may be on either side
        deadline_bucket = bucket_of(200000 * 1000, data["histograms"]["sub_bits"])
        counts = data["histograms"]["intended"]
        above = sum(count for bucket, count in counts if bucket > deadline_bucket)
        inside = sum(count for bucket, count in counts if bucket == deadline_bucket)
        self.assertGreaterEqual(late, above, out)
        self.assertLessEqual(late, above + inside, out)
        self.assertEqual(data["outcomes"]["late"] + data["outcomes"]["good"], 3 * rate, out)

    def test_server_killed_mid_run(self):
        def kill(proc):
            time.sleep(1.2)
            proc.kill()

        status, data, out = self._run("--rate", 1000, "--duration", 3, "--warmup", 0, "--no-prefill",
                                      "--set-ratio", 1, during=kill)
        self.assertEqual(status, 3, out)
        self.assertEqual(data["connections_lost"], 8, out)
        # Including the requests that came due after the connections died
        self.assertGreater(data["outcomes"]["connection_lost"], 1500, out)
        self.assertEqual(data["outcomes"]["never_sent"] + data["outcomes"]["no_reply"], 0, out)

    def test_frozen_server_splits_sent_from_never_sent(self):
        """100 KB values fill the socket buffers, so some requests are sent and
        unanswered while the later ones never leave the generator."""
        def freeze(proc):
            time.sleep(1.0)
            os.kill(proc.pid, signal.SIGSTOP)

        status, data, out = self._run("--rate", 1000, "--duration", 2, "--warmup", 0, "--drain", 1, "--no-prefill",
                                      "--set-ratio", 1, "--value-size", 100000, "--connections", 2, during=freeze)
        self.assertEqual(status, 3, out)
        self.assertGreater(data["outcomes"]["no_reply"], 0, out)
        self.assertGreater(data["outcomes"]["never_sent"], 300, out)
        self.assertEqual(data["outcomes"]["no_reply"] + data["outcomes"]["never_sent"], data["unanswered"], out)


class WorkloadTest(unittest.TestCase):
    """The workload is checked exactly in tests/test_loadgen_workload.cpp; these
    check that it reaches the server, by the server's own counts."""

    @staticmethod
    def _stats(port):
        with test_server.Client(port) as client:
            text = client.call("INFO", "stats").decode()
        return dict(line.split(":", 1) for line in text.split("\r\n") if ":" in line)

    @staticmethod
    def _keys(port):
        keys, cursor = set(), b"0"
        with test_server.Client(port) as client:
            while True:
                cursor, batch = client.call("SCAN", cursor.decode(), "COUNT", "1000")
                keys.update(batch)
                if cursor == b"0":
                    return keys

    def test_classes_keep_their_own_keys_sizes_and_counts(self):
        server = ServerProcess("--appendonly", "no")
        try:
            status, data, out = run_loadgen(
                server.port, "--duration", 2, "--warmup", 0,
                "--class", "small:rate=2000,conns=4,threads=2,arrivals=poisson,dist=zipf:0.99",
                "--class", "large:rate=50,conns=2,size=100000,keys=20,tag=big,set=0.5")
            with test_server.Client(server.port) as client:
                self.assertEqual(len(client.call("GET", "key:000000000999")), 64)
                self.assertEqual(len(client.call("GET", "{big}:key:000000000019")), 100000)
                self.assertEqual(client.call("DBSIZE"), 1020)
        finally:
            server.stop()
        self.assertEqual(status, 0, out)
        small, large = data["classes"]
        self.assertEqual(large["outcomes"]["good"], 100, out)
        self.assertEqual(small["outcomes"]["good"], small["scheduled"], out)
        self.assertLess(abs(small["scheduled"] - 4000), 320)          # 5 standard deviations
        self.assertIn("== large: target 50 req/s", out)

    def test_zipf_over_two_servers_sends_each_its_share(self):
        first, second = ServerProcess("--appendonly", "no"), ServerProcess("--appendonly", "no")
        try:
            status, data, out = run_loadgen(
                first.port, "--ports", f"{first.port},{second.port}", "--rate", 5000, "--duration", 2, "--warmup", 0,
                "--arrivals", "poisson", "--dist", "zipf:1.2", "--set-ratio", 0)
            self.assertEqual(status, 0, out)
            hits = [int(self._stats(s.port)["keyspace_hits"]) for s in (first, second)]
            misses = [int(self._stats(s.port)["keyspace_misses"]) for s in (first, second)]
        finally:
            first.stop()
            second.stop()
        instances = data["classes"][0]["instances"]
        self.assertEqual([i["sent"] for i in instances], hits, out)
        self.assertEqual(misses, [0, 0], out)
        self.assertGreater(abs(hits[0] - hits[1]), 1000, "the skew should show")
        for i in instances:
            self.assertLess(abs(i["sent"] - i["expected"]), 0.05 * data["scheduled"], out)

    def test_a_full_socket_does_not_change_the_requests(self):
        """Each SET leaves its key behind, so the keys on the server show which
        requests were made. A freeze that fills the sockets must not change them."""
        seen = []
        for freeze in (False, True):
            server = ServerProcess("--appendonly", "no")
            try:
                def stall(pid=server.proc.pid):
                    time.sleep(0.6)
                    os.kill(pid, signal.SIGSTOP)
                    time.sleep(1.0)
                    os.kill(pid, signal.SIGCONT)

                helper = threading.Thread(target=stall)
                if freeze:
                    helper.start()
                status, data, out = run_loadgen(
                    server.port, "--rate", 500, "--duration", 2, "--warmup", 0, "--connections", 4, "--set-ratio", 1,
                    "--value-size", 100000, "--arrivals", "poisson")
                if freeze:
                    helper.join()
                    self.assertGreater(data["max_ns"], 0.8e9, "the freeze should show")
                self.assertEqual(status, 0, out)
                seen.append(self._keys(server.port))
            finally:
                server.stop()
        self.assertGreater(len(seen[0]), 400)
        self.assertEqual(seen[0], seen[1])

    def test_rate_steps(self):
        server = ServerProcess("--appendonly", "no")
        try:
            status, data, out = run_loadgen(server.port, "--rate", 1000, "--duration", 3, "--warmup", 1,
                                            "--steps", "1:500/2:2000")
        finally:
            server.stop()
        self.assertEqual(status, 0, out)
        self.assertEqual(data["windows"]["scheduled"], [1000, 500, 2000], out)


class RefusalTest(unittest.TestCase):
    def test_too_few_samples_are_refused(self):
        server = ServerProcess()
        try:
            status, data, out = run_loadgen(server.port, "--rate", 200, "--duration", 2, "--warmup", 0,
                                            "--connections", 2)
        finally:
            server.stop()
        self.assertEqual(status, 0, out)
        self.assertEqual(data["answered"], 400)
        self.assertEqual(percentile(data["intended"], "p50")["status"], "ok", out)
        self.assertEqual(percentile(data["intended"], "p99")["status"], "too_few_samples", out)
        self.assertEqual(percentile(data["intended"], "p99.9")["status"], "too_few_samples", out)
        self.assertIn("N/A: needs 100000 samples", out)

    def test_unanswered_requests_refuse_the_tail(self):
        server = ServerProcess()
        try:
            def freeze():
                time.sleep(1.0)
                os.kill(server.proc.pid, signal.SIGSTOP)

            freezer = threading.Thread(target=freeze)
            freezer.start()
            status, data, out = run_loadgen(server.port, "--rate", 1000, "--duration", 2, "--warmup", 0,
                                            "--drain", 1, "--no-prefill")
            freezer.join()
        finally:
            server.proc.send_signal(signal.SIGCONT)
            server.stop()
        self.assertEqual(status, 3, out)
        self.assertGreater(data["unanswered"], 500, out)
        self.assertEqual(percentile(data["intended"], "p99")["status"], "unfinished", out)
        self.assertIn("max     over", out)


class FailureTest(unittest.TestCase):
    def test_nothing_listening(self):
        port = test_server.free_port()
        done = subprocess.run([LOADGEN, "--port", str(port), "--rate", "100", "--duration", "1"],
                              capture_output=True, text=True, timeout=10)
        self.assertEqual(done.returncode, 2)

    def test_error_replies_are_counted(self):
        server = ServerProcess("--requirepass", "secret")
        try:
            status, data, out = run_loadgen(server.port, "--rate", 500, "--duration", 1, "--warmup", 0,
                                            "--no-prefill", "--connections", 2)
        finally:
            server.stop()
        self.assertEqual(status, 3, out)
        self.assertEqual(data["errors"], 500, out)
        self.assertEqual(data["answered"], 500)

    def test_prefill_failure_stops_the_run(self):
        server = ServerProcess("--requirepass", "secret")
        try:
            done = subprocess.run([LOADGEN, "--port", str(server.port), "--rate", "100", "--duration", "1"],
                                  capture_output=True, text=True, timeout=10)
        finally:
            server.stop()
        self.assertEqual(done.returncode, 2)
        self.assertIn("prefill failed", done.stderr)

    def test_several_instances_each_get_their_own_keys(self):
        first, second = ServerProcess(), ServerProcess()
        try:
            status, data, out = run_loadgen(first.port, "--ports", f"{first.port},{second.port}", "--rate", 2000,
                                            "--duration", 1, "--warmup", 0, "--connections", 4, "--set-ratio", 0)
            self.assertEqual(status, 0, out)
            with test_server.Client(first.port) as a, test_server.Client(second.port) as b:
                self.assertEqual(a.call("DBSIZE"), 500)
                self.assertEqual(b.call("DBSIZE"), 500)
                self.assertIsNotNone(a.call("GET", "key:000000000000"))
                self.assertIsNone(a.call("GET", "key:000000000001"))
                self.assertIsNotNone(b.call("GET", "key:000000000001"))
                self.assertIsNone(b.call("GET", "key:000000000000"))
                # Every GET found its key, on both: none went to the wrong instance
                for client in (a, b):
                    fields = dict(line.split(":", 1) for line in client.call("INFO", "stats").decode().split("\r\n") if ":" in line)
                    self.assertGreater(int(fields["keyspace_hits"]), 500)
                    self.assertLessEqual(int(fields["keyspace_misses"]), 1)
        finally:
            first.stop()
            second.stop()

    # Replies wait only for the commands outstanding when the last ones left. One
    # connection that never stops sending always has commands outstanding, so if
    # replies waited for none to be, it would hear nothing until it stopped.
    def test_a_stream_on_one_connection_keeps_getting_replies(self):
        server = ServerProcess("--threads", "4", "--appendonly", "no")
        try:
            status, data, out = run_loadgen(server.port, "--rate", 20000, "--duration", 2, "--warmup", 0,
                                            "--connections", 1, "--set-ratio", 0)
        finally:
            server.stop()
        self.assertEqual(status, 0, out)
        self.assertLess(percentile(data["actual"], "p50")["value_ns"] / 1e9, 0.2, out)

    def test_prefill_only_writes_the_keys_and_stops(self):
        server = ServerProcess("--appendonly", "no")
        try:
            before = time.monotonic()
            status, data, out = run_loadgen(server.port, "--rate", 100, "--duration", 30, "--prefill-only")
            self.assertEqual((status, data, out), (0, None, ""))
            self.assertLess(time.monotonic() - before, 10, "nothing was measured")
            with test_server.Client(server.port) as client:
                self.assertEqual(client.call("DBSIZE"), 1000)
            before = time.monotonic_ns()
            status, data, out = run_loadgen(server.port, "--rate", 500, "--duration", 1, "--warmup", 1, "--no-prefill")
            self.assertEqual(status, 0, out)
            self.assertEqual(data["outcomes"]["wrong"], 0, "every key was there")
            # The start is on the clock Python's monotonic_ns reads: after the
            # warm-up, and almost a second before the end. The last request is
            # due 2 ms before the second is over, and the run ends with its reply.
            self.assertGreater(data["measured_from_ns"], before + 10**9)
            self.assertLess(data["measured_from_ns"], time.monotonic_ns() - 9 * 10**8)
        finally:
            server.stop()

    def test_bad_arguments(self):
        for args in (["--rate", "0"], ["--rate", "-5"], ["--rate", "100", "--connections", "1", "--threads", "2"],
                     ["--rate", "100", "--set-ratio", "2"], ["--nonsense", "1"],
                     ["--rate", "100", "--arrivals", "sometimes"], ["--rate", "100", "--dist", "zipf"],
                     ["--rate", "100", "--steps", "5:10/5:20"], ["--rate", "100", "--steps", "40:10"],
                     ["--rate", "100", "--shift-at", "3"], ["--rate", "100", "--shift-at", "3", "--shift-by", "5"],
                     ["--rate", "100", "--ports", "1,2", "--dist", "zipf:1"], ["--rate", "100", "--tag", "a}b"],
                     ["--class", "a:rate=1", "--class", "b:rate=1"], ["--class", "a:conns=1"],
                     ["--class", "a:rate=1,tag=x", "--class", "a:rate=1"], ["--class", "a:rate=1,colour=red"],
                     ["--rate", "100", "--deadline-us", "0"], ["--rate", "100", "--deadline-us", "-5"],
                     ["--rate", "100", "--ports", "1,2,3", "--connections", "2"],
                     ["--rate", "100", "--ports", "1,2", "--keyspace", "1"],
                     ["--rate", "100", "--no-prefill", "--prefill-only"]):
            done = subprocess.run([LOADGEN, *args], capture_output=True, text=True, timeout=10)
            self.assertEqual(done.returncode, 1, args)


if __name__ == "__main__":
    LOADGEN = sys.argv[1]
    test_server.SERVER_BINARY = sys.argv[2]
    unittest.main(argv=[sys.argv[0]], verbosity=2)
