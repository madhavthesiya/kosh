# 0-5ms-zipf-2-0

How much of this traffic can each server take with 99% of requests within 0.5 ms?

## Answer

The target: 99% of all scheduled requests answered rightly within 500 µs of the moment they were due, and at most 0.1% errors.

| Engine | Every run passed at (req/s) | Fails at (req/s) | Notes |
| --- | ---: | ---: | --- |
| kosh-2 | 515,000 | 542,000 | fewer than 3 repeats at some rates: a first look, not a result |
| redis-2x | 502,000 | 531,000 | fewer than 3 repeats at some rates: a first look, not a result |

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
- **kosh-2**: Kosh, 2 threads, on CPUs 3,6; the generator on CPUs 9,10,11,12,13,14,15
- **redis-2x**: Redis, 2 processes, on CPUs 3,6; the generator on CPUs 9,10,11,12,13,14,15

## Every rate

Percentiles come from the histograms of all repeats added together; in brackets, the lowest and highest single run. N/A means that at least one run couldn't state it.

### kosh-2

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 400,000 | 1 | 1 / 0 / 0 | 99.97% | 99% | – | 72.7 µs | 209 µs |
| 490,000 | 1 | 1 / 0 / 0 | 99.70% | 100% | – | 141 µs | 399 µs |
| 515,000 | 3 | 3 / 0 / 0 | 99.29% – 99.54% | 100% | – | 160 µs (158 µs – 164 µs) | 453 µs (434 µs – 469 µs) |
| 542,000 | 3 | 1 / 2 / 0 | 98.71% – 99.00% | 100% | server | 178 µs (174 µs – 180 µs) | 512 µs (500 µs – 528 µs) |
| 600,000 | 1 | 0 / 1 / 0 | 94.74% | 100% | server | 229 µs | 737 µs |

### redis-2x

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 450,000 | 1 | 1 / 0 / 0 | 99.85% | 100% | – | 188 µs | 410 µs |
| 502,000 | 3 | 3 / 0 / 0 | 99.23% – 99.49% | 100% | – | 217 µs (215 µs – 219 µs) | 479 µs (469 µs – 487 µs) |
| 531,000 | 3 | 1 / 2 / 0 | 98.17% – 99.09% | 100% | server | 234 µs (230 µs – 238 µs) | 516 µs (498 µs – 532 µs) |
| 561,000 | 1 | 0 / 1 / 0 | 98.12% | 100% | server | 246 µs | 528 µs |
| 700,000 | 1 | 0 / 1 / 0 | 81.42% | 100% | server | 332 µs | 721 µs |

## Who owned the traffic

| Engine | Offered req/s | Share of the commands, by the thread or process that owns the key |
| --- | ---: | --- |
| kosh-2 | 400,000 | 74.4% · 25.6% |
| kosh-2 | 490,000 | 74.4% · 25.6% |
| kosh-2 | 515,000 | 74.4% · 25.6% |
| kosh-2 | 542,000 | 74.4% · 25.6% |
| kosh-2 | 600,000 | 74.4% · 25.6% |
| redis-2x | 450,000 | 78.3% · 21.7% |
| redis-2x | 502,000 | 78.3% · 21.7% |
| redis-2x | 531,000 | 78.3% · 21.7% |
| redis-2x | 561,000 | 78.3% · 21.7% |
| redis-2x | 700,000 | 78.3% · 21.7% |

## Every run

| Run | Verdict | Good requests | Generator late (p99) | Server clock, MHz | Why |
| --- | --- | ---: | ---: | ---: | --- |
| round-1/001-redis-2x-700000-r1 | FAIL | 81.42% | 20.9 µs | 1,998 | 81.43% good |
| round-1/002-redis-2x-450000-r1 | PASS | 99.85% | 12.9 µs | 1,968 | – |
| round-1/003-kosh-2-600000-r1 | FAIL | 94.74% | 17.7 µs | 1,997 | 94.75% good |
| round-1/004-kosh-2-400000-r1 | PASS | 99.97% | 12.6 µs | 1,988 | – |
| round-2/001-kosh-2-490000-r1 | PASS | 99.70% | 14.7 µs | 1,988 | – |
| round-2/002-redis-2x-561000-r1 | FAIL | 98.12% | 15.5 µs | 1,997 | 98.13% good |
| round-3/001-redis-2x-502000-r1 | PASS | 99.49% | 14 µs | 1,988 | – |
| round-3/002-kosh-2-542000-r1 | FAIL | 98.71% | 15.6 µs | 1,997 | 98.71% good |
| round-4/001-redis-2x-531000-r1 | FAIL | 98.17% | 15 µs | 1,990 | 98.18% good |
| round-4/002-kosh-2-515000-r1 | PASS | 99.29% | 15.2 µs | 1,982 | – |
| round-5/001-redis-2x-502000-r1 | PASS | 99.23% | 14.2 µs | 1,994 | – |
| round-5/002-kosh-2-515000-r1 | PASS | 99.40% | 15 µs | 1,987 | – |
| round-5/003-kosh-2-542000-r1 | FAIL | 98.95% | 15.7 µs | 1,983 | 98.95% good |
| round-5/004-redis-2x-531000-r1 | FAIL | 98.59% | 14.7 µs | 1,980 | 98.59% good |
| round-6/001-redis-2x-502000-r1 | PASS | 99.32% | 14.5 µs | 1,989 | – |
| round-6/002-kosh-2-515000-r1 | PASS | 99.54% | 15.2 µs | 1,987 | – |
| round-6/003-redis-2x-531000-r1 | PASS | 99.09% | 15 µs | 1,985 | – |
| round-6/004-kosh-2-542000-r1 | PASS | 99.00% | 15.8 µs | 1,987 | – |

## Next

Rates that would tell more, as options for `run.py`:

- kosh-2: `--engines kosh-2 --rates 528000`
- redis-2x: `--engines redis-2x --rates 516000`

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
