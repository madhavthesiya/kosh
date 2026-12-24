# 5ms-uniform

How much traffic with these keys can each server take with 99% of requests within 5 ms?

## Answer

The target: 99% of all scheduled requests answered rightly within 5 ms of the moment they were due, and at most 0.1% errors.

| Engine | Every run passed at (req/s) | Fails at (req/s) | Notes |
| --- | ---: | ---: | --- |
| kosh-2 | 880,000 | 950,000 | fewer than 3 repeats at some rates: a first look, not a result |
| redis-2x | 1,240,000 | not reached | fewer than 3 repeats at some rates: a first look, not a result; undecided: 1,300,000; nothing failed: the real limit is higher |

The real limit is between the two rates. An inconclusive run counts for neither.

## Conditions

- Intel(R) Core(TM) Ultra 5 125H, kernel 7.0.0-30-generic, no virtual machine
- SMT off, turbo on, power profile performance
- commit `76e6972817e6`, c++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0, RelWithDebInfo
- kosh-server 4.0.0
- Redis server v=8.10.3 sha=00000000:1 malloc=jemalloc-5.3.0 bits=64 build=86767355ace53275
- each run: a new server, every key written first, 3 s warm-up, 15 s measured
- **main**: 100% of the offered rate, poisson arrivals, 100,000 keys (uniform), 64-byte values, 10% SET, 64 connections
- **kosh-2**: Kosh, 2 threads, on CPUs 3,6; the generator on CPUs 9,10,11,12,13,14,15
- **redis-2x**: Redis, 2 processes, on CPUs 3,6; the generator on CPUs 9,10,11,12,13,14,15

## Every rate

Percentiles come from the histograms of all repeats added together; in brackets, the lowest and highest single run. N/A means that at least one run couldn't state it.

### kosh-2

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 700,000 | 1 | 1 / 0 / 0 | 99.97% | 100% | – | 387 µs | 1.53 ms |
| 815,000 | 1 | 1 / 0 / 0 | 99.94% | 100% | – | 590 µs | 2.64 ms |
| 880,000 | 3 | 3 / 0 / 0 | 99.48% – 99.63% | 100% | – | 811 µs (807 µs – 823 µs) | 4.13 ms (4.05 ms – 4.29 ms) |
| 950,000 | 3 | 0 / 3 / 0 | 96.62% – 97.24% | 100% | server | 1.13 ms (1.11 ms – 1.15 ms) | 7.24 ms (6.88 ms – 7.44 ms) |

### redis-2x

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 900,000 | 1 | 1 / 0 / 0 | 100% | 100% | – | 344 µs | 676 µs |
| 1,080,000 | 1 | 1 / 0 / 0 | 100% | 100% | – | 475 µs | 942 µs |
| 1,180,000 | 1 | 1 / 0 / 0 | 100% | 100% | – | 606 µs | N/A |
| 1,240,000 | 3 | 3 / 0 / 0 | 100% | 100% | – | 664 µs (643 µs – 684 µs) | N/A |
| 1,300,000 | 3 | 0 / 0 / 3 | 32.46% – 48.43% | 100% | unclear: server and generator both | N/A | N/A |

## Who owned the traffic

| Engine | Offered req/s | Share of the commands, by the thread or process that owns the key |
| --- | ---: | --- |
| kosh-2 | 700,000 | 49.9% · 50.1% |
| kosh-2 | 815,000 | 49.9% · 50.1% |
| kosh-2 | 880,000 | 49.9% · 50.1% |
| kosh-2 | 950,000 | 49.9% · 50.1% |
| redis-2x | 900,000 | 50.0% · 50.0% |
| redis-2x | 1,080,000 | 50.0% · 50.0% |
| redis-2x | 1,180,000 | 50.0% · 50.0% |
| redis-2x | 1,240,000 | 50.0% · 50.0% |
| redis-2x | 1,300,000 | 50.0% · 50.0% |

## Every run

| Run | Verdict | Good requests | Generator late (p99) | Server clock, MHz | Why |
| --- | --- | ---: | ---: | ---: | --- |
| round-1/001-redis-2x-1300000-r1 | INCONCLUSIVE | 32.46% | 327 ms | 1,985 | missed the target, but the generator was late itself |
| round-1/002-redis-2x-900000-r1 | PASS | 100% | 30.6 µs | 1,990 | – |
| round-1/003-kosh-2-950000-r1 | FAIL | 96.82% | 33.8 µs | 1,991 | 96.83% good |
| round-1/004-kosh-2-700000-r1 | PASS | 99.97% | 19.3 µs | 1,982 | – |
| round-2/001-kosh-2-815000-r1 | PASS | 99.94% | 23.8 µs | 1,979 | – |
| round-2/002-redis-2x-1080000-r1 | PASS | 100% | 62.5 µs | 1,984 | – |
| round-3/001-redis-2x-1180000-r1 | PASS | 100% | 256 µs | 1,989 | – |
| round-3/002-kosh-2-880000-r1 | PASS | 99.63% | 26.4 µs | 1,967 | – |
| round-4/001-kosh-2-950000-r1 | FAIL | 97.24% | 35.6 µs | 1,953 | 97.24% good |
| round-4/002-kosh-2-880000-r1 | PASS | 99.48% | 26.2 µs | 1,961 | – |
| round-4/003-redis-2x-1240000-r1 | PASS | 100% | 231 µs | 1,999 | – |
| round-5/001-redis-2x-1240000-r1 | PASS | 100% | 324 µs | 1,996 | – |
| round-5/002-kosh-2-880000-r1 | PASS | 99.62% | 26.9 µs | 1,964 | – |
| round-5/003-kosh-2-950000-r1 | FAIL | 96.62% | 32.6 µs | 1,973 | 96.62% good |
| round-5/004-redis-2x-1300000-r1 | INCONCLUSIVE | 48.43% | 755 ms | 1,995 | missed the target, but the generator was late itself |
| round-6/001-redis-2x-1300000-r1 | INCONCLUSIVE | 33.25% | 134 ms | 1,992 | missed the target, but the generator was late itself |
| round-6/002-redis-2x-1240000-r1 | PASS | 100% | 422 µs | 2,000 | – |

## Next

Rates that would tell more, as options for `run.py`:

- kosh-2: `--engines kosh-2 --rates 914000`
- redis-2x: `--engines redis-2x --rates 1550000`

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
