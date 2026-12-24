# 1ms-uniform

How much traffic with these keys can each server take with 99% of requests within 1 ms?

## Answer

The target: 99% of all scheduled requests answered rightly within 1 ms of the moment they were due, and at most 0.1% errors.

| Engine | Every run passed at (req/s) | Fails at (req/s) | Notes |
| --- | ---: | ---: | --- |
| kosh-1 | 413,000 | 440,000 | fewer than 3 repeats at some rates: a first look, not a result |
| kosh-2 | 612,000 | 650,000 | fewer than 3 repeats at some rates: a first look, not a result |
| redis-1 | 387,000 | 413,000 | fewer than 3 repeats at some rates: a first look, not a result |
| redis-2x | 1,100,000 | not reached | fewer than 3 repeats at some rates: a first look, not a result; undecided: 1,160,000, 1,220,000, 1,500,000; nothing failed: the real limit is higher |

The real limit is between the two rates. An inconclusive run counts for neither.

## Conditions

- Intel(R) Core(TM) Ultra 5 125H, kernel 7.0.0-30-generic, no virtual machine
- SMT off, turbo on, power profile performance
- commit `76e6972817e6`, c++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0, RelWithDebInfo
- kosh-server 4.0.0
- Redis server v=8.10.3 sha=00000000:1 malloc=jemalloc-5.3.0 bits=64 build=86767355ace53275
- each run: a new server, every key written first, 3 s warm-up, 15 s measured
- **main**: 100% of the offered rate, poisson arrivals, 100,000 keys (uniform), 64-byte values, 10% SET, 64 connections
- **kosh-1**: Kosh, 1 thread, on CPUs 6; the generator on CPUs 9,10,11,12,13,14,15
- **kosh-2**: Kosh, 2 threads, on CPUs 3,6; the generator on CPUs 9,10,11,12,13,14,15
- **redis-1**: Redis, on CPUs 6; the generator on CPUs 9,10,11,12,13,14,15
- **redis-2x**: Redis, 2 processes, on CPUs 3,6; the generator on CPUs 9,10,11,12,13,14,15

## Every rate

Percentiles come from the histograms of all repeats added together; in brackets, the lowest and highest single run. N/A means that at least one run couldn't state it.

### kosh-1

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 300,000 | 1 | 1 / 0 / 0 | 99.98% | 100% | – | 309 µs | 573 µs |
| 387,000 | 1 | 1 / 0 / 0 | 99.89% | 100% | – | 479 µs | 868 µs |
| 413,000 | 3 | 3 / 0 / 0 | 99.40% – 99.57% | 100% | – | 537 µs (528 µs – 541 µs) | 958 µs (946 µs – 967 µs) |
| 440,000 | 3 | 0 / 3 / 0 | 98.26% – 98.63% | 100% | server | 590 µs (582 µs – 594 µs) | 1.04 ms (1.03 ms – 1.06 ms) |
| 500,000 | 1 | 0 / 1 / 0 | 90.75% | 100% | server | 700 µs | 1.21 ms |

### kosh-2

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 400,000 | 1 | 1 / 0 / 0 | 99.99% | 99% | – | 84.5 µs | 247 µs |
| 510,000 | 1 | 1 / 0 / 0 | 99.95% | 100% | – | 184 µs | 565 µs |
| 576,000 | 1 | 1 / 0 / 0 | 99.73% | 100% | – | 243 µs | 786 µs |
| 612,000 | 3 | 3 / 0 / 0 | 99.12% – 99.22% | 100% | – | 279 µs (276 µs – 283 µs) | 963 µs (950 µs – 975 µs) |
| 650,000 | 3 | 0 / 3 / 0 | 97.89% – 98.07% | 100% | server | 322 µs (322 µs – 324 µs) | 1.16 ms (1.15 ms – 1.18 ms) |

