# cache-1ms-uniform-1-000-keys

How much of this traffic can each server take with 99% of requests within 1 ms?

## Answer

The target: 99% of all scheduled requests answered rightly within 1 ms of the moment they were due, and at most 0.1% errors.

| Engine | Every run passed at (req/s) | Fails at (req/s) | Notes |
| --- | ---: | ---: | --- |
| kosh-1 | 600,000 | 631,000 | fewer than 3 repeats at some rates: a first look, not a result |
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
- **main**: 100% of the offered rate, poisson arrivals, 1,000 keys (uniform), 64-byte values, 10% SET, 64 connections
- **kosh-1**: Kosh, 1 thread, on CPUs 6; the generator on CPUs 9,10,11,12,13,14,15
- **redis-1**: Redis, on CPUs 6; the generator on CPUs 9,10,11,12,13,14,15

## Every rate

Percentiles come from the histograms of all repeats added together; in brackets, the lowest and highest single run. N/A means that at least one run couldn't state it.

### kosh-1

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 400,000 | 1 | 1 / 0 / 0 | 99.98% | 100% | – | 348 µs | 627 µs |
| 600,000 | 3 | 3 / 0 / 0 | 99.25% – 99.40% | 100% | – | 565 µs (565 µs – 573 µs) | 963 µs (958 µs – 975 µs) |
| 631,000 | 3 | 1 / 2 / 0 | 98.83% – 99.10% | 100% | server | 598 µs (590 µs – 606 µs) | 1.01 ms (991 µs – 1.02 ms) |
| 664,000 | 1 | 0 / 1 / 0 | 98.17% | 100% | server | 631 µs | 1.06 ms |
| 735,000 | 1 | 0 / 1 / 0 | 88.57% | 100% | server | 721 µs | 1.2 ms |
| 900,000 | 1 | 0 / 1 / 0 | 56.52% | 100% | server | 942 µs | 1.59 ms |

### redis-1

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 380,000 | 1 | 1 / 0 / 0 | 99.83% | 100% | – | 483 µs | 893 µs |
| 407,000 | 3 | 3 / 0 / 0 | 99.04% – 99.17% | 100% | – | 541 µs (537 µs – 541 µs) | 995 µs (991 µs – 999 µs) |
| 436,000 | 3 | 0 / 3 / 0 | 95.59% – 95.89% | 100% | server | 602 µs | 1.12 ms (1.11 ms – 1.13 ms) |
| 500,000 | 1 | 0 / 1 / 0 | 82.35% | 100% | server | 721 µs | 1.35 ms |

## Every run

| Run | Verdict | Good requests | Generator late (p99) | Server clock, MHz | Why |
| --- | --- | ---: | ---: | ---: | --- |
| round-1/001-redis-1-500000-r1 | FAIL | 82.35% | 10.9 µs | 1,990 | 82.35% good |
| round-1/002-redis-1-380000-r1 | PASS | 99.83% | 9.21 µs | 1,985 | – |
| round-1/003-kosh-1-600000-r1 | PASS | 99.40% | 14.3 µs | 1,998 | – |
| round-1/004-kosh-1-400000-r1 | PASS | 99.98% | 10.1 µs | 1,993 | – |
| round-2/001-kosh-1-900000-r1 | FAIL | 56.52% | 27.4 µs | 1,985 | 56.52% good |
| round-2/002-redis-1-436000-r1 | FAIL | 95.59% | 10 µs | 2,000 | 95.60% good |
| round-3/001-redis-1-407000-r1 | PASS | 99.17% | 9.66 µs | 1,998 | – |
| round-3/002-kosh-1-735000-r1 | FAIL | 88.57% | 17.8 µs | 1,977 | 88.58% good |
| round-4/001-redis-1-407000-r1 | PASS | 99.09% | 9.6 µs | 1,995 | – |
| round-4/002-kosh-1-664000-r1 | FAIL | 98.17% | 15.5 µs | 1,995 | 98.17% good |
| round-4/003-redis-1-436000-r1 | FAIL | 95.89% | 9.92 µs | 1,994 | 95.89% good |
| round-5/001-kosh-1-631000-r1 | FAIL | 98.83% | 15.1 µs | 1,994 | 98.84% good |
| round-5/002-redis-1-436000-r1 | FAIL | 95.82% | 9.98 µs | 1,995 | 95.82% good |
| round-5/003-redis-1-407000-r1 | PASS | 99.04% | 9.47 µs | 1,986 | – |
| round-6/001-kosh-1-631000-r1 | PASS | 99.10% | 14.7 µs | 1,996 | – |
| round-6/002-kosh-1-600000-r1 | PASS | 99.38% | 14 µs | 1,994 | – |
| round-7/001-kosh-1-631000-r1 | FAIL | 98.91% | 15 µs | 1,998 | 98.91% good |
| round-7/002-kosh-1-600000-r1 | PASS | 99.25% | 14 µs | 1,987 | – |

## Next

Rates that would tell more, as options for `run.py`:

- kosh-1: `--engines kosh-1 --rates 615000`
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
