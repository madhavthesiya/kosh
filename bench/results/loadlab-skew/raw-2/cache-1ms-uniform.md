# cache-1ms-uniform

How much of this traffic can each server take with 99% of requests within 1 ms?

## Answer

The target: 99% of all scheduled requests answered rightly within 1 ms of the moment they were due, and at most 0.1% errors.

| Engine | Every run passed at (req/s) | Fails at (req/s) | Notes |
| --- | ---: | ---: | --- |
| kosh-1 | 421,000 | 443,000 | fewer than 3 repeats at some rates: a first look, not a result |
| redis-1 | 380,000 | 407,000 | fewer than 3 repeats at some rates: a first look, not a result |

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
- **kosh-1**: Kosh, 1 thread, on CPUs 6; the generator on CPUs 9,10,11,12,13,14,15
- **redis-1**: Redis, on CPUs 6; the generator on CPUs 9,10,11,12,13,14,15

## Every rate

Percentiles come from the histograms of all repeats added together; in brackets, the lowest and highest single run. N/A means that at least one run couldn't state it.

### kosh-1

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 400,000 | 1 | 1 / 0 / 0 | 99.75% | 100% | – | 506 µs | 913 µs |
| 421,000 | 3 | 3 / 0 / 0 | 99.14% – 99.16% | 100% | – | 553 µs | 991 µs (987 µs – 991 µs) |
| 443,000 | 3 | 0 / 3 / 0 | 98.03% – 98.19% | 100% | server | 594 µs (590 µs – 598 µs) | 1.06 ms |
| 490,000 | 1 | 0 / 1 / 0 | 92.54% | 100% | server | 684 µs | 1.2 ms |
| 600,000 | 1 | 0 / 1 / 0 | 57.68% | 100% | server | 930 µs | 1.58 ms |

### redis-1

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 380,000 | 3 | 3 / 0 / 0 | 99.39% – 99.58% | 100% | – | 514 µs (512 µs – 514 µs) | 954 µs (950 µs – 963 µs) |
| 407,000 | 3 | 0 / 3 / 0 | 97.80% – 98.58% | 100% | server | 561 µs (557 µs – 573 µs) | 1.04 ms (1.02 ms – 1.06 ms) |
| 436,000 | 1 | 0 / 1 / 0 | 94.03% | 100% | server | 623 µs | 1.16 ms |
| 500,000 | 1 | 0 / 1 / 0 | 79.90% | 100% | server | 741 µs | 1.38 ms |

## Every run

| Run | Verdict | Good requests | Generator late (p99) | Server clock, MHz | Why |
| --- | --- | ---: | ---: | ---: | --- |
| round-1/001-redis-1-500000-r1 | FAIL | 79.90% | 11.1 µs | 1,980 | 79.90% good |
| round-1/002-redis-1-380000-r1 | PASS | 99.39% | 9.21 µs | 1,995 | – |
| round-1/003-kosh-1-600000-r1 | FAIL | 57.68% | 13 µs | 1,825 | 57.68% good |
| round-1/004-kosh-1-400000-r1 | PASS | 99.75% | 9.98 µs | 1,841 | – |
| round-2/001-kosh-1-490000-r1 | FAIL | 92.54% | 11.3 µs | 1,810 | 92.55% good |
| round-2/002-redis-1-436000-r1 | FAIL | 94.03% | 10.1 µs | 1,990 | 94.03% good |
| round-3/001-redis-1-407000-r1 | FAIL | 98.58% | 9.6 µs | 1,996 | 98.59% good |
| round-3/002-kosh-1-443000-r1 | FAIL | 98.03% | 10.6 µs | 1,810 | 98.03% good |
| round-4/001-redis-1-380000-r1 | PASS | 99.58% | 9.21 µs | 1,982 | – |
| round-4/002-kosh-1-421000-r1 | PASS | 99.15% | 10 µs | 1,817 | – |
| round-4/003-redis-1-407000-r1 | FAIL | 97.80% | 9.6 µs | 1,995 | 97.80% good |
| round-5/001-redis-1-380000-r1 | PASS | 99.53% | 9.02 µs | 1,986 | – |
| round-5/002-kosh-1-421000-r1 | PASS | 99.16% | 10.3 µs | 1,827 | – |
| round-5/003-kosh-1-443000-r1 | FAIL | 98.11% | 10.4 µs | 1,814 | 98.12% good |
| round-5/004-redis-1-407000-r1 | FAIL | 98.53% | 9.41 µs | 1,990 | 98.53% good |
| round-6/001-kosh-1-443000-r1 | FAIL | 98.19% | 10.6 µs | 1,800 | 98.20% good |
| round-6/002-kosh-1-421000-r1 | PASS | 99.14% | 10.1 µs | 1,823 | – |

## Next

Rates that would tell more, as options for `run.py`:

- kosh-1: `--engines kosh-1 --rates 432000`
- redis-1: `--engines redis-1 --rates 393000`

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
