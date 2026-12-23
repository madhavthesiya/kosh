# LoadLab

How much traffic can a server take while 99% of requests still finish within a deadline? `redis-benchmark` can't say: it waits for each reply before sending more, so a slow server gets less load. LoadLab sends requests on a schedule ([`kosh-loadgen`](../loadgen.cpp)), at rising rates, to Kosh and to Redis in the same way, and keeps the evidence for every run.

This directory has the runner. The analysis and the studies come next.

## Run a scenario

Linux only. Python 3.8+, standard library only.

```bash
cmake -B build && cmake --build build -j --target kosh-server kosh-loadgen
redis=$(bench/loadlab/get_engines.sh ~/loadlab-engines)      # Redis 8.10.3, checksum verified

python3 bench/loadlab/run.py bench/loadlab/scenarios/smoke.json --dry-run
python3 bench/loadlab/run.py bench/loadlab/scenarios/smoke.json --out ~/smoke --redis "$redis"
```

`smoke.json` only checks that everything works. It takes about half a minute, and its numbers mean nothing.

## What a scenario says

| Field | Meaning |
|---|---|
| `deadline_us` | A reply later than this, from the moment the request was due, isn't good |
| `rates`, `repeats` | Requests per second to try, and how often each. An engine can have its own `rates` |
| `seed` | Decides the requests, their times, and the order of the runs |
| `classes` | Kinds of traffic: keys, value size, share of SETs, Zipf skew, a hot set that moves. Each has its own connections and generator threads. A class takes a `share` of the offered rate or has a fixed `rate` |
| `engines` | `kosh` or `redis`, how many threads or processes, and the CPUs for the server and for the generator |

[`manifest.py`](manifest.py) lists every field. An unknown or impossible one is refused before anything starts.

## What a run leaves

```
OUT/manifest.json       the scenario with its defaults filled in, and the runs planned
OUT/environment.json    CPU, kernel, power settings, commit, checksums of the binaries
OUT/runs/<id>/
    status.json         ok, invalid, failed, interrupted, or still "running" if the runner was killed
    result.json         the load's outcomes and histograms, the server's counters before and after,
                        each server thread's CPU time once a second, the exact commands
    *.log, info-*.txt   what each program printed, and the full INFO replies
```

`result.json` has the same fields for every engine. The runner doesn't judge latency. It says whether a run is evidence at all:

- **invalid:** it finished, but keys were evicted, expired or missing, so the server did different work than planned.
- **failed:** a program didn't start, stopped by itself, or didn't finish in time.

Neither is deleted, and neither stops the runs after it.

## Decisions

- **A new server for every run.** Nothing carries over: not memory, not eviction state, not connections.
- **Shuffled order.** Each repeat runs every engine at every rate once, in its own order. A laptop that heats up then slows no engine or rate more than another.
- **Keys are written before the measurement,** by a separate `--prefill-only` run, so the counters and the CPU time hold only the load.
- **CPU time comes from `/proc`,** which works the same for Kosh and Redis and doesn't ask the server anything.
- **Every key must fit.** Kosh gives each thread an equal share of `--maxkeys`, and one thread may own all the keys, so the runner insists on room for all of them on every thread.
- **Nothing outlives the runner.** Ctrl-C and SIGTERM stop the generator, then the servers. If the runner itself is killed, the kernel kills its children.

Tests: [`tests/test_run.py`](tests/test_run.py), part of `ctest`. `tests/mutation/loadlab_runner_bugs.py` plants 18 bugs in the runner; all 18 are caught.