### redis-1

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 300,000 | 1 | 1 / 0 / 0 | 99.98% | 100% | – | 367 µs | 684 µs |
| 387,000 | 3 | 3 / 0 / 0 | 99.31% – 99.43% | 100% | – | 524 µs (522 µs – 528 µs) | 975 µs (967 µs – 979 µs) |
| 413,000 | 3 | 0 / 3 / 0 | 97.01% – 97.16% | 100% | server | 582 µs | 1.08 ms (1.08 ms – 1.09 ms) |
| 440,000 | 1 | 0 / 1 / 0 | 93.10% | 100% | server | 631 µs | 1.17 ms |
| 500,000 | 1 | 0 / 1 / 0 | 79.50% | 100% | server | 745 µs | 1.38 ms |

### redis-2x

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 600,000 | 1 | 1 / 0 / 0 | 99.99% | 100% | – | 197 µs | 389 µs |
| 1,000,000 | 1 | 1 / 0 / 0 | 99.84% | 100% | – | 408 µs | 807 µs |
| 1,100,000 | 3 | 3 / 0 / 0 | 99.29% – 99.35% | 100% | – | 494 µs (492 µs – 496 µs) | 971 µs (967 µs – 975 µs) |
| 1,160,000 | 3 | 0 / 0 / 3 | 97.33% – 97.88% | 100% | unclear: server and generator both | 557 µs (549 µs – 565 µs) | N/A |
| 1,220,000 | 1 | 0 / 0 / 1 | 84.97% | 100% | unclear: server and generator both | 688 µs | N/A |
| 1,500,000 | 1 | 0 / 0 / 1 | 0.00% | 100% | unclear: server and generator both | N/A | N/A |

## Who owned the traffic

| Engine | Offered req/s | Share of the commands, by the thread or process that owns the key |
| --- | ---: | --- |
| kosh-2 | 400,000 | 49.9% · 50.1% |
| kosh-2 | 510,000 | 49.9% · 50.1% |
| kosh-2 | 576,000 | 49.9% · 50.1% |
| kosh-2 | 612,000 | 49.9% · 50.1% |
| kosh-2 | 650,000 | 49.9% · 50.1% |
| redis-2x | 600,000 | 50.0% · 50.0% |
| redis-2x | 1,000,000 | 50.0% · 50.0% |
| redis-2x | 1,100,000 | 50.0% · 50.0% |
| redis-2x | 1,160,000 | 50.0% · 50.0% |
| redis-2x | 1,220,000 | 50.0% · 50.0% |
| redis-2x | 1,500,000 | 50.0% · 50.0% |

## Every run

