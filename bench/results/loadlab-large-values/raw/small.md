# small

How many small requests alone can each server take with 99% within 1 ms?

## Answer

The target: 99% of all scheduled requests answered rightly within 1 ms of the moment they were due, and at most 0.1% errors.

| Engine | Every run passed at (req/s) | Fails at (req/s) | Notes |
| --- | ---: | ---: | --- |
| kosh-1 | 440,000 | 469,000 | fewer than 3 repeats at some rates: a first look, not a result |
| kosh-2 | 612,000 | 650,000 | fewer than 3 repeats at some rates: a first look, not a result |
| redis-1 | 363,000 | 387,000 | fewer than 3 repeats at some rates: a first look, not a result |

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
- **small**: 100% of the offered rate, poisson arrivals, 100,000 keys (uniform), 64-byte values, 10% SET, 64 connections
- **kosh-1**: Kosh, 1 thread, on CPUs 6; the generator on CPUs 9,10,11,12,13,14,15
- **kosh-2**: Kosh, 2 threads, on CPUs 3,6; the generator on CPUs 9,10,11,12,13,14,15
- **redis-1**: Redis, on CPUs 6; the generator on CPUs 9,10,11,12,13,14,15

## Every rate

Percentiles come from the histograms of all repeats added together; in brackets, the lowest and highest single run. N/A means that at least one run couldn't state it.

### kosh-1

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 300,000 | 1 | 1 / 0 / 0 | 99.99% | 100% | – | 307 µs | 573 µs |
| 387,000 | 1 | 1 / 0 / 0 | 99.82% | 100% | – | 434 µs | 840 µs |
| 440,000 | 3 | 3 / 0 / 0 | 99.19% – 99.31% | 100% | – | 504 µs (500 µs – 506 µs) | 975 µs (967 µs – 979 µs) |
| 469,000 | 3 | 0 / 3 / 0 | 97.65% – 98.30% | 100% | server | 557 µs (549 µs – 561 µs) | 1.07 ms (1.06 ms – 1.09 ms) |
| 500,000 | 1 | 0 / 1 / 0 | 95.77% | 100% | server | 598 µs | 1.16 ms |

### kosh-2

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 400,000 | 1 | 1 / 0 / 0 | 99.94% | 100% | – | 120 µs | 340 µs |
| 510,000 | 1 | 1 / 0 / 0 | 99.92% | 100% | – | 228 µs | 549 µs |
| 576,000 | 1 | 1 / 0 / 0 | 99.77% | 100% | – | 311 µs | 762 µs |
| 612,000 | 3 | 3 / 0 / 0 | 99.41% – 99.59% | 100% | – | 358 µs (352 µs – 369 µs) | 885 µs (856 µs – 909 µs) |
| 650,000 | 3 | 1 / 2 / 0 | 98.79% – 99.13% | 100% | server | 401 µs (395 µs – 410 µs) | 1.01 ms (979 µs – 1.04 ms) |

### redis-1

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 300,000 | 1 | 1 / 0 / 0 | 99.95% | 100% | – | 373 µs | 700 µs |
| 341,000 | 1 | 1 / 0 / 0 | 99.90% | 100% | – | 446 µs | 831 µs |
| 363,000 | 3 | 3 / 0 / 0 | 99.41% – 99.67% | 100% | – | 494 µs (487 µs – 502 µs) | 934 µs (913 µs – 958 µs) |
| 387,000 | 3 | 1 / 2 / 0 | 98.41% – 99.18% | 100% | server | 541 µs (532 µs – 549 µs) | 1.01 ms (987 µs – 1.04 ms) |
| 500,000 | 1 | 0 / 1 / 0 | 75.01% | 100% | server | 778 µs | 1.54 ms |

## Who owned the traffic

