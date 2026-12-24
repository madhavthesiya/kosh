# shift

What happens in the seconds after the hot keys change owners?

## Answer

The target: 99% of all scheduled requests answered rightly within 1 ms of the moment they were due, and at most 0.1% errors.

| Engine | Every run passed at (req/s) | Fails at (req/s) | Notes |
| --- | ---: | ---: | --- |
| kosh-2 | 520,000 | not reached | nothing failed: the real limit is higher |
| redis-2x | 582,000 | not reached | nothing failed: the real limit is higher |

The real limit is between the two rates. An inconclusive run counts for neither.

## Conditions

- Intel(R) Core(TM) Ultra 5 125H, kernel 7.0.0-30-generic, no virtual machine
- SMT off, turbo on, power profile performance
- commit `76e6972817e6`, c++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0, RelWithDebInfo
- kosh-server 4.0.0
- Redis server v=8.10.3 sha=00000000:1 malloc=jemalloc-5.3.0 bits=64 build=86767355ace53275
- each run: a new server, every key written first, 3 s warm-up, 60 s measured
- **main**: 100% of the offered rate, poisson arrivals, 100,000 keys (Zipf 2.0), 64-byte values, 10% SET, 64 connections, the hot keys move at 30 s
- **kosh-2**: Kosh, 2 threads, on CPUs 3,6; the generator on CPUs 9,10,11,12,13,14,15
- **redis-2x**: Redis, 2 processes, on CPUs 3,6; the generator on CPUs 9,10,11,12,13,14,15

## Every rate

Percentiles come from the histograms of all repeats added together; in brackets, the lowest and highest single run. N/A means that at least one run couldn't state it.

### kosh-2

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 520,000 | 3 | 3 / 0 / 0 | 99.97% | 100% | – | 159 µs (159 µs – 160 µs) | 449 µs (444 µs – 453 µs) |

### redis-2x

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 582,000 | 3 | 3 / 0 / 0 | 99.97% | 98% | – | 237 µs (233 µs – 242 µs) | 569 µs (565 µs – 569 µs) |

## Who owned the traffic

| Engine | Offered req/s | Share of the commands, by the thread or process that owns the key |
| --- | ---: | --- |
| kosh-2 | 520,000 | 51.1% · 48.9% |
| redis-2x | 582,000 | 55.9% · 44.1% |

## Every run

| Run | Verdict | Good requests | Generator late (p99) | Server clock, MHz | Why |
| --- | --- | ---: | ---: | ---: | --- |
| 001-redis-2x-582000-r1 | PASS | 99.97% | 24.8 µs | 1,994 | – |
| 002-kosh-2-520000-r1 | PASS | 99.97% | 15.3 µs | 1,997 | – |
| 003-redis-2x-582000-r2 | PASS | 99.97% | 26.1 µs | 1,995 | – |
| 004-kosh-2-520000-r2 | PASS | 99.97% | 15 µs | 1,995 | – |
| 005-redis-2x-582000-r3 | PASS | 99.97% | 26.5 µs | 1,995 | – |
| 006-kosh-2-520000-r3 | PASS | 99.97% | 15.1 µs | 1,997 | – |

## Next

Rates that would tell more, as options for `run.py`:

- kosh-2: `--engines kosh-2 --rates 650000`
- redis-2x: `--engines redis-2x --rates 728000`

## Reproduce

```bash
python3 bench/loadlab/run.py shift/manifest.json --out NEW_DIR
python3 bench/loadlab/analyze.py shift
```

`analysis.json` has the exact command of every server and generator.
