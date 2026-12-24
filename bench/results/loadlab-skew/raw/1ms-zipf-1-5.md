# 1ms-zipf-1-5

How much traffic with these keys can each server take with 99% of requests within 1 ms?

## Answer

The target: 99% of all scheduled requests answered rightly within 1 ms of the moment they were due, and at most 0.1% errors.

| Engine | Every run passed at (req/s) | Fails at (req/s) | Notes |
| --- | ---: | ---: | --- |
| kosh-1 | 612,000 | 644,000 | fewer than 3 repeats at some rates: a first look, not a result |
| kosh-2 | 650,000 | 684,000 | fewer than 3 repeats at some rates: a first look, not a result |
| redis-1 | 387,000 | 440,000 | fewer than 3 repeats at some rates: a first look, not a result; undecided: 413,000 |
| redis-2x | 826,000 | not reached | fewer than 3 repeats at some rates: a first look, not a result; undecided: 880,000, 1,000,000; nothing failed: the real limit is higher |

The real limit is between the two rates. An inconclusive run counts for neither.

## Conditions

- Intel(R) Core(TM) Ultra 5 125H, kernel 7.0.0-30-generic, no virtual machine
- SMT off, turbo on, power profile performance
- commit `76e6972817e6`, c++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0, RelWithDebInfo
- kosh-server 4.0.0
- Redis server v=8.10.3 sha=00000000:1 malloc=jemalloc-5.3.0 bits=64 build=86767355ace53275
- each run: a new server, every key written first, 3 s warm-up, 15 s measured
- **main**: 100% of the offered rate, poisson arrivals, 100,000 keys (Zipf 1.5), 64-byte values, 10% SET, 64 connections
- **kosh-1**: Kosh, 1 thread, on CPUs 6; the generator on CPUs 9,10,11,12,13,14,15
- **kosh-2**: Kosh, 2 threads, on CPUs 3,6; the generator on CPUs 9,10,11,12,13,14,15
- **redis-1**: Redis, on CPUs 6; the generator on CPUs 9,10,11,12,13,14,15
- **redis-2x**: Redis, 2 processes, on CPUs 3,6; the generator on CPUs 9,10,11,12,13,14,15

## Every rate

Percentiles come from the histograms of all repeats added together; in brackets, the lowest and highest single run. N/A means that at least one run couldn't state it.

### kosh-1

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 300,000 | 1 | 1 / 0 / 0 | 99.99% | 100% | – | 221 µs | 416 µs |
| 500,000 | 1 | 1 / 0 / 0 | 99.96% | 100% | – | 453 µs | 803 µs |
| 612,000 | 3 | 3 / 0 / 0 | 99.06% – 99.27% | 100% | – | 578 µs (578 µs – 586 µs) | 983 µs (975 µs – 995 µs) |
| 644,000 | 3 | 0 / 3 / 0 | 98.75% – 98.83% | 100% | server | 606 µs (606 µs – 610 µs) | 1.02 ms |
| 677,000 | 1 | 0 / 1 / 0 | 97.71% | 100% | server | 639 µs | 1.07 ms |
| 750,000 | 1 | 0 / 1 / 0 | 86.18% | 100% | server | 737 µs | 1.23 ms |

### kosh-2

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 400,000 | 1 | 1 / 0 / 0 | 99.99% | 98% | – | 70.1 µs | 199 µs |
| 650,000 | 3 | 3 / 0 / 0 | 99.21% – 99.42% | 100% | – | 274 µs (270 µs – 279 µs) | 926 µs (901 µs – 954 µs) |
| 684,000 | 3 | 0 / 3 / 0 | 98.52% – 98.68% | 100% | server | 307 µs (305 µs – 309 µs) | 1.07 ms (1.06 ms – 1.09 ms) |
| 719,000 | 1 | 0 / 1 / 0 | 97.09% | 100% | server | 344 µs | 1.26 ms |
| 796,000 | 1 | 0 / 1 / 0 | 91.36% | 100% | server | 430 µs | 1.74 ms |
| 975,000 | 1 | 0 / 1 / 0 | 60.02% | 100% | server | 840 µs | 3.9 ms |

