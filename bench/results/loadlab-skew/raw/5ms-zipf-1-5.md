# 5ms-zipf-1-5

How much traffic with these keys can each server take with 99% of requests within 5 ms?

## Answer

The target: 99% of all scheduled requests answered rightly within 5 ms of the moment they were due, and at most 0.1% errors.

| Engine | Every run passed at (req/s) | Fails at (req/s) | Notes |
| --- | ---: | ---: | --- |
| kosh-2 | 999,000 | 1,050,000 | fewer than 3 repeats at some rates: a first look, not a result |
| redis-2x | 900,000 | not reached | fewer than 3 repeats at some rates: a first look, not a result; undecided: 986,000, 1,080,000, 1,300,000; nothing failed: the real limit is higher |

The real limit is between the two rates. An inconclusive run counts for neither.

## Conditions

- Intel(R) Core(TM) Ultra 5 125H, kernel 7.0.0-30-generic, no virtual machine
- SMT off, turbo on, power profile performance
- commit `76e6972817e6`, c++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0, RelWithDebInfo
- kosh-server 4.0.0
- Redis server v=8.10.3 sha=00000000:1 malloc=jemalloc-5.3.0 bits=64 build=86767355ace53275
- each run: a new server, every key written first, 3 s warm-up, 15 s measured
- **main**: 100% of the offered rate, poisson arrivals, 100,000 keys (Zipf 1.5), 64-byte values, 10% SET, 64 connections
- **kosh-2**: Kosh, 2 threads, on CPUs 3,6; the generator on CPUs 9,10,11,12,13,14,15
- **redis-2x**: Redis, 2 processes, on CPUs 3,6; the generator on CPUs 9,10,11,12,13,14,15

## Every rate

Percentiles come from the histograms of all repeats added together; in brackets, the lowest and highest single run. N/A means that at least one run couldn't state it.

### kosh-2

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 700,000 | 1 | 1 / 0 / 0 | 100% | 100% | – | 326 µs | 1.16 ms |
| 950,000 | 1 | 1 / 0 / 0 | 99.77% | 100% | – | 786 µs | 3.7 ms |
| 999,000 | 3 | 3 / 0 / 0 | 99.42% – 99.44% | 100% | – | 930 µs | 4.49 ms (4.46 ms – 4.49 ms) |
| 1,050,000 | 3 | 0 / 3 / 0 | 97.30% – 98.05% | 100% | server | 1.17 ms (1.14 ms – 1.21 ms) | 6.13 ms (5.83 ms – 6.36 ms) |
| 1,160,000 | 1 | 0 / 1 / 0 | 83.75% | 100% | server | 2.07 ms | 13.2 ms |
| 1,420,000 | 1 | 0 / 0 / 1 | 11.88% | 100% | unclear: server and generator both | N/A | N/A |

### redis-2x

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 900,000 | 3 | 3 / 0 / 0 | 100% | 100% | – | 463 µs (446 µs – 483 µs) | N/A |
| 986,000 | 3 | 0 / 0 / 3 | 53.30% | 100% | unclear: server and generator both | N/A | N/A |
| 1,080,000 | 1 | 0 / 0 / 1 | 32.07% | 100% | unclear: server and generator both | N/A | N/A |
| 1,300,000 | 1 | 0 / 0 / 1 | 32.08% | 100% | unclear: server and generator both | N/A | N/A |

## Who owned the traffic

| Engine | Offered req/s | Share of the commands, by the thread or process that owns the key |
| --- | ---: | --- |
| kosh-2 | 700,000 | 62.1% · 37.9% |
| kosh-2 | 950,000 | 62.1% · 37.9% |
| kosh-2 | 999,000 | 62.1% · 37.9% |
| kosh-2 | 1,050,000 | 62.1% · 37.9% |
| kosh-2 | 1,160,000 | 62.1% · 37.9% |
| kosh-2 | 1,420,000 | 62.1% · 37.9% |
| redis-2x | 900,000 | 67.9% · 32.1% |
| redis-2x | 986,000 | 67.9% · 32.1% |
| redis-2x | 1,080,000 | 67.9% · 32.1% |
| redis-2x | 1,300,000 | 67.9% · 32.1% |

## Every run

| Run | Verdict | Good requests | Generator late (p99) | Server clock, MHz | Why |
| --- | --- | ---: | ---: | ---: | --- |
| round-1/001-redis-2x-1300000-r1 | INCONCLUSIVE | 32.08% | 6.91 s | 1,974 | missed the target, but the generator was late itself |
| round-1/002-redis-2x-900000-r1 | PASS | 100% | 528 µs | 1,990 | – |
| round-1/003-kosh-2-950000-r1 | PASS | 99.77% | 42.2 µs | 1,987 | – |
| round-1/004-kosh-2-700000-r1 | PASS | 100% | 20.9 µs | 1,984 | – |
| round-2/001-kosh-2-1420000-r1 | INCONCLUSIVE | 11.88% | 1.91 s | 1,999 | missed the target, but the generator was late itself |
| round-2/002-redis-2x-1080000-r1 | INCONCLUSIVE | 32.07% | 2.57 s | 1,974 | missed the target, but the generator was late itself |
| round-3/001-redis-2x-986000-r1 | INCONCLUSIVE | 53.30% | 621 ms | 1,987 | missed the target, but the generator was late itself |
| round-3/002-kosh-2-1160000-r1 | FAIL | 83.75% | 195 µs | 1,988 | 83.75% good |
| round-4/001-redis-2x-900000-r1 | PASS | 100% | 782 µs | 1,990 | – |
| round-4/002-kosh-2-1050000-r1 | FAIL | 97.63% | 61.7 µs | 1,985 | 97.63% good |
| round-4/003-redis-2x-986000-r1 | INCONCLUSIVE | 53.30% | 877 ms | 1,986 | missed the target, but the generator was late itself |
| round-5/001-kosh-2-999000-r1 | PASS | 99.42% | 49.7 µs | 1,986 | – |
| round-5/002-redis-2x-986000-r1 | INCONCLUSIVE | 53.30% | 860 ms | 1,995 | missed the target, but the generator was late itself |
| round-5/003-redis-2x-900000-r1 | PASS | 100% | 324 µs | 1,989 | – |
| round-6/001-kosh-2-1050000-r1 | FAIL | 98.05% | 60.2 µs | 1,991 | 98.06% good |
| round-6/002-kosh-2-999000-r1 | PASS | 99.44% | 50.7 µs | 1,989 | – |
| round-7/001-kosh-2-1050000-r1 | FAIL | 97.30% | 59.6 µs | 1,993 | 97.31% good |
| round-7/002-kosh-2-999000-r1 | PASS | 99.44% | 47.4 µs | 1,988 | – |

## Next

Rates that would tell more, as options for `run.py`:

- kosh-2: `--engines kosh-2 --rates 1020000`
- redis-2x: `--engines redis-2x --rates 1120000`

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