| Engine | Offered req/s | Share of the commands, by the thread or process that owns the key |
| --- | ---: | --- |
| kosh-2 | 400,000 | 100.0% · 0.0% |
| kosh-2 | 510,000 | 100.0% · 0.0% |
| kosh-2 | 576,000 | 100.0% · 0.0% |
| kosh-2 | 612,000 | 100.0% · 0.0% |
| kosh-2 | 650,000 | 100.0% · 0.0% |

## Every run

| Run | Verdict | Good requests | Generator late (p99) | Server clock, MHz | Why |
| --- | --- | ---: | ---: | ---: | --- |
| round-1/001-redis-1-500000-r1 | FAIL | 75.01% | 18.6 µs | 1,990 | 75.02% good |
| round-1/002-kosh-1-500000-r1 | FAIL | 95.77% | 20.2 µs | 1,900 | 95.78% good |
| round-1/003-kosh-2-400000-r1 | PASS | 99.94% | 20.4 µs | 1,963 | – |
| round-1/004-redis-1-300000-r1 | PASS | 99.95% | 11.3 µs | 1,986 | – |
| round-1/005-kosh-2-650000-r1 | FAIL | 98.79% | 68.1 µs | 1,961 | 98.79% good |
| round-1/006-kosh-1-300000-r1 | PASS | 99.99% | 11.9 µs | 1,905 | – |
| round-2/001-redis-1-387000-r1 | FAIL | 98.92% | 13.6 µs | 1,999 | 98.93% good |
| round-2/002-kosh-1-387000-r1 | PASS | 99.82% | 14.7 µs | 1,939 | – |
| round-2/003-kosh-2-510000-r1 | PASS | 99.92% | 28.5 µs | 1,982 | – |
| round-3/001-kosh-2-576000-r1 | PASS | 99.77% | 37.9 µs | 1,976 | – |
| round-3/002-redis-1-341000-r1 | PASS | 99.90% | 12.5 µs | 1,990 | – |
| round-3/003-kosh-1-440000-r1 | PASS | 99.19% | 17.7 µs | 1,914 | – |
| round-4/001-kosh-2-612000-r1 | PASS | 99.41% | 47.6 µs | 1,961 | – |
| round-4/002-kosh-1-469000-r1 | FAIL | 97.65% | 18.6 µs | 1,922 | 97.65% good |
| round-4/003-redis-1-363000-r1 | PASS | 99.67% | 12.8 µs | 1,988 | – |
| round-5/001-redis-1-363000-r1 | PASS | 99.61% | 12.9 µs | 1,989 | – |
| round-5/002-kosh-1-469000-r1 | FAIL | 98.30% | 18.2 µs | 1,931 | 98.30% good |
| round-5/003-kosh-2-612000-r1 | PASS | 99.52% | 48.1 µs | 1,966 | – |
| round-5/004-kosh-1-440000-r1 | PASS | 99.31% | 16.9 µs | 1,922 | – |
| round-5/005-redis-1-387000-r1 | PASS | 99.18% | 13.2 µs | 1,946 | – |
| round-5/006-kosh-2-650000-r1 | PASS | 99.13% | 68.1 µs | 1,953 | – |
| round-6/001-kosh-2-650000-r1 | FAIL | 98.91% | 75.8 µs | 1,954 | 98.92% good |
| round-6/002-redis-1-363000-r1 | PASS | 99.41% | 13.1 µs | 1,998 | – |
| round-6/003-kosh-1-440000-r1 | PASS | 99.25% | 17.2 µs | 1,928 | – |
| round-6/004-kosh-2-612000-r1 | PASS | 99.59% | 46.1 µs | 1,964 | – |
| round-6/005-kosh-1-469000-r1 | FAIL | 98.09% | 17.8 µs | 1,944 | 98.09% good |
| round-6/006-redis-1-387000-r1 | FAIL | 98.41% | 14 µs | 1,999 | 98.42% good |

## Next

Rates that would tell more, as options for `run.py`:

- kosh-1: `--engines kosh-1 --rates 454000`
- kosh-2: `--engines kosh-2 --rates 631000`
- redis-1: `--engines redis-1 --rates 375000`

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
