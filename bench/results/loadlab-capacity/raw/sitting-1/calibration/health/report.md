# health

Does this machine freeze or get in the way today?

## Answer

The target: 99% of all scheduled requests answered rightly within 5 ms of the moment they were due, and at most 0.1% errors.

| Engine | Every run passed at (req/s) | Fails at (req/s) | Notes |
| --- | ---: | ---: | --- |
| kosh-1 | 1,000 | not reached | fewer than 3 repeats at some rates: a first look, not a result; nothing failed: the real limit is higher |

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
- each run: a new server, every key written first, 2 s warm-up, 120 s measured
- **main**: 100% of the offered rate, constant arrivals, 100,000 keys (uniform), 64-byte values, 10% SET, 8 connections
- **kosh-1**: Kosh, 1 thread, on CPUs 6; the generator on CPUs 9,10,11,12,13,14,15

## Every rate

Percentiles come from the histograms of all repeats added together; in brackets, the lowest and highest single run. N/A means that at least one run couldn't state it.

### kosh-1

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 1,000 | 1 | 1 / 0 / 0 | 100% | 1% | – | 13.2 µs | 20.5 µs |

## Every run

| Run | Verdict | Good requests | Generator late (p99) | Server clock, MHz | Why |
| --- | --- | ---: | ---: | ---: | --- |
| 001-kosh-1-1000-r1 | PASS | 100% | 131 ns | 2,508 | – |

## Next

Rates that would tell more, as options for `run.py`:

- kosh-1: `--engines kosh-1 --rates 1250`

## Reproduce

```bash
python3 bench/loadlab/run.py health/manifest.json --out NEW_DIR
python3 bench/loadlab/analyze.py health
```

`analysis.json` has the exact command of every server and generator.