### redis-1

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 300,000 | 1 | 1 / 0 / 0 | 99.97% | 100% | – | 336 µs | 635 µs |
| 387,000 | 3 | 3 / 0 / 0 | 99.68% – 99.78% | 100% | – | 492 µs (487 µs – 498 µs) | 913 µs (905 µs – 918 µs) |
| 413,000 | 3 | 2 / 1 / 0 | 98.30% – 99.42% | 100% | server | 537 µs (524 µs – 557 µs) | 999 µs (967 µs – 1.04 ms) |
| 440,000 | 1 | 0 / 1 / 0 | 95.97% | 100% | server | 598 µs | 1.11 ms |
| 500,000 | 1 | 0 / 1 / 0 | 81.75% | 100% | server | 725 µs | 1.37 ms |

### redis-2x

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 600,000 | 1 | 1 / 0 / 0 | 99.96% | 100% | – | 209 µs | 522 µs |
| 775,000 | 1 | 1 / 0 / 0 | 99.89% | 100% | – | 305 µs | 795 µs |
| 826,000 | 3 | 3 / 0 / 0 | 99.48% – 99.71% | 100% | – | 354 µs (342 µs – 371 µs) | N/A |
| 880,000 | 3 | 0 / 0 / 3 | 95.55% – 98.89% | 100% | unclear: server and generator both | 424 µs (401 µs – 459 µs) | N/A |
| 1,000,000 | 1 | 0 / 0 / 1 | 52.49% | 100% | unclear: server and generator both | 823 µs | N/A |

## Who owned the traffic

| Engine | Offered req/s | Share of the commands, by the thread or process that owns the key |
| --- | ---: | --- |
| kosh-2 | 400,000 | 62.1% · 37.9% |
| kosh-2 | 650,000 | 62.1% · 37.9% |
| kosh-2 | 684,000 | 62.1% · 37.9% |
| kosh-2 | 719,000 | 62.1% · 37.9% |
| kosh-2 | 796,000 | 62.1% · 37.9% |
| kosh-2 | 975,000 | 62.1% · 37.9% |
| redis-2x | 600,000 | 67.9% · 32.1% |
| redis-2x | 775,000 | 67.9% · 32.1% |
| redis-2x | 826,000 | 67.9% · 32.1% |
| redis-2x | 880,000 | 67.9% · 32.1% |
| redis-2x | 1,000,000 | 67.9% · 32.1% |

## Every run

