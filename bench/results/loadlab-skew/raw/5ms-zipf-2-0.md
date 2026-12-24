# 5ms-zipf-2-0

How much traffic with these keys can each server take with 99% of requests within 5 ms?

## Answer

The target: 99% of all scheduled requests answered rightly within 5 ms of the moment they were due, and at most 0.1% errors.

| Engine | Every run passed at (req/s) | Fails at (req/s) | Notes |
| --- | ---: | ---: | --- |
| kosh-2 | 999,000 | 1,100,000 | fewer than 3 repeats at some rates: a first look, not a result; undecided: 1,050,000 |
| redis-2x | 773,000 | not reached | fewer than 3 repeats at some rates: a first look, not a result; undecided: 813,000, 900,000, 1,300,000; nothing failed: the real limit is higher |

The real limit is between the two rates. An inconclusive run counts for neither.

## Conditions

- Intel(R) Core(TM) Ultra 5 125H, kernel 7.0.0-30-generic, no virtual machine
- SMT off, turbo on, power profile performance
- commit `76e6972817e6`, c++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0, RelWithDebInfo
- kosh-server 4.0.0
- Redis server v=8.10.3 sha=00000000:1 malloc=jemalloc-5.3.0 bits=64 build=86767355ace53275
- each run: a new server, every key written first, 3 s warm-up, 15 s measured
- **main**: 100% of the offered rate, poisson arrivals, 100,000 keys (Zipf 2.0), 64-byte values, 10% SET, 64 connections
- **kosh-2**: Kosh, 2 threads, on CPUs 3,6; the generator on CPUs 9,10,11,12,13,14,15
- **redis-2x**: Redis, 2 processes, on CPUs 3,6; the generator on CPUs 9,10,11,12,13,14,15

## Every rate

Percentiles come from the histograms of all repeats added together; in brackets, the lowest and highest single run. N/A means that at least one run couldn't state it.

### kosh-2

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 700,000 | 1 | 1 / 0 / 0 | 99.98% | 100% | – | 324 µs | 1.17 ms |
| 950,000 | 1 | 1 / 0 / 0 | 99.94% | 100% | – | 705 µs | 3.08 ms |
| 999,000 | 3 | 3 / 0 / 0 | 99.80% – 99.83% | 100% | – | 819 µs | 3.72 ms (3.67 ms – 3.75 ms) |
| 1,050,000 | 3 | 2 / 1 / 0 | 98.96% – 99.21% | 100% | server | 1.01 ms (999 µs – 1.02 ms) | 4.92 ms (4.78 ms – 5.05 ms) |
| 1,100,000 | 3 | 0 / 3 / 0 | 97.43% – 98.02% | 100% | server | 1.21 ms (1.19 ms – 1.24 ms) | 6.13 ms (5.87 ms – 6.26 ms) |
| 1,160,000 | 1 | 0 / 1 / 0 | 93.30% | 100% | server | 1.56 ms | 8.45 ms |
| 1,420,000 | 1 | 0 / 0 / 1 | 8.74% | 100% | unclear: server and generator both | N/A | N/A |

### redis-2x

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 600,000 | 1 | 1 / 0 / 0 | 100% | 100% | – | 279 µs | 627 µs |
| 735,000 | 1 | 1 / 0 / 0 | 100% | 100% | – | 414 µs | N/A |
| 773,000 | 3 | 3 / 0 / 0 | 100% | 100% | – | 475 µs (455 µs – 489 µs) | N/A |
| 813,000 | 3 | 1 / 0 / 2 | 49.79% – 100% | 100% | unclear: server and generator both | N/A | N/A |
| 900,000 | 1 | 0 / 0 / 1 | 46.15% | 100% | unclear: server and generator both | N/A | N/A |
| 1,300,000 | 1 | 0 / 0 / 1 | 21.67% | 100% | unclear: server and generator both | N/A | N/A |

## Who owned the traffic

