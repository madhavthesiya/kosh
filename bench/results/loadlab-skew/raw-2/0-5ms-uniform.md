# 0-5ms-uniform

How much of this traffic can each server take with 99% of requests within 0.5 ms?

## Answer

The target: 99% of all scheduled requests answered rightly within 500 µs of the moment they were due, and at most 0.1% errors.

| Engine | Every run passed at (req/s) | Fails at (req/s) | Notes |
| --- | ---: | ---: | --- |
| kosh-2 | 466,000 | 490,000 | fewer than 3 repeats at some rates: a first look, not a result |
| redis-2x | 700,000 | 775,000 | fewer than 3 repeats at some rates: a first look, not a result; undecided: 737,000 |

The real limit is between the two rates. An inconclusive run counts for neither.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="capacity-dark.svg">
  <img alt="Share of good requests at each offered rate, for each engine. The same numbers are in the tables below." src="capacity-light.svg" width="100%">
</picture>

## Conditions

- Intel(R) Core(TM) Ultra 5 125H, kernel 7.0.0-30-generic, no virtual machine
- SMT off, turbo on, power profile performance
- commit `7612e38aa8f4`, c++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0, RelWithDebInfo
- kosh-server 4.0.0
- Redis server v=8.10.3 sha=00000000:1 malloc=jemalloc-5.3.0 bits=64 build=a8087b01bb47108e
- each run: a new server, every key written first, 3 s warm-up, 15 s measured
- **main**: 100% of the offered rate, poisson arrivals, 100,000 keys (uniform), 64-byte values, 10% SET, 64 connections
- **kosh-2**: Kosh, 2 threads, on CPUs 3,6; the generator on CPUs 9,10,11,12,13,14,15
- **redis-2x**: Redis, 2 processes, on CPUs 3,6; the generator on CPUs 9,10,11,12,13,14,15

## Every rate

Percentiles come from the histograms of all repeats added together; in brackets, the lowest and highest single run. N/A means that at least one run couldn't state it.

### kosh-2

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 400,000 | 1 | 1 / 0 / 0 | 99.95% | 99% | – | 86 µs | 254 µs |
| 443,000 | 1 | 1 / 0 / 0 | 99.79% | 100% | – | 125 µs | 371 µs |
| 466,000 | 3 | 3 / 0 / 0 | 99.39% – 99.63% | 100% | – | 144 µs (142 µs – 147 µs) | 436 µs (416 µs – 453 µs) |
| 490,000 | 3 | 0 / 3 / 0 | 98.75% – 98.87% | 100% | server | 169 µs (169 µs – 170 µs) | 516 µs (512 µs – 524 µs) |
| 600,000 | 1 | 0 / 1 / 0 | 88.46% | 100% | server | 272 µs | 930 µs |

### redis-2x

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 450,000 | 1 | 1 / 0 / 0 | 99.98% | 100% | – | 111 µs | 261 µs |
| 700,000 | 3 | 3 / 0 / 0 | 99.44% – 99.52% | 100% | – | 247 µs (246 µs – 248 µs) | 469 µs (467 µs – 471 µs) |
| 737,000 | 3 | 2 / 1 / 0 | 98.75% – 99.04% | 100% | server | 264 µs (264 µs – 266 µs) | 504 µs (500 µs – 512 µs) |
| 775,000 | 3 | 0 / 3 / 0 | 97.56% – 97.69% | 100% | server | 285 µs (283 µs – 285 µs) | 545 µs (541 µs – 545 µs) |
| 857,000 | 1 | 0 / 1 / 0 | 91.27% | 100% | server | 326 µs | 627 µs |
| 1,050,000 | 1 | 0 / 0 / 1 | 59.60% | 100% | unclear: server and generator both | 457 µs | 889 µs |

## Who owned the traffic

