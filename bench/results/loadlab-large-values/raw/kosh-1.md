# kosh-1

And next to large ones?

## Answer

The target: 99% of all scheduled requests answered rightly within 1 ms of the moment they were due, and at most 0.1% errors.

| Engine | Every run passed at (req/s) | Fails at (req/s) | Notes |
| --- | ---: | ---: | --- |
| kosh-1 | 1,500 | 3,000 | – |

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
- **small**: 220,000 req/s whatever is offered, poisson arrivals, 100,000 keys (uniform), 64-byte values, 10% SET, 64 connections
- **large**: 100% of the offered rate, poisson arrivals, 1,000 keys (uniform), 262,144-byte values, 0% SET, 16 connections; not judged, it is there to disturb the others
- **kosh-1**: Kosh, 1 thread, on CPUs 6; the generator on CPUs 9,10,11,12,13,14,15

## Every rate

Percentiles come from the histograms of all repeats added together; in brackets, the lowest and highest single run. N/A means that at least one run couldn't state it.

### kosh-1

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | small p50 | small p99 | large p50 | large p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| 250 | 3 | 3 / 0 / 0 | 99.97% – 99.98% | 100% | – | 151 µs (148 µs – 153 µs) | 418 µs (414 µs – 424 µs) | 283 µs (281 µs – 287 µs) | 582 µs (573 µs – 586 µs) |
| 750 | 3 | 3 / 0 / 0 | 99.94% – 99.98% | 100% | – | 215 µs (211 µs – 220 µs) | 610 µs (598 µs – 618 µs) | 369 µs (362 µs – 375 µs) | 782 µs (766 µs – 795 µs) |
| 1,500 | 3 | 3 / 0 / 0 | 99.72% – 99.73% | 100% | – | 291 µs (285 µs – 295 µs) | 836 µs (831 µs – 840 µs) | 467 µs (461 µs – 473 µs) | 1.07 ms (1.07 ms – 1.08 ms) |
| 3,000 | 3 | 0 / 3 / 0 | 94.06% – 94.90% | 100% | server | 469 µs (461 µs – 477 µs) | 1.35 ms (1.34 ms – 1.37 ms) | 705 µs (692 µs – 717 µs) | 1.69 ms (1.65 ms – 1.7 ms) |

## Every run

| Run | Verdict | Good requests | Generator late (p99) | Server clock, MHz | Why |
| --- | --- | ---: | ---: | ---: | --- |
| kosh-1-1/001-kosh-1-3000-r1 | FAIL | 94.40% | 11.4 µs | 1,817 | small: 94.40% good |
| kosh-1-1/002-kosh-1-1500-r1 | PASS | 99.72% | 9.54 µs | 1,820 | – |
| kosh-1-1/003-kosh-1-750-r1 | PASS | 99.97% | 9.92 µs | 1,852 | – |
| kosh-1-1/004-kosh-1-250-r1 | PASS | 99.98% | 10.2 µs | 1,891 | – |
| kosh-1-2/001-kosh-1-750-r1 | PASS | 99.98% | 9.86 µs | 1,841 | – |
| kosh-1-2/002-kosh-1-250-r1 | PASS | 99.97% | 10 µs | 1,894 | – |
| kosh-1-2/003-kosh-1-1500-r1 | PASS | 99.73% | 9.6 µs | 1,820 | – |
| kosh-1-2/004-kosh-1-3000-r1 | FAIL | 94.06% | 11.5 µs | 1,820 | small: 94.07% good |
| kosh-1-3/001-kosh-1-3000-r1 | FAIL | 94.90% | 11.2 µs | 1,819 | small: 94.91% good |
| kosh-1-3/002-kosh-1-250-r1 | PASS | 99.98% | 10 µs | 1,889 | – |
| kosh-1-3/003-kosh-1-1500-r1 | PASS | 99.73% | 9.6 µs | 1,849 | – |
| kosh-1-3/004-kosh-1-750-r1 | PASS | 99.94% | 9.92 µs | 1,823 | – |

## Next

Rates that would tell more, as options for `run.py`:

- kosh-1: `--engines kosh-1 --rates 2120`

## Reproduce

```bash
python3 bench/loadlab/run.py kosh-1-1/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py kosh-1-2/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py kosh-1-3/manifest.json --out NEW_DIR
python3 bench/loadlab/analyze.py kosh-1-1 kosh-1-2 kosh-1-3
```

`analysis.json` has the exact command of every server and generator.