| Run | Verdict | Good requests | Generator late (p99) | Server clock, MHz | Why |
| --- | --- | ---: | ---: | ---: | --- |
| round-1/001-redis-1-500000-r1 | FAIL | 81.75% | 11.5 µs | 1,994 | 81.75% good |
| round-1/002-redis-2x-1000000-r1 | INCONCLUSIVE | 52.49% | 818 ms | 1,993 | missed the target, but the generator was late itself |
| round-1/003-kosh-1-300000-r1 | PASS | 99.99% | 9.02 µs | 2,000 | – |
| round-1/004-kosh-2-400000-r1 | PASS | 99.99% | 12.6 µs | 2,000 | – |
| round-1/005-redis-1-300000-r1 | PASS | 99.97% | 8.64 µs | 1,995 | – |
| round-1/006-redis-2x-600000-r1 | PASS | 99.96% | 24.4 µs | 1,985 | – |
| round-1/007-kosh-2-650000-r1 | PASS | 99.42% | 19.1 µs | 1,986 | – |
| round-1/008-kosh-1-500000-r1 | PASS | 99.96% | 12.6 µs | 1,996 | – |
| round-2/001-kosh-2-975000-r1 | FAIL | 60.02% | 43.8 µs | 1,992 | 60.02% good |
| round-2/002-kosh-1-750000-r1 | FAIL | 86.18% | 19.2 µs | 1,990 | 86.18% good |
| round-2/003-redis-1-387000-r1 | PASS | 99.68% | 9.73 µs | 1,978 | – |
| round-2/004-redis-2x-775000-r1 | PASS | 99.89% | 46.6 µs | 1,996 | – |
| round-3/001-redis-2x-880000-r1 | INCONCLUSIVE | 98.60% | 222 µs | 2,000 | missed the target, but the generator was late itself |
| round-3/002-kosh-1-612000-r1 | PASS | 99.06% | 15.1 µs | 2,000 | – |
| round-3/003-redis-1-440000-r1 | FAIL | 95.97% | 10.5 µs | 1,980 | 95.98% good |
| round-3/004-kosh-2-796000-r1 | FAIL | 91.36% | 25.9 µs | 1,990 | 91.36% good |
| round-4/001-redis-1-413000-r1 | FAIL | 98.30% | 10.1 µs | 1,999 | 98.31% good |
| round-4/002-kosh-2-719000-r1 | FAIL | 97.09% | 22.5 µs | 1,978 | 97.09% good |
| round-4/003-redis-2x-826000-r1 | PASS | 99.69% | 102 µs | 1,989 | – |
| round-4/004-kosh-1-677000-r1 | FAIL | 97.71% | 16.8 µs | 1,990 | 97.71% good |
| round-5/001-redis-2x-826000-r1 | PASS | 99.48% | 84.5 µs | 1,984 | – |
| round-5/002-kosh-2-684000-r1 | FAIL | 98.68% | 21.1 µs | 1,990 | 98.68% good |
| round-5/003-redis-1-387000-r1 | PASS | 99.75% | 9.66 µs | 2,000 | – |
| round-5/004-kosh-1-644000-r1 | FAIL | 98.80% | 15.9 µs | 1,992 | 98.81% good |
| round-5/005-redis-2x-880000-r1 | INCONCLUSIVE | 95.55% | 528 µs | 1,994 | missed the target, but the generator was late itself |
| round-5/006-redis-1-413000-r1 | PASS | 99.42% | 9.98 µs | 1,993 | – |
| round-6/001-redis-1-387000-r1 | PASS | 99.78% | 9.98 µs | 1,999 | – |
| round-6/002-kosh-1-612000-r1 | PASS | 99.21% | 14.8 µs | 1,987 | – |
| round-6/003-redis-2x-826000-r1 | PASS | 99.71% | 97.3 µs | 1,983 | – |
| round-6/004-redis-1-413000-r1 | PASS | 99.37% | 10.1 µs | 1,980 | – |
| round-6/005-redis-2x-880000-r1 | INCONCLUSIVE | 98.89% | 174 µs | 1,991 | missed the target, but the generator was late itself |
| round-6/006-kosh-1-644000-r1 | FAIL | 98.75% | 15.4 µs | 1,996 | 98.75% good |
| round-6/007-kosh-2-650000-r1 | PASS | 99.21% | 18.8 µs | 1,985 | – |
| round-6/008-kosh-2-684000-r1 | FAIL | 98.52% | 20.2 µs | 1,988 | 98.53% good |
| round-7/001-kosh-2-684000-r1 | FAIL | 98.65% | 20.2 µs | 1,988 | 98.65% good |
| round-7/002-kosh-1-612000-r1 | PASS | 99.27% | 14.8 µs | 1,988 | – |
| round-7/003-kosh-2-650000-r1 | PASS | 99.39% | 18.7 µs | 1,989 | – |
| round-7/004-kosh-1-644000-r1 | FAIL | 98.83% | 15.6 µs | 1,983 | 98.84% good |

## Next

Rates that would tell more, as options for `run.py`:

- kosh-1: `--engines kosh-1 --rates 628000`
- kosh-2: `--engines kosh-2 --rates 667000`
- redis-1: `--engines redis-1 --rates 413000`
- redis-2x: `--engines redis-2x --rates 1030000`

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
