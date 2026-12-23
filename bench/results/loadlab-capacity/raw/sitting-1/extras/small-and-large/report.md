# small-and-large

Do large values delay the small class's generator?

## Answer

The target: 99% of all scheduled requests answered rightly within 5 ms of the moment they were due, and at most 0.1% errors.

| Engine | Every run passed at (req/s) | Fails at (req/s) | Notes |
| --- | ---: | ---: | --- |
| kosh-4 | 100,000 | not reached | nothing failed: the real limit is higher |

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
- each run: a new server, every key written first, 1 s warm-up, 10 s measured
- **small**: 100% of the offered rate, poisson arrivals, 100,000 keys (uniform), 64-byte values, 10% SET, 64 connections
- **large**: 400 req/s whatever is offered, poisson arrivals, 1,000 keys (uniform), 262,144-byte values, 0% SET, 8 connections; not judged, it is there to disturb the others
- **kosh-4**: Kosh, 4 threads, on CPUs 0,1,3,6; the generator on CPUs 9,10,11,12,13,14,15

## Every rate

Percentiles come from the histograms of all repeats added together; in brackets, the lowest and highest single run. N/A means that at least one run couldn't state it.

### kosh-4

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | small p50 | small p99 | large p50 | large p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| 100,000 | 3 | 3 / 0 / 0 | 100% | 36% | – | 27.4 µs (27.4 µs – 27.5 µs) | 87.6 µs (86.5 µs – 89.1 µs) | 143 µs (142 µs – 143 µs) | 303 µs (228 µs – 348 µs) |

## Who owned the traffic

| Engine | Offered req/s | Share of the commands, by the thread or process that owns the key |
| --- | ---: | --- |
| kosh-4 | 100,000 | 25.0% · 24.8% · 25.2% · 25.0% |

## Every run

| Run | Verdict | Good requests | Generator late (p99) | Server clock, MHz | Why |
| --- | --- | ---: | ---: | ---: | --- |
| 001-kosh-4-100000-r1 | PASS | 100% | 7.97 µs | 1,971 | – |
| 002-kosh-4-100000-r2 | PASS | 100% | 7.84 µs | 1,917 | – |
| 003-kosh-4-100000-r3 | PASS | 100% | 7.93 µs | 1,971 | – |

## Next

Rates that would tell more, as options for `run.py`:

- kosh-4: `--engines kosh-4 --rates 125000`

## Reproduce

```bash
python3 bench/loadlab/run.py small-and-large/manifest.json --out NEW_DIR
python3 bench/loadlab/analyze.py small-and-large
```

`analysis.json` has the exact command of every server and generator.
