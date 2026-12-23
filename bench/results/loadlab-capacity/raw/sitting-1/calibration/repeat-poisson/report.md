# repeat-poisson

How far apart are identical runs, with a new server for each?

## Answer

The target: 99% of all scheduled requests answered rightly within 5 ms of the moment they were due, and at most 0.1% errors.

| Engine | Every run passed at (req/s) | Fails at (req/s) | Notes |
| --- | ---: | ---: | --- |
| kosh-4 | 200,000 | not reached | nothing failed: the real limit is higher |

The real limit is between the two rates. An inconclusive run counts for neither.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="capacity-dark.svg">
  <img alt="Share of good requests at each offered rate, for each engine. The same numbers are in the tables below." src="capacity-light.svg" width="100%">
</picture>

## Conditions

- Intel(R) Core(TM) Ultra 5 125H, kernel 7.0.0-30-generic, no virtual machine
- SMT off, turbo on, power profile performance
- commit `f7aa9c264bea`, c++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0, RelWithDebInfo
- kosh-server 4.0.0
- each run: a new server, every key written first, 3 s warm-up, 15 s measured
- **main**: 100% of the offered rate, poisson arrivals, 100,000 keys (uniform), 64-byte values, 10% SET, 64 connections
- **kosh-4**: Kosh, 4 threads, on CPUs 0,1,3,6; the generator on CPUs 9,10,11,12,13,14,15

## Every rate

Percentiles come from the histograms of all repeats added together; in brackets, the lowest and highest single run. N/A means that at least one run couldn't state it.

### kosh-4

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 200,000 | 3 | 3 / 0 / 0 | 100% | 58% | – | 34.8 µs (34.8 µs – 35.1 µs) | N/A |

## Who owned the traffic

| Engine | Offered req/s | Share of the commands, by the thread or process that owns the key |
| --- | ---: | --- |
| kosh-4 | 200,000 | 25.0% · 25.0% · 24.6% · 25.4% |

## Every run

| Run | Verdict | Good requests | Generator late (p99) | Server clock, MHz | Why |
| --- | --- | ---: | ---: | ---: | --- |
| 001-kosh-4-200000-r1 | PASS | 100% | 16.8 µs | 1,931 | – |
| 002-kosh-4-200000-r2 | PASS | 100% | 16.5 µs | 1,947 | – |
| 003-kosh-4-200000-r3 | PASS | 100% | 16.6 µs | 1,954 | – |

## Next

Rates that would tell more, as options for `run.py`:

- kosh-4: `--engines kosh-4 --rates 250000`

## Reproduce

```bash
python3 bench/loadlab/run.py repeat-poisson/manifest.json --out NEW_DIR
python3 bench/loadlab/analyze.py repeat-poisson
```

`analysis.json` has the exact command of every server and generator.
