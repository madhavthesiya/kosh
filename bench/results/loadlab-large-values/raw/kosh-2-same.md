# kosh-2-same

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
| 250 | 3 | 3 / 0 / 0 | 99.96% – 99.99% | 98% | – | 68.1 µs (67.6 µs – 68.1 µs) | 264 µs (262 µs – 266 µs) | 195 µs (195 µs – 196 µs) | 403 µs (399 µs – 408 µs) |
| 750 | 3 | 3 / 0 / 0 | 99.92% – 99.98% | 99% | – | 79.4 µs (76.8 µs – 80.4 µs) | 358 µs (350 µs – 362 µs) | 197 µs (195 µs – 198 µs) | 487 µs (481 µs – 496 µs) |
| 1,500 | 3 | 3 / 0 / 0 | 99.96% – 99.98% | 99% | – | 97.8 µs (94.7 µs – 101 µs) | 463 µs (459 µs – 467 µs) | 209 µs (205 µs – 213 µs) | 594 µs (590 µs – 598 µs) |
| 3,000 | 3 | 3 / 0 / 0 | 99.76% – 99.82% | 99% | – | 165 µs (162 µs – 167 µs) | 729 µs (725 µs – 741 µs) | 281 µs (276 µs – 285 µs) | 844 µs (823 µs – 864 µs) |

## Who owned the traffic

| Engine | Offered req/s | Share of the commands, by the thread or process that owns the key |
| --- | ---: | --- |
| kosh-2 | 250 | 100.0% · 0.0% |
| kosh-2 | 750 | 100.0% · 0.0% |
| kosh-2 | 1,500 | 100.0% · 0.0% |
| kosh-2 | 3,000 | 100.0% · 0.0% |

## Every run

| Run | Verdict | Good requests | Generator late (p99) | Server clock, MHz | Why |
| --- | --- | ---: | ---: | ---: | --- |
| kosh-2-same-1/001-kosh-2-3000-r1 | PASS | 99.81% | 14 µs | 1,902 | – |
| kosh-2-same-1/002-kosh-2-1500-r1 | PASS | 99.96% | 14.8 µs | 1,908 | – |
| kosh-2-same-1/003-kosh-2-750-r1 | PASS | 99.96% | 14.7 µs | 1,910 | – |
| kosh-2-same-1/004-kosh-2-250-r1 | PASS | 99.96% | 15 µs | 1,905 | – |
| kosh-2-same-2/001-kosh-2-750-r1 | PASS | 99.92% | 14.8 µs | 1,919 | – |
| kosh-2-same-2/002-kosh-2-250-r1 | PASS | 99.99% | 14.7 µs | 1,905 | – |
| kosh-2-same-2/003-kosh-2-1500-r1 | PASS | 99.98% | 14.5 µs | 1,900 | – |
| kosh-2-same-2/004-kosh-2-3000-r1 | PASS | 99.76% | 14 µs | 1,898 | – |
| kosh-2-same-3/001-kosh-2-3000-r1 | PASS | 99.82% | 13.9 µs | 1,900 | – |
| kosh-2-same-3/002-kosh-2-250-r1 | PASS | 99.99% | 14.8 µs | 1,896 | – |
| kosh-2-same-3/003-kosh-2-1500-r1 | PASS | 99.96% | 14.3 µs | 1,912 | – |
| kosh-2-same-3/004-kosh-2-750-r1 | PASS | 99.98% | 14.9 µs | 1,922 | – |

## Next

Rates that would tell more, as options for `run.py`:

- kosh-2: `--engines kosh-2 --rates 3750`

## Reproduce

```bash
python3 bench/loadlab/run.py kosh-2-same-1/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py kosh-2-same-2/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py kosh-2-same-3/manifest.json --out NEW_DIR
python3 bench/loadlab/analyze.py kosh-2-same-1 kosh-2-same-2 kosh-2-same-3
```

`analysis.json` has the exact command of every server and generator.
