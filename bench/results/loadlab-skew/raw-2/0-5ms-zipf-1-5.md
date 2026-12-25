# 0-5ms-zipf-1-5

How much of this traffic can each server take with 99% of requests within 0.5 ms?

## Answer

The target: 99% of all scheduled requests answered rightly within 500 µs of the moment they were due, and at most 0.1% errors.

| Engine | Every run passed at (req/s) | Fails at (req/s) | Notes |
| --- | ---: | ---: | --- |
| kosh-2 | 515,000 | 542,000 | fewer than 3 repeats at some rates: a first look, not a result |
| redis-2x | 593,000 | 627,000 | fewer than 3 repeats at some rates: a first look, not a result |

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
- **main**: 100% of the offered rate, poisson arrivals, 100,000 keys (Zipf 1.5), 64-byte values, 10% SET, 64 connections
- **kosh-2**: Kosh, 2 threads, on CPUs 3,6; the generator on CPUs 9,10,11,12,13,14,15
- **redis-2x**: Redis, 2 processes, on CPUs 3,6; the generator on CPUs 9,10,11,12,13,14,15

## Every rate

Percentiles come from the histograms of all repeats added together; in brackets, the lowest and highest single run. N/A means that at least one run couldn't state it.

### kosh-2

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 400,000 | 1 | 1 / 0 / 0 | 99.96% | 98% | – | 69.1 µs | 200 µs |
| 490,000 | 1 | 1 / 0 / 0 | 99.55% | 100% | – | 141 µs | 426 µs |
| 515,000 | 3 | 3 / 0 / 0 | 99.19% – 99.32% | 100% | – | 160 µs (157 µs – 162 µs) | 475 µs (465 µs – 481 µs) |
| 542,000 | 3 | 0 / 3 / 0 | 98.25% – 98.59% | 100% | server | 181 µs (180 µs – 182 µs) | 549 µs (537 µs – 561 µs) |
| 600,000 | 1 | 0 / 1 / 0 | 94.03% | 100% | server | 233 µs | 762 µs |

### redis-2x

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 450,000 | 1 | 1 / 0 / 0 | 99.93% | 100% | – | 140 µs | 342 µs |
| 561,000 | 1 | 1 / 0 / 0 | 99.61% | 100% | – | 189 µs | 457 µs |
| 593,000 | 3 | 3 / 0 / 0 | 99.05% – 99.43% | 100% | – | 202 µs (200 µs – 206 µs) | 487 µs (477 µs – 498 µs) |
| 627,000 | 3 | 0 / 3 / 0 | 98.02% – 98.34% | 100% | server | 219 µs (217 µs – 220 µs) | 528 µs (522 µs – 532 µs) |
| 700,000 | 1 | 0 / 1 / 0 | 92.81% | 100% | server | 253 µs | 614 µs |

## Who owned the traffic

| Engine | Offered req/s | Share of the commands, by the thread or process that owns the key |
| --- | ---: | --- |
| kosh-2 | 400,000 | 62.1% · 37.9% |
| kosh-2 | 490,000 | 62.1% · 37.9% |
| kosh-2 | 515,000 | 62.1% · 37.9% |
| kosh-2 | 542,000 | 62.1% · 37.9% |
| kosh-2 | 600,000 | 62.1% · 37.9% |
| redis-2x | 450,000 | 67.9% · 32.1% |
| redis-2x | 561,000 | 67.9% · 32.1% |
| redis-2x | 593,000 | 67.9% · 32.1% |
| redis-2x | 627,000 | 67.9% · 32.1% |
| redis-2x | 700,000 | 67.9% · 32.1% |

## Every run

| Run | Verdict | Good requests | Generator late (p99) | Server clock, MHz | Why |
| --- | --- | ---: | ---: | ---: | --- |
| round-1/001-redis-2x-700000-r1 | FAIL | 92.81% | 20.2 µs | 1,994 | 92.82% good |
| round-1/002-redis-2x-450000-r1 | PASS | 99.93% | 13.5 µs | 1,990 | – |
| round-1/003-kosh-2-600000-r1 | FAIL | 94.03% | 18 µs | 1,994 | 94.04% good |
| round-1/004-kosh-2-400000-r1 | PASS | 99.96% | 13 µs | 1,997 | – |
| round-2/001-kosh-2-490000-r1 | PASS | 99.55% | 15.2 µs | 1,995 | – |
| round-2/002-redis-2x-561000-r1 | PASS | 99.61% | 16.3 µs | 1,984 | – |
| round-3/001-redis-2x-627000-r1 | FAIL | 98.02% | 18.3 µs | 1,985 | 98.02% good |
| round-3/002-kosh-2-542000-r1 | FAIL | 98.25% | 16 µs | 1,998 | 98.26% good |
| round-4/001-redis-2x-593000-r1 | PASS | 99.30% | 17.8 µs | 1,990 | – |
| round-4/002-kosh-2-515000-r1 | PASS | 99.19% | 15.1 µs | 1,994 | – |
| round-5/001-redis-2x-593000-r1 | PASS | 99.05% | 17.3 µs | 1,990 | – |
| round-5/002-kosh-2-515000-r1 | PASS | 99.20% | 15.1 µs | 1,997 | – |
| round-5/003-kosh-2-542000-r1 | FAIL | 98.46% | 15.7 µs | 1,987 | 98.47% good |
| round-5/004-redis-2x-627000-r1 | FAIL | 98.34% | 18.3 µs | 1,996 | 98.35% good |
| round-6/001-redis-2x-593000-r1 | PASS | 99.43% | 17.2 µs | 1,990 | – |
| round-6/002-kosh-2-515000-r1 | PASS | 99.32% | 15.2 µs | 1,990 | – |
| round-6/003-redis-2x-627000-r1 | FAIL | 98.32% | 18.2 µs | 1,994 | 98.32% good |
| round-6/004-kosh-2-542000-r1 | FAIL | 98.59% | 15.7 µs | 1,987 | 98.59% good |

## Next

Rates that would tell more, as options for `run.py`:

- kosh-2: `--engines kosh-2 --rates 528000`
- redis-2x: `--engines redis-2x --rates 610000`

## Reproduce

```bash
python3 bench/loadlab/run.py round-1/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-2/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-3/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-4/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-5/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-6/manifest.json --out NEW_DIR
python3 bench/loadlab/analyze.py round-1 round-2 round-3 round-4 round-5 round-6
```

`analysis.json` has the exact command of every server and generator.
