# 1ms-zipf-2-0

How much traffic with these keys can each server take with 99% of requests within 1 ms?

## Answer

The target: 99% of all scheduled requests answered rightly within 1 ms of the moment they were due, and at most 0.1% errors.

| Engine | Every run passed at (req/s) | Fails at (req/s) | Notes |
| --- | ---: | ---: | --- |
| kosh-1 | 612,000 | 644,000 | fewer than 3 repeats at some rates: a first look, not a result |
| kosh-2 | 650,000 | 684,000 | fewer than 3 repeats at some rates: a first look, not a result |
| redis-1 | 413,000 | 440,000 | fewer than 3 repeats at some rates: a first look, not a result |
| redis-2x | 727,000 | not reached | fewer than 3 repeats at some rates: a first look, not a result; undecided: 775,000, 1,000,000; nothing failed: the real limit is higher |

The real limit is between the two rates. An inconclusive run counts for neither.

## Conditions

- Intel(R) Core(TM) Ultra 5 125H, kernel 7.0.0-30-generic, no virtual machine
- SMT off, turbo on, power profile performance
- commit `76e6972817e6`, c++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0, RelWithDebInfo
- kosh-server 4.0.0
- Redis server v=8.10.3 sha=00000000:1 malloc=jemalloc-5.3.0 bits=64 build=86767355ace53275
- each run: a new server, every key written first, 3 s warm-up, 15 s measured
- **main**: 100% of the offered rate, poisson arrivals, 100,000 keys (Zipf 2.0), 64-byte values, 10% SET, 64 connections
- **kosh-1**: Kosh, 1 thread, on CPUs 6; the generator on CPUs 9,10,11,12,13,14,15
- **kosh-2**: Kosh, 2 threads, on CPUs 3,6; the generator on CPUs 9,10,11,12,13,14,15
- **redis-1**: Redis, on CPUs 6; the generator on CPUs 9,10,11,12,13,14,15
- **redis-2x**: Redis, 2 processes, on CPUs 3,6; the generator on CPUs 9,10,11,12,13,14,15

## Every rate

Percentiles come from the histograms of all repeats added together; in brackets, the lowest and highest single run. N/A means that at least one run couldn't state it.

### kosh-1

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 300,000 | 1 | 1 / 0 / 0 | 99.99% | 100% | – | 218 µs | 410 µs |
| 500,000 | 1 | 1 / 0 / 0 | 99.97% | 100% | – | 442 µs | 786 µs |
| 612,000 | 3 | 3 / 0 / 0 | 99.34% – 99.46% | 100% | – | 561 µs (557 µs – 565 µs) | 963 µs (950 µs – 967 µs) |
| 644,000 | 3 | 1 / 2 / 0 | 98.81% – 99.01% | 100% | server | 598 µs (594 µs – 602 µs) | 1.01 ms (999 µs – 1.02 ms) |
| 677,000 | 2 | 0 / 2 / 0 | 98.33% – 98.38% | 100% | server | 623 µs | 1.04 ms |
| 750,000 | 1 | 0 / 1 / 0 | 90.68% | 100% | server | 709 µs | 1.18 ms |

### kosh-2

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 400,000 | 1 | 1 / 0 / 0 | 99.99% | 99% | – | 71.7 µs | 203 µs |
| 650,000 | 3 | 3 / 0 / 0 | 99.45% – 99.57% | 100% | – | 270 µs (268 µs – 274 µs) | 872 µs (856 µs – 893 µs) |
| 684,000 | 3 | 0 / 3 / 0 | 98.78% – 98.96% | 100% | server | 301 µs (301 µs – 303 µs) | 1.02 ms (1.01 ms – 1.04 ms) |
| 719,000 | 1 | 0 / 1 / 0 | 97.56% | 100% | server | 342 µs | 1.21 ms |
| 796,000 | 1 | 0 / 1 / 0 | 92.30% | 100% | server | 426 µs | 1.66 ms |
| 975,000 | 1 | 0 / 1 / 0 | 65.78% | 100% | server | 762 µs | 3.38 ms |