| Run | Verdict | Good requests | Generator late (p99) | Server clock, MHz | Why |
| --- | --- | ---: | ---: | ---: | --- |
| round-1/001-redis-1-500000-r1 | FAIL | 79.50% | 10.8 µs | 1,990 | 79.50% good |
| round-1/002-redis-2x-1000000-r1 | PASS | 99.84% | 41.2 µs | 1,989 | – |
| round-1/003-kosh-1-300000-r1 | PASS | 99.98% | 8.77 µs | 1,892 | – |
| round-1/004-kosh-2-400000-r1 | PASS | 99.99% | 11.8 µs | 1,997 | – |
| round-1/005-redis-1-300000-r1 | PASS | 99.98% | 8.26 µs | 2,000 | – |
| round-1/006-redis-2x-600000-r1 | PASS | 99.99% | 15.8 µs | 1,992 | – |
| round-1/007-kosh-2-650000-r1 | FAIL | 97.89% | 17.5 µs | 1,969 | 97.90% good |
| round-1/008-kosh-1-500000-r1 | FAIL | 90.75% | 11.3 µs | 1,809 | 90.76% good |
| round-2/001-kosh-2-510000-r1 | PASS | 99.95% | 14.1 µs | 1,987 | – |
| round-2/002-kosh-1-387000-r1 | PASS | 99.89% | 9.66 µs | 1,849 | – |
| round-2/003-redis-1-387000-r1 | PASS | 99.31% | 9.34 µs | 2,000 | – |
| round-2/004-redis-2x-1500000-r1 | INCONCLUSIVE | 0.00% | 3.51 s | 1,991 | missed the target, but the generator was late itself |
| round-3/001-redis-2x-1220000-r1 | INCONCLUSIVE | 84.97% | 1.69 ms | 1,996 | missed the target, but the generator was late itself |
| round-3/002-kosh-1-440000-r1 | FAIL | 98.26% | 10.5 µs | 1,832 | 98.26% good |
| round-3/003-redis-1-440000-r1 | FAIL | 93.10% | 10.2 µs | 1,990 | 93.10% good |
| round-3/004-kosh-2-576000-r1 | PASS | 99.73% | 15.6 µs | 1,988 | – |
| round-4/001-redis-1-413000-r1 | FAIL | 97.16% | 9.73 µs | 1,999 | 97.17% good |
| round-4/002-kosh-2-612000-r1 | PASS | 99.17% | 16.8 µs | 1,988 | – |
| round-4/003-redis-2x-1100000-r1 | PASS | 99.35% | 75.3 µs | 1,989 | – |
| round-4/004-kosh-1-413000-r1 | PASS | 99.41% | 9.86 µs | 1,834 | – |
| round-5/001-redis-1-413000-r1 | FAIL | 97.01% | 9.66 µs | 1,992 | 97.02% good |
| round-5/002-kosh-1-440000-r1 | FAIL | 98.63% | 10.4 µs | 1,806 | 98.63% good |
| round-5/003-kosh-2-612000-r1 | PASS | 99.22% | 16.5 µs | 1,992 | – |
| round-5/004-kosh-1-413000-r1 | PASS | 99.57% | 10.2 µs | 1,818 | – |
| round-5/005-redis-1-387000-r1 | PASS | 99.43% | 9.34 µs | 2,000 | – |
| round-5/006-redis-2x-1160000-r1 | INCONCLUSIVE | 97.33% | 164 µs | 1,984 | missed the target, but the generator was late itself |
| round-5/007-kosh-2-650000-r1 | FAIL | 97.93% | 17 µs | 1,983 | 97.93% good |
| round-6/001-redis-1-387000-r1 | PASS | 99.33% | 9.28 µs | 2,000 | – |
| round-6/002-kosh-1-413000-r1 | PASS | 99.40% | 9.73 µs | 1,819 | – |
| round-6/003-redis-2x-1100000-r1 | PASS | 99.32% | 69.1 µs | 1,986 | – |
| round-6/004-redis-1-413000-r1 | FAIL | 97.11% | 9.54 µs | 1,995 | 97.11% good |
| round-6/005-redis-2x-1160000-r1 | INCONCLUSIVE | 97.44% | 146 µs | 1,997 | missed the target, but the generator was late itself |
| round-6/006-kosh-1-440000-r1 | FAIL | 98.50% | 10.2 µs | 1,842 | 98.50% good |
| round-6/007-kosh-2-612000-r1 | PASS | 99.12% | 16.6 µs | 1,991 | – |
| round-6/008-kosh-2-650000-r1 | FAIL | 98.07% | 17.7 µs | 1,982 | 98.07% good |
| round-7/001-redis-2x-1160000-r1 | INCONCLUSIVE | 97.88% | 103 µs | 1,987 | missed the target, but the generator was late itself |
| round-7/002-redis-2x-1100000-r1 | PASS | 99.29% | 75.8 µs | 1,990 | – |

## Next

Rates that would tell more, as options for `run.py`:

- kosh-1: `--engines kosh-1 --rates 426000`
- kosh-2: `--engines kosh-2 --rates 631000`
- redis-1: `--engines redis-1 --rates 400000`
- redis-2x: `--engines redis-2x --rates 1380000`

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
