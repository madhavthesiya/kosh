# redis-1

And next to large ones?

## Answer

The target: 99% of all scheduled requests answered rightly within 1 ms of the moment they were due, and at most 0.1% errors.

| Engine | Every run passed at (req/s) | Fails at (req/s) | Notes |
| --- | ---: | ---: | --- |
| redis-1 | 1,500 | 3,000 | – |

The real limit is between the two rates. An inconclusive run counts for neither.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="capacity-dark.svg">
  <img alt="Share of good requests at each offered rate, for each engine. The same numbers are in the tables below." src="capacity-light.svg" width="100%">
</picture>

## Conditions

- Intel(R) Core(TM) Ultra 5 125H, kernel 7.0.0-30-generic, no virtual machine
- SMT off, turbo on, power profile performance
- commit `7612e38aa8f4`, c++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0, RelWithDebInfo
- Redis server v=8.10.3 sha=00000000:1 malloc=jemalloc-5.3.0 bits=64 build=a8087b01bb47108e
- each run: a new server, every key written first, 3 s warm-up, 15 s measured
- **small**: 182,000 req/s whatever is offered, poisson arrivals, 100,000 keys (uniform), 64-byte values, 10% SET, 64 connections
- **large**: 100% of the offered rate, poisson arrivals, 1,000 keys (uniform), 262,144-byte values, 0% SET, 16 connections; not judged, it is there to disturb the others
- **redis-1**: Redis, on CPUs 6; the generator on CPUs 9,10,11,12,13,14,15

## Every rate

Percentiles come from the histograms of all repeats added together; in brackets, the lowest and highest single run. N/A means that at least one run couldn't state it.

### redis-1

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | small p50 | small p99 | large p50 | large p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| 250 | 3 | 3 / 0 / 0 | 99.99% – 100% | 99% | – | 88.1 µs (86 µs – 89.6 µs) | 336 µs (332 µs – 338 µs) | 205 µs (201 µs – 207 µs) | 518 µs (516 µs – 524 µs) |
| 750 | 3 | 3 / 0 / 0 | 99.96% – 99.99% | 100% | – | 165 µs (164 µs – 166 µs) | 524 µs (522 µs – 528 µs) | 317 µs (315 µs – 319 µs) | 754 µs (750 µs – 766 µs) |
| 1,500 | 3 | 3 / 0 / 0 | 99.86% | 100% | – | 283 µs (279 µs – 287 µs) | 795 µs (791 µs – 803 µs) | 502 µs (496 µs – 508 µs) | 1.17 ms (1.16 ms – 1.18 ms) |
| 3,000 | 3 | 0 / 3 / 0 | 93.48% – 94.16% | 100% | server | 520 µs (512 µs – 524 µs) | 1.31 ms (1.29 ms – 1.32 ms) | 893 µs (881 µs – 901 µs) | 2.03 ms (2.01 ms – 2.06 ms) |

## Every run

| Run | Verdict | Good requests | Generator late (p99) | Server clock, MHz | Why |
| --- | --- | ---: | ---: | ---: | --- |
| redis-1-1/001-redis-1-3000-r1 | FAIL | 93.48% | 11.6 µs | 1,807 | small: 93.49% good |
| redis-1-1/002-redis-1-1500-r1 | PASS | 99.86% | 9.92 µs | 1,825 | – |
| redis-1-1/003-redis-1-750-r1 | PASS | 99.99% | 8.77 µs | 1,886 | – |
| redis-1-1/004-redis-1-250-r1 | PASS | 99.99% | 8.96 µs | 1,938 | – |
| redis-1-2/001-redis-1-750-r1 | PASS | 99.96% | 8.89 µs | 1,876 | – |
| redis-1-2/002-redis-1-250-r1 | PASS | 100% | 9.15 µs | 1,956 | – |
| redis-1-2/003-redis-1-1500-r1 | PASS | 99.86% | 9.41 µs | 1,818 | – |
| redis-1-2/004-redis-1-3000-r1 | FAIL | 93.76% | 11.5 µs | 1,812 | small: 93.77% good |
| redis-1-3/001-redis-1-3000-r1 | FAIL | 94.16% | 11.3 µs | 1,808 | small: 94.16% good |
| redis-1-3/002-redis-1-250-r1 | PASS | 99.99% | 9.02 µs | 1,948 | – |
| redis-1-3/003-redis-1-1500-r1 | PASS | 99.86% | 9.34 µs | 1,816 | – |
| redis-1-3/004-redis-1-750-r1 | PASS | 99.98% | 8.7 µs | 1,869 | – |

## Next

Rates that would tell more, as options for `run.py`:

- redis-1: `--engines redis-1 --rates 2120`

## Reproduce

```bash
python3 bench/loadlab/run.py redis-1-1/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py redis-1-2/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py redis-1-3/manifest.json --out NEW_DIR
python3 bench/loadlab/analyze.py redis-1-1 redis-1-2 redis-1-3
```

`analysis.json` has the exact command of every server and generator.