### redis-1

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 300,000 | 1 | 1 / 0 / 0 | 99.97% | 100% | – | 328 µs | 614 µs |
| 387,000 | 1 | 1 / 0 / 0 | 99.87% | 100% | – | 479 µs | 881 µs |
| 413,000 | 3 | 3 / 0 / 0 | 99.50% | 100% | – | 518 µs (516 µs – 518 µs) | 958 µs |
| 440,000 | 3 | 0 / 3 / 0 | 97.88% – 98.31% | 100% | server | 565 µs (561 µs – 569 µs) | 1.05 ms (1.04 ms – 1.06 ms) |
| 500,000 | 1 | 0 / 1 / 0 | 88.12% | 100% | server | 676 µs | 1.25 ms |

### redis-2x

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 600,000 | 1 | 1 / 0 / 0 | 99.95% | 100% | – | 287 µs | 647 µs |
| 682,000 | 1 | 1 / 0 / 0 | 99.85% | 100% | – | 348 µs | 799 µs |
| 727,000 | 3 | 3 / 0 / 0 | 99.60% – 99.70% | 100% | – | 397 µs (393 µs – 401 µs) | N/A |
| 775,000 | 3 | 0 / 0 / 3 | 94.48% – 98.63% | 100% | unclear: server and generator both | 483 µs (463 µs – 514 µs) | N/A |
| 1,000,000 | 1 | 0 / 0 / 1 | 21.67% | 100% | unclear: server and generator both | N/A | N/A |

## Who owned the traffic

| Engine | Offered req/s | Share of the commands, by the thread or process that owns the key |
| --- | ---: | --- |
| kosh-2 | 400,000 | 74.4% · 25.6% |
| kosh-2 | 650,000 | 74.4% · 25.6% |
| kosh-2 | 684,000 | 74.4% · 25.6% |
| kosh-2 | 719,000 | 74.4% · 25.6% |
| kosh-2 | 796,000 | 74.4% · 25.6% |
| kosh-2 | 975,000 | 74.4% · 25.6% |
| redis-2x | 600,000 | 78.3% · 21.7% |
| redis-2x | 682,000 | 78.3% · 21.7% |
| redis-2x | 727,000 | 78.3% · 21.7% |
| redis-2x | 775,000 | 78.3% · 21.7% |
| redis-2x | 1,000,000 | 78.3% · 21.7% |

## Every run

