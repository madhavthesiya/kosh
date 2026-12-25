# cache-1ms-zipf-2-0

How much of this traffic can each server take with 99% of requests within 1 ms?

## Answer

The target: 99% of all scheduled requests answered rightly within 1 ms of the moment they were due, and at most 0.1% errors.

| Engine | Every run passed at (req/s) | Fails at (req/s) | Notes |
| --- | ---: | ---: | --- |
| kosh-1 | 631,000 | 664,000 | fewer than 3 repeats at some rates: a first look, not a result |
| redis-1 | 407,000 | 436,000 | fewer than 3 repeats at some rates: a first look, not a result |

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
- **main**: 100% of the offered rate, poisson arrivals, 100,000 keys (Zipf 2.0), 64-byte values, 10% SET, 64 connections
- **kosh-1**: Kosh, 1 thread, on CPUs 6; the generator on CPUs 9,10,11,12,13,14,15
- **redis-1**: Redis, on CPUs 6; the generator on CPUs 9,10,11,12,13,14,15

## Every rate

Percentiles come from the histograms of all repeats added together; in brackets, the lowest and highest single run. N/A means that at least one run couldn't state it.

### kosh-1

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 400,000 | 1 | 1 / 0 / 0 | 99.98% | 100% | – | 346 µs | 631 µs |
| 600,000 | 1 | 1 / 0 / 0 | 99.38% | 100% | – | 561 µs | 958 µs |
| 631,000 | 3 | 3 / 0 / 0 | 99.13% – 99.31% | 100% | – | 578 µs (578 µs – 586 µs) | 975 µs (967 µs – 987 µs) |
| 664,000 | 3 | 0 / 3 / 0 | 98.66% – 98.82% | 100% | server | 610 µs (610 µs – 614 µs) | 1.02 ms (1.02 ms – 1.03 ms) |
| 735,000 | 1 | 0 / 1 / 0 | 93.46% | 100% | server | 688 µs | 1.14 ms |
| 900,000 | 1 | 0 / 1 / 0 | 61.52% | 100% | server | 901 µs | 1.5 ms |

### redis-1

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 380,000 | 1 | 1 / 0 / 0 | 99.90% | 100% | – | 469 µs | 864 µs |
| 407,000 | 3 | 3 / 0 / 0 | 99.66% – 99.80% | 100% | – | 502 µs (494 µs – 508 µs) | 926 µs (909 µs – 938 µs) |
| 436,000 | 3 | 0 / 3 / 0 | 97.96% – 98.44% | 100% | server | 565 µs (557 µs – 569 µs) | 1.04 ms (1.03 ms – 1.05 ms) |
| 500,000 | 1 | 0 / 1 / 0 | 89.02% | 100% | server | 664 µs | 1.25 ms |

## Every run

| Run | Verdict | Good requests | Generator late (p99) | Server clock, MHz | Why |
| --- | --- | ---: | ---: | ---: | --- |
| round-1/001-redis-1-500000-r1 | FAIL | 89.02% | 11.7 µs | 1,989 | 89.03% good |
| round-1/002-redis-1-380000-r1 | PASS | 99.90% | 9.47 µs | 1,989 | – |
| round-1/003-kosh-1-600000-r1 | PASS | 99.38% | 14.6 µs | 2,000 | – |
| round-1/004-kosh-1-400000-r1 | PASS | 99.98% | 10.6 µs | 1,990 | – |
| round-2/001-kosh-1-900000-r1 | FAIL | 61.52% | 27.3 µs | 1,989 | 61.53% good |
| round-2/002-redis-1-436000-r1 | FAIL | 98.12% | 10.4 µs | 1,982 | 98.13% good |
| round-3/001-redis-1-407000-r1 | PASS | 99.71% | 9.79 µs | 1,990 | – |
| round-3/002-kosh-1-735000-r1 | FAIL | 93.46% | 18.2 µs | 1,990 | 93.47% good |
| round-4/001-redis-1-407000-r1 | PASS | 99.80% | 10.2 µs | 1,990 | – |
| round-4/002-kosh-1-664000-r1 | FAIL | 98.82% | 16.1 µs | 1,990 | 98.83% good |
| round-4/003-redis-1-436000-r1 | FAIL | 98.44% | 10.4 µs | 1,999 | 98.45% good |
| round-5/001-kosh-1-631000-r1 | PASS | 99.31% | 15 µs | 1,990 | – |
| round-5/002-redis-1-436000-r1 | FAIL | 97.96% | 10.1 µs | 1,992 | 97.97% good |
| round-5/003-redis-1-407000-r1 | PASS | 99.66% | 9.79 µs | 1,990 | – |
| round-6/001-kosh-1-664000-r1 | FAIL | 98.81% | 16.1 µs | 1,980 | 98.81% good |
| round-6/002-kosh-1-631000-r1 | PASS | 99.27% | 15 µs | 1,990 | – |
| round-7/001-kosh-1-664000-r1 | FAIL | 98.66% | 16.1 µs | 1,985 | 98.67% good |
| round-7/002-kosh-1-631000-r1 | PASS | 99.13% | 15.4 µs | 1,990 | – |

## Next

Rates that would tell more, as options for `run.py`:

- kosh-1: `--engines kosh-1 --rates 647000`
- redis-1: `--engines redis-1 --rates 421000`

## Reproduce

```bash
python3 bench/loadlab/run.py round-1/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-2/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-3/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-4/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-5/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-6/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-7/manifest.json --out NEW_DIR
python3 bench/loadlab/analyze.py round-1 round-2 round-3 round-4 round-5 round-6 round-7
```

`analysis.json` has the exact command of every server and generator.
