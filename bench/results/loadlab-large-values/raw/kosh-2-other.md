# kosh-2-other

And next to large ones?

## Answer

The target: 99% of all scheduled requests answered rightly within 1 ms of the moment they were due, and at most 0.1% errors.

| Engine | Every run passed at (req/s) | Fails at (req/s) | Notes |
| --- | ---: | ---: | --- |
| kosh-2 | 3,000 | not reached | nothing failed: the real limit is higher |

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
- each run: a new server, every key written first, 3 s warm-up, 15 s measured
- **small**: 306,000 req/s whatever is offered, poisson arrivals, 100,000 keys (uniform), 64-byte values, 10% SET, 64 connections
- **large**: 100% of the offered rate, poisson arrivals, 1,000 keys (uniform), 262,144-byte values, 0% SET, 16 connections; not judged, it is there to disturb the others
- **kosh-2**: Kosh, 2 threads, on CPUs 3,6; the generator on CPUs 9,10,11,12,13,14,15

## Every rate

Percentiles come from the histograms of all repeats added together; in brackets, the lowest and highest single run. N/A means that at least one run couldn't state it.

### kosh-2

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | small p50 | small p99 | large p50 | large p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| 250 | 3 | 3 / 0 / 0 | 99.99% | 98% | – | 66.6 µs (64.5 µs – 68.6 µs) | 242 µs (233 µs – 247 µs) | 166 µs (166 µs – 167 µs) | 414 µs (406 µs – 428 µs) |
| 750 | 3 | 3 / 0 / 0 | 99.95% – 99.99% | 98% | – | 69.1 µs (67.1 µs – 71.2 µs) | 295 µs (293 µs – 299 µs) | 161 µs (160 µs – 162 µs) | 455 µs (451 µs – 463 µs) |
| 1,500 | 3 | 3 / 0 / 0 | 99.89% – 99.95% | 98% | – | 74.2 µs (72.7 µs – 76.8 µs) | 377 µs (365 µs – 395 µs) | 160 µs (158 µs – 162 µs) | 520 µs (504 µs – 545 µs) |
| 3,000 | 3 | 3 / 0 / 0 | 99.86% – 99.88% | 98% | – | 98.8 µs (96.3 µs – 104 µs) | 573 µs (561 µs – 586 µs) | 181 µs (180 µs – 184 µs) | 647 µs (627 µs – 680 µs) |

## Who owned the traffic

| Engine | Offered req/s | Share of the commands, by the thread or process that owns the key |
| --- | ---: | --- |
| kosh-2 | 250 | 99.9% · 0.1% |
| kosh-2 | 750 | 99.8% · 0.2% |
| kosh-2 | 1,500 | 99.5% · 0.5% |
| kosh-2 | 3,000 | 99.0% · 1.0% |

## Every run

| Run | Verdict | Good requests | Generator late (p99) | Server clock, MHz | Why |
| --- | --- | ---: | ---: | ---: | --- |
| kosh-2-other-1/001-kosh-2-3000-r1 | PASS | 99.86% | 14.3 µs | 1,896 | – |
| kosh-2-other-1/002-kosh-2-1500-r1 | PASS | 99.95% | 14.8 µs | 1,926 | – |
| kosh-2-other-1/003-kosh-2-750-r1 | PASS | 99.95% | 14.7 µs | 1,910 | – |
| kosh-2-other-1/004-kosh-2-250-r1 | PASS | 99.99% | 14.4 µs | 1,901 | – |
| kosh-2-other-2/001-kosh-2-750-r1 | PASS | 99.96% | 14.8 µs | 1,908 | – |
| kosh-2-other-2/002-kosh-2-250-r1 | PASS | 99.99% | 14.9 µs | 1,902 | – |
| kosh-2-other-2/003-kosh-2-1500-r1 | PASS | 99.89% | 14.5 µs | 1,899 | – |
| kosh-2-other-2/004-kosh-2-3000-r1 | PASS | 99.86% | 14.2 µs | 1,890 | – |
| kosh-2-other-3/001-kosh-2-3000-r1 | PASS | 99.88% | 14 µs | 1,915 | – |
| kosh-2-other-3/002-kosh-2-250-r1 | PASS | 99.99% | 14.9 µs | 1,902 | – |
| kosh-2-other-3/003-kosh-2-1500-r1 | PASS | 99.94% | 14.5 µs | 1,902 | – |
| kosh-2-other-3/004-kosh-2-750-r1 | PASS | 99.99% | 15 µs | 1,899 | – |

## Next

Rates that would tell more, as options for `run.py`:

- kosh-2: `--engines kosh-2 --rates 3750`

## Reproduce

```bash
python3 bench/loadlab/run.py kosh-2-other-1/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py kosh-2-other-2/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py kosh-2-other-3/manifest.json --out NEW_DIR
python3 bench/loadlab/analyze.py kosh-2-other-1 kosh-2-other-2 kosh-2-other-3
```

`analysis.json` has the exact command of every server and generator.