| Engine | Offered req/s | Share of the commands, by the thread or process that owns the key |
| --- | ---: | --- |
| kosh-2 | 700,000 | 74.4% · 25.6% |
| kosh-2 | 950,000 | 74.4% · 25.6% |
| kosh-2 | 999,000 | 74.4% · 25.6% |
| kosh-2 | 1,050,000 | 74.4% · 25.6% |
| kosh-2 | 1,100,000 | 74.4% · 25.6% |
| kosh-2 | 1,160,000 | 74.4% · 25.6% |
| kosh-2 | 1,420,000 | 74.4% · 25.6% |
| redis-2x | 600,000 | 78.3% · 21.7% |
| redis-2x | 735,000 | 78.3% · 21.7% |
| redis-2x | 773,000 | 78.3% · 21.7% |
| redis-2x | 813,000 | 78.3% · 21.7% |
| redis-2x | 900,000 | 78.3% · 21.7% |
| redis-2x | 1,300,000 | 78.3% · 21.7% |

## Every run

| Run | Verdict | Good requests | Generator late (p99) | Server clock, MHz | Why |
| --- | --- | ---: | ---: | ---: | --- |
| round-1/001-redis-2x-1300000-r1 | INCONCLUSIVE | 21.67% | 10.1 s | 1,960 | missed the target, but the generator was late itself |
| round-1/002-redis-2x-900000-r1 | INCONCLUSIVE | 46.15% | 1.64 s | 1,982 | missed the target, but the generator was late itself |
| round-1/003-kosh-2-950000-r1 | PASS | 99.94% | 39.7 µs | 1,992 | – |
| round-1/004-kosh-2-700000-r1 | PASS | 99.98% | 21.2 µs | 1,997 | – |
| round-2/001-kosh-2-1420000-r1 | INCONCLUSIVE | 8.74% | 2.32 s | 1,983 | missed the target, but the generator was late itself |
| round-2/002-redis-2x-600000-r1 | PASS | 100% | 34.8 µs | 1,984 | – |
| round-3/001-redis-2x-735000-r1 | PASS | 100% | 129 µs | 1,994 | – |
| round-3/002-kosh-2-1160000-r1 | FAIL | 93.30% | 204 µs | 1,977 | 93.30% good |
| round-4/001-redis-2x-813000-r1 | INCONCLUSIVE | 49.79% | 62.9 ms | 1,987 | missed the target, but the generator was late itself |
| round-4/002-kosh-2-1050000-r1 | PASS | 99.12% | 63 µs | 1,987 | – |
| round-5/001-kosh-2-1100000-r1 | FAIL | 97.43% | 88.1 µs | 1,990 | 97.44% good |
| round-5/002-redis-2x-773000-r1 | PASS | 100% | 211 µs | 1,982 | – |
| round-6/001-redis-2x-773000-r1 | PASS | 100% | 237 µs | 1,985 | – |
| round-6/002-kosh-2-1050000-r1 | PASS | 99.21% | 57.1 µs | 1,986 | – |
| round-6/003-redis-2x-813000-r1 | PASS | 100% | 991 µs | 1,989 | – |
| round-6/004-kosh-2-1100000-r1 | FAIL | 97.48% | 81.4 µs | 1,989 | 97.48% good |
| round-7/001-redis-2x-813000-r1 | INCONCLUSIVE | 50.73% | 19.3 ms | 1,998 | missed the target, but the generator was late itself |
| round-7/002-kosh-2-1050000-r1 | FAIL | 98.96% | 67.1 µs | 1,990 | 98.97% good |
| round-7/003-redis-2x-773000-r1 | PASS | 100% | 379 µs | 1,990 | – |
| round-7/004-kosh-2-1100000-r1 | FAIL | 98.02% | 81.9 µs | 1,994 | 98.02% good |
| round-8/001-kosh-2-999000-r1 | PASS | 99.80% | 47.4 µs | 1,978 | – |
| round-9/001-kosh-2-999000-r1 | PASS | 99.83% | 48.4 µs | 1,982 | – |
| round-10/001-kosh-2-999000-r1 | PASS | 99.81% | 48.1 µs | 1,988 | – |

## Next

Rates that would tell more, as options for `run.py`:

- kosh-2: `--engines kosh-2 --rates 1050000`
- redis-2x: `--engines redis-2x --rates 966000`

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
python3 bench/loadlab/run.py round-10/manifest.json --out NEW_DIR
python3 bench/loadlab/analyze.py round-1 round-2 round-3 round-4 round-5 round-6 round-7 round-8 round-9 round-10
```

`analysis.json` has the exact command of every server and generator.
