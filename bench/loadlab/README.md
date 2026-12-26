# LoadLab

How much traffic can a server take while 99% of requests still finish within a deadline? `redis-benchmark` can't say: it waits for each reply before sending more, so a slow server gets less load. LoadLab sends requests on a schedule ([`kosh-loadgen`](../loadgen.cpp)), at rising rates, to Kosh and to Redis in the same way, and keeps the evidence for every run. What it found, and its limits: [docs/LOADLAB.md](../../docs/LOADLAB.md).

| Program | What it does |
|---|---|
| `run.py` | Makes the runs of a scenario and keeps the evidence |
| `analyze.py` | Turns runs into verdicts, capacity bounds and a report |
| `search.py` | Finds the capacity by itself: runs, analyses, and chooses the next rates |
| `calibrate.py` | Before a study: is this machine steady today, and how many server threads can the generator load? |
| `skew.py` | A study: what do hot keys do to the capacity? It has its hypotheses at the top, from before its first run |
| `large.py` | A study: what do a few large values do to the small requests next to them? Its hypotheses are at the top too |
| `native.py` | The project's two published speed benchmarks again, on native Linux and at a fixed clock |
| `sitting.sh` | Runs one or several studies on an Ubuntu live USB, from an empty system to one file with the results |

## Run a scenario

Linux only. Python 3.8+, standard library only.

```bash
cmake -B build && cmake --build build -j --target kosh-server kosh-loadgen
redis=$(bench/loadlab/get_engines.sh ~/loadlab-engines)      # Redis 8.10.3, checksum verified

python3 bench/loadlab/run.py bench/loadlab/scenarios/smoke.json --dry-run
python3 bench/loadlab/run.py bench/loadlab/scenarios/smoke.json --out ~/smoke --redis "$redis"
python3 bench/loadlab/analyze.py ~/smoke                     # writes ~/smoke/report.md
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

## How runs become an answer

The target was fixed before any run: at least 99% of all scheduled requests answered rightly within the deadline, and at most 0.1% wrong, refused or lost. A request that was never sent or never answered counts against it.

| Verdict | When |
|---|---|
| PASS | The target was met, and the offered rate was really sent |
| FAIL | It was missed, and the generator was on time: at most 1/10 of the deadline late at its 99th percentile |
| INCONCLUSIVE | It was missed while the generator was late, or the run isn't evidence |

A late generator can only make a server look worse, because latency counts from the moment a request was due. So a pass stands even then, and a failure doesn't.

**Capacity is two numbers, never one:** the highest rate at which every repeat passed, and the lowest at which at least two of three failed. The limit is somewhere between them, and the report suggests the next rate to try. `analyze.py FIRST SECOND` adds those runs to the first ones, if programs, machine and scenario are the same.

`search.py SCENARIO --out DIR` does that by itself. It runs the scenario's rates once, then the middle between the highest pass and the first rate above it that didn't pass, until the two are within 10%. Then it repeats both. All engines take part in every round, so none is measured only on a cool or a hot machine.

"The offered rate was really sent" allows 1%, or 3 standard deviations where random arrivals make that more. In 3 s at 50 requests/s, chance alone gives 150 ± 12 requests.

## Decisions

- **A new server for every run.** Nothing carries over: not memory, not eviction state, not connections.
- **Shuffled order.** Each repeat runs every engine at every rate once, in its own order. A laptop that heats up then slows no engine or rate more than another.
- **Keys are written before the measurement,** by a separate `--prefill-only` run, so the counters and the CPU time hold only the load.
- **CPU time comes from `/proc`,** which works the same for Kosh and Redis and doesn't ask the server anything.
- **Every key must fit.** Kosh gives each thread an equal share of `--maxkeys`, and one thread may own all the keys, so the runner insists on room for all of them on every thread.
- **Nothing outlives the runner.** Ctrl-C and SIGTERM stop the generator, then the servers. If the runner itself is killed, the kernel kills its children.

- **p99s are never averaged.** The report adds up the histograms of the repeats and shows the lowest and highest single run next to the result.
- **N/A stays N/A.** If the generator couldn't state a percentile for one of the repeats, the report has none for that rate.
- **A fixed clock.** A laptop's first seconds are more than twice as fast as what it can keep up, and how long they last depends on the run before. `calibrate.py` finds a clock that server and generator hold under full load, fixes every core to it, and names every later run whose cores ran at another speed.
- **A bad day gives no results.** `calibrate.py` stops before measuring any capacity if the machine freezes, or if five identical runs have p99s more than 10% apart.
- **The generator must be shown not to matter.** The studies use the most server threads for which 6 generator threads and 3 find the same limit.

Tests: [`tests/`](tests), part of `ctest`. `tests/mutation/loadlab_runner_bugs.py` plants 21 bugs in the runner and `loadlab_analyzer_bugs.py` 73 in the analysis, the search, the calibration and the hot-key study; all are caught.