| Run | Verdict | Good requests | Generator late (p99) | Server clock, MHz | Why |
| --- | --- | ---: | ---: | ---: | --- |
| round-1/001-redis-1-500000-r1 | FAIL | 88.12% | 11.8 µs | 1,990 | 88.12% good |
| round-1/002-redis-2x-1000000-r1 | INCONCLUSIVE | 21.67% | 3.98 s | 1,981 | missed the target, but the generator was late itself |
| round-1/003-kosh-1-300000-r1 | PASS | 99.99% | 9.02 µs | 1,996 | – |
| round-1/004-kosh-2-400000-r1 | PASS | 99.99% | 12.7 µs | 1,988 | – |
| round-1/005-redis-1-300000-r1 | PASS | 99.97% | 8.57 µs | 1,990 | – |
| round-1/006-redis-2x-600000-r1 | PASS | 99.95% | 33 µs | 1,988 | – |
| round-1/007-kosh-2-650000-r1 | PASS | 99.45% | 18.8 µs | 1,985 | – |
| round-1/008-kosh-1-500000-r1 | PASS | 99.97% | 12.6 µs | 1,978 | – |
| round-2/001-kosh-2-975000-r1 | FAIL | 65.78% | 42.8 µs | 1,977 | 65.79% good |
| round-2/002-kosh-1-750000-r1 | FAIL | 90.68% | 19.5 µs | 1,990 | 90.69% good |
| round-2/003-redis-1-387000-r1 | PASS | 99.87% | 9.86 µs | 1,990 | – |
| round-2/004-redis-2x-775000-r1 | INCONCLUSIVE | 98.05% | 317 µs | 1,989 | missed the target, but the generator was late itself |
| round-3/001-redis-2x-682000-r1 | PASS | 99.85% | 54.3 µs | 1,990 | – |
| round-3/002-kosh-1-612000-r1 | PASS | 99.46% | 14.8 µs | 1,990 | – |
| round-3/003-redis-1-440000-r1 | FAIL | 97.89% | 10.5 µs | 2,000 | 97.89% good |
| round-3/004-kosh-2-796000-r1 | FAIL | 92.30% | 26.4 µs | 1,986 | 92.30% good |
| round-4/001-redis-1-413000-r1 | PASS | 99.50% | 10.2 µs | 1,989 | – |
| round-4/002-kosh-2-719000-r1 | FAIL | 97.56% | 21.5 µs | 1,985 | 97.56% good |
| round-4/003-redis-2x-727000-r1 | PASS | 99.70% | 97.8 µs | 1,996 | – |
| round-4/004-kosh-1-677000-r1 | FAIL | 98.38% | 16.8 µs | 1,986 | 98.39% good |
| round-5/001-redis-2x-727000-r1 | PASS | 99.64% | 112 µs | 1,991 | – |
| round-5/002-kosh-2-684000-r1 | FAIL | 98.87% | 20.1 µs | 2,000 | 98.88% good |
| round-5/003-redis-1-413000-r1 | PASS | 99.50% | 9.92 µs | 1,980 | – |
| round-5/004-kosh-1-644000-r1 | PASS | 99.01% | 15.4 µs | 1,990 | – |
| round-5/005-redis-2x-775000-r1 | INCONCLUSIVE | 98.63% | 194 µs | 1,988 | missed the target, but the generator was late itself |
| round-5/006-redis-1-440000-r1 | FAIL | 97.88% | 10.5 µs | 1,995 | 97.88% good |
| round-6/001-redis-1-413000-r1 | PASS | 99.50% | 10.2 µs | 1,990 | – |
| round-6/002-kosh-1-644000-r1 | FAIL | 98.81% | 15.4 µs | 1,990 | 98.82% good |
| round-6/003-redis-2x-727000-r1 | PASS | 99.60% | 102 µs | 1,996 | – |
| round-6/004-redis-1-440000-r1 | FAIL | 98.31% | 10.6 µs | 1,998 | 98.31% good |
| round-6/005-redis-2x-775000-r1 | INCONCLUSIVE | 94.48% | 991 µs | 1,982 | missed the target, but the generator was late itself |
| round-6/006-kosh-1-677000-r1 | FAIL | 98.33% | 16.9 µs | 1,997 | 98.34% good |
| round-6/007-kosh-2-650000-r1 | PASS | 99.54% | 18.9 µs | 1,991 | – |
| round-6/008-kosh-2-684000-r1 | FAIL | 98.78% | 21.1 µs | 1,992 | 98.79% good |
| round-7/001-kosh-2-684000-r1 | FAIL | 98.96% | 19.8 µs | 1,982 | 98.96% good |
| round-7/002-kosh-1-612000-r1 | PASS | 99.37% | 14.6 µs | 1,988 | – |
| round-7/003-kosh-2-650000-r1 | PASS | 99.57% | 18.7 µs | 1,988 | – |
| round-7/004-kosh-1-644000-r1 | FAIL | 98.97% | 15.9 µs | 1,990 | 98.98% good |
| round-8/001-kosh-1-612000-r1 | PASS | 99.34% | 15.4 µs | 1,995 | – |

## Next

Rates that would tell more, as options for `run.py`:

- kosh-1: `--engines kosh-1 --rates 628000`
- kosh-2: `--engines kosh-2 --rates 667000`
- redis-1: `--engines redis-1 --rates 426000`
- redis-2x: `--engines redis-2x --rates 909000`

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
python3 bench/loadlab/analyze.py round-1 round-2 round-3 round-4 round-5 round-6 round-7 round-8
```

`analysis.json` has the exact command of every server and generator.
