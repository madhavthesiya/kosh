# smoke

Does the whole path work: both engines, one process and several, two traffic classes? Its numbers answer nothing else.

## Answer

The target: 99% of all scheduled requests answered rightly within 5 ms of the moment they were due, and at most 0.1% errors.

| Engine | Every run passed at (req/s) | Fails at (req/s) | Notes |
| --- | ---: | ---: | --- |
| kosh-2 | 10,000 | not reached | fewer than 3 repeats at some rates: a first look, not a result; nothing failed: the real limit is higher |
| redis-2x | 10,000 | not reached | fewer than 3 repeats at some rates: a first look, not a result; nothing failed: the real limit is higher |

The real limit is between the two rates. An inconclusive run counts for neither.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="capacity-dark.svg">
  <img alt="Share of good requests at each offered rate, for each engine. The same numbers are in the tables below." src="capacity-light.svg" width="100%">
</picture>

## Conditions

- Intel(R) Core(TM) Ultra 5 125H, kernel 7.0.0-30-generic, no virtual machine
- SMT off, turbo on, power profile performance
- commit `f7aa9c264bea`, c++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0, RelWithDebInfo
- Redis server v=8.10.3 sha=00000000:1 malloc=jemalloc-5.3.0 bits=64 build=be09b8d75bcb5f60
- kosh-server 4.0.0
- each run: a new server, every key written first, 1 s warm-up, 3 s measured
- **small**: 100% of the offered rate, poisson arrivals, 10,000 keys (Zipf 0.99), 64-byte values, 10% SET, 16 connections
- **large**: 50 req/s whatever is offered, poisson arrivals, 20 keys (uniform), 65,536-byte values, 0% SET, 2 connections
- **kosh-2**: Kosh, 2 threads, on CPUs 3,6; the generator on CPUs 9,10,11,12,13,14,15
- **redis-2x**: Redis, 2 processes, on CPUs 3,6; the generator on CPUs 9,10,11,12,13,14,15

## Every rate

Percentiles come from the histograms of all repeats added together; in brackets, the lowest and highest single run. N/A means that at least one run couldn't state it.

### kosh-2

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | small p50 | small p99 | large p50 | large p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| 5,000 | 1 | 1 / 0 / 0 | 100% | 3% | – | 16.4 µs | 37.6 µs | 42.2 µs | N/A |
| 10,000 | 1 | 1 / 0 / 0 | 100% | 5% | – | 15.4 µs | 35.1 µs | 37.9 µs | N/A |

### redis-2x

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | small p50 | small p99 | large p50 | large p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| 5,000 | 1 | 1 / 0 / 0 | 100% | 3% | – | 12.7 µs | 26.2 µs | 33.8 µs | N/A |
| 10,000 | 1 | 1 / 0 / 0 | 100% | 4% | – | 9.41 µs | 75.8 µs | 34.3 µs | N/A |

## Who owned the traffic

| Engine | Offered req/s | Share of the commands, by the thread or process that owns the key |
| --- | ---: | --- |
| kosh-2 | 5,000 | 68.4% · 31.6% |
| kosh-2 | 10,000 | 68.4% · 31.6% |
| redis-2x | 5,000 | 58.2% · 41.8% |
| redis-2x | 10,000 | 57.6% · 42.4% |

## Every run

| Run | Verdict | Good requests | Generator late (p99) | Server clock, MHz | Why |
| --- | --- | ---: | ---: | ---: | --- |
| 001-redis-2x-10000-r1 | PASS | 100% | 2.83 µs | 3,125 | – |
| 002-kosh-2-5000-r1 | PASS | 100% | 2.06 µs | 2,704 | – |
| 003-redis-2x-5000-r1 | PASS | 100% | 1.97 µs | 2,991 | – |
| 004-kosh-2-10000-r1 | PASS | 100% | 2.8 µs | 3,207 | – |

## Next

Rates that would tell more, as options for `run.py`:

- kosh-2: `--engines kosh-2 --rates 12500`
- redis-2x: `--engines redis-2x --rates 12500`

## Reproduce

```bash
python3 bench/loadlab/run.py smoke/manifest.json --out NEW_DIR
python3 bench/loadlab/analyze.py smoke
```

`analysis.json` has the exact command of every server and generator.
