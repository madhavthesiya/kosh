# threads-3-generator-6

Is the server or the generator the limit?

## Answer

The target: 99% of all scheduled requests answered rightly within 5 ms of the moment they were due, and at most 0.1% errors.

| Engine | Every run passed at (req/s) | Fails at (req/s) | Notes |
| --- | ---: | ---: | --- |
| kosh-3 | 558,000 | not reached | fewer than 3 repeats at some rates: a first look, not a result; undecided: 587,000, 617,000, 756,000; nothing failed: the real limit is higher |

The real limit is between the two rates. An inconclusive run counts for neither.

## Conditions

- Intel(R) Core(TM) Ultra 5 125H, kernel 7.0.0-30-generic, no virtual machine
- SMT off, turbo on, power profile performance
- commit `018ebffb965d`, c++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0, RelWithDebInfo
- kosh-server 4.0.0
- each run: a new server, every key written first, 2 s warm-up, 8 s measured
- **main**: 100% of the offered rate, poisson arrivals, 100,000 keys (uniform), 64-byte values, 10% SET, 64 connections
- **kosh-3**: Kosh, 3 threads, on CPUs 1,3,6; the generator on CPUs 9,10,11,12,13,14,15

## Every rate

Percentiles come from the histograms of all repeats added together; in brackets, the lowest and highest single run. N/A means that at least one run couldn't state it.

### kosh-3

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 150,000 | 1 | 1 / 0 / 0 | 100% | 55% | – | 27.5 µs | N/A |
| 225,000 | 1 | 1 / 0 / 0 | 100% | 71% | – | 31.1 µs | N/A |
| 336,000 | 1 | 1 / 0 / 0 | 100% | 89% | – | 44.5 µs | N/A |
| 504,000 | 1 | 1 / 0 / 0 | 100% | 100% | – | 184 µs | 672 µs |
| 558,000 | 3 | 3 / 0 / 0 | 99.99% – 100% | 100% | – | 276 µs (256 µs – 291 µs) | N/A |
| 587,000 | 3 | 1 / 0 / 2 | 94.42% – 100% | 100% | unclear: server and generator both | 309 µs (281 µs – 330 µs) | N/A |
| 617,000 | 1 | 0 / 0 / 1 | 89.94% | 100% | unclear: server and generator both | 436 µs | N/A |
| 756,000 | 1 | 0 / 0 / 1 | 21.83% | 100% | unclear: server and generator both | N/A | N/A |

## Who owned the traffic

| Engine | Offered req/s | Share of the commands, by the thread or process that owns the key |
| --- | ---: | --- |
| kosh-3 | 150,000 | 31.6% · 34.2% · 34.2% |
| kosh-3 | 225,000 | 31.6% · 34.2% · 34.2% |
| kosh-3 | 336,000 | 31.6% · 34.2% · 34.1% |
| kosh-3 | 504,000 | 31.6% · 34.3% · 34.1% |
| kosh-3 | 558,000 | 31.6% · 34.3% · 34.1% |
| kosh-3 | 587,000 | 31.6% · 34.3% · 34.1% |
| kosh-3 | 617,000 | 31.6% · 34.3% · 34.1% |
| kosh-3 | 756,000 | 31.6% · 34.3% · 34.1% |

## Every run

| Run | Verdict | Good requests | Generator late (p99) | Server clock, MHz | Why |
| --- | --- | ---: | ---: | ---: | --- |
| round-1/001-kosh-3-504000-r1 | PASS | 100% | 47.6 µs | 1,599 | – |
| round-1/002-kosh-3-336000-r1 | PASS | 100% | 17.2 µs | 1,826 | – |
| round-1/003-kosh-3-225000-r1 | PASS | 100% | 10.8 µs | 1,934 | – |
| round-1/004-kosh-3-150000-r1 | PASS | 100% | 7.62 µs | 1,989 | – |
| round-2/001-kosh-3-756000-r1 | INCONCLUSIVE | 21.83% | 403 ms | 1,521 | missed the target, but the generator was late itself |
| round-3/001-kosh-3-617000-r1 | INCONCLUSIVE | 89.94% | 47.7 ms | 1,483 | missed the target, but the generator was late itself |
| round-4/001-kosh-3-558000-r1 | PASS | 99.99% | 819 µs | 1,524 | – |
| round-5/001-kosh-3-587000-r1 | INCONCLUSIVE | 94.42% | 26.5 ms | 1,518 | missed the target, but the generator was late itself |
| round-6/001-kosh-3-587000-r1 | INCONCLUSIVE | 97.16% | 8.85 ms | 1,499 | missed the target, but the generator was late itself |
| round-6/002-kosh-3-558000-r1 | PASS | 100% | 95.7 µs | 1,509 | – |
| round-7/001-kosh-3-587000-r1 | PASS | 100% | 67.1 µs | 1,567 | – |
| round-7/002-kosh-3-558000-r1 | PASS | 100% | 61.4 µs | 1,522 | – |

## Next

Rates that would tell more, as options for `run.py`:

- kosh-3: `--engines kosh-3 --rates 698000`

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