| Engine | Offered req/s | Share of the commands, by the thread or process that owns the key |
| --- | ---: | --- |
| kosh-2 | 400,000 | 49.9% · 50.1% |
| kosh-2 | 443,000 | 49.9% · 50.1% |
| kosh-2 | 466,000 | 49.9% · 50.1% |
| kosh-2 | 490,000 | 49.9% · 50.1% |
| kosh-2 | 600,000 | 49.9% · 50.1% |
| redis-2x | 450,000 | 50.0% · 50.0% |
| redis-2x | 700,000 | 50.0% · 50.0% |
| redis-2x | 737,000 | 50.0% · 50.0% |
| redis-2x | 775,000 | 50.0% · 50.0% |
| redis-2x | 857,000 | 50.0% · 50.0% |
| redis-2x | 1,050,000 | 50.0% · 50.0% |

## Every run

| Run | Verdict | Good requests | Generator late (p99) | Server clock, MHz | Why |
| --- | --- | ---: | ---: | ---: | --- |
| round-1/001-redis-2x-700000-r1 | PASS | 99.44% | 18.9 µs | 1,989 | – |
| round-1/002-redis-2x-450000-r1 | PASS | 99.98% | 12.9 µs | 1,995 | – |
| round-1/003-kosh-2-600000-r1 | FAIL | 88.46% | 15.9 µs | 1,989 | 88.47% good |
| round-1/004-kosh-2-400000-r1 | PASS | 99.95% | 12.2 µs | 1,996 | – |
| round-2/001-kosh-2-490000-r1 | FAIL | 98.75% | 13.6 µs | 1,990 | 98.76% good |
| round-2/002-redis-2x-1050000-r1 | INCONCLUSIVE | 59.60% | 51.2 µs | 1,992 | missed the target, but the generator was late itself |
| round-3/001-redis-2x-857000-r1 | FAIL | 91.27% | 26.9 µs | 1,990 | 91.27% good |
| round-3/002-kosh-2-443000-r1 | PASS | 99.79% | 12.8 µs | 1,985 | – |
| round-4/001-redis-2x-775000-r1 | FAIL | 97.69% | 21.5 µs | 1,997 | 97.70% good |
| round-4/002-kosh-2-466000-r1 | PASS | 99.63% | 13.1 µs | 1,980 | – |
| round-5/001-kosh-2-466000-r1 | PASS | 99.39% | 13.2 µs | 1,987 | – |
| round-5/002-redis-2x-737000-r1 | PASS | 99.01% | 20.1 µs | 1,998 | – |
| round-5/003-kosh-2-490000-r1 | FAIL | 98.87% | 13.3 µs | 1,986 | 98.87% good |
| round-6/001-redis-2x-737000-r1 | PASS | 99.04% | 20.1 µs | 1,990 | – |
| round-6/002-kosh-2-466000-r1 | PASS | 99.51% | 13.1 µs | 1,987 | – |
| round-6/003-redis-2x-775000-r1 | FAIL | 97.64% | 22.4 µs | 1,996 | 97.64% good |
| round-6/004-kosh-2-490000-r1 | FAIL | 98.85% | 13.8 µs | 1,980 | 98.86% good |
| round-7/001-redis-2x-775000-r1 | FAIL | 97.56% | 22.4 µs | 1,993 | 97.57% good |
| round-7/002-redis-2x-737000-r1 | FAIL | 98.75% | 20.4 µs | 1,995 | 98.76% good |
| round-8/001-redis-2x-700000-r1 | PASS | 99.47% | 18.8 µs | 1,990 | – |
| round-9/001-redis-2x-700000-r1 | PASS | 99.52% | 18.8 µs | 1,988 | – |

## Next

Rates that would tell more, as options for `run.py`:

- kosh-2: `--engines kosh-2 --rates 478000`
- redis-2x: `--engines redis-2x --rates 737000`

## Reproduce

```bash
python3 bench/loadlab/run.py round-1/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-2/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-3/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-4/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-5/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-6/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-7/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-8/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-9/manifest.json --out NEW_DIR
python3 bench/loadlab/analyze.py round-1 round-2 round-3 round-4 round-5 round-6 round-7 round-8 round-9
```

`analysis.json` has the exact command of every server and generator.
