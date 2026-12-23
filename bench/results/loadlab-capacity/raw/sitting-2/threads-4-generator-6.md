# threads-4-generator-6

Is the server or the generator the limit?

## Answer

The target: 99% of all scheduled requests answered rightly within 5 ms of the moment they were due, and at most 0.1% errors.

| Engine | Every run passed at (req/s) | Fails at (req/s) | Notes |
| --- | ---: | ---: | --- |
| kosh-4 | 471,000 | not reached | fewer than 3 repeats at some rates: a first look, not a result; undecided: 496,000, 522,000, 549,000, 672,000; nothing failed: the real limit is higher |

The real limit is between the two rates. An inconclusive run counts for neither.

## Conditions

- Intel(R) Core(TM) Ultra 5 125H, kernel 7.0.0-30-generic, no virtual machine
- SMT off, turbo on, power profile performance
- commit `018ebffb965d`, c++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0, RelWithDebInfo
- kosh-server 4.0.0
- each run: a new server, every key written first, 2 s warm-up, 8 s measured
- **main**: 100% of the offered rate, poisson arrivals, 100,000 keys (uniform), 64-byte values, 10% SET, 64 connections
- **kosh-4**: Kosh, 4 threads, on CPUs 0,1,3,6; the generator on CPUs 9,10,11,12,13,14,15

## Every rate

Percentiles come from the histograms of all repeats added together; in brackets, the lowest and highest single run. N/A means that at least one run couldn't state it.

### kosh-4

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 200,000 | 1 | 1 / 0 / 0 | 100% | 60% | – | 33 µs | N/A |
| 300,000 | 1 | 1 / 0 / 0 | 99.99% | 78% | – | 43.5 µs | N/A |
| 448,000 | 1 | 1 / 0 / 0 | 99.99% | 95% | – | 98.3 µs | N/A |
| 471,000 | 3 | 3 / 0 / 0 | 99.99% | 96% | – | 96.8 µs (85.5 µs – 105 µs) | N/A |
| 496,000 | 3 | 2 / 0 / 1 | 98.07% – 100% | 98% | unclear: server and generator both | 160 µs (157 µs – 162 µs) | N/A |
| 522,000 | 3 | 2 / 0 / 1 | 95.11% – 99.99% | 99% | unclear: server and generator both | 208 µs (196 µs – 223 µs) | N/A |
| 549,000 | 3 | 0 / 0 / 3 | 83.70% – 92.57% | 100% | unclear: server and generator both | 266 µs (202 µs – 317 µs) | N/A |
| 672,000 | 1 | 0 / 0 / 1 | 56.29% | 99% | unclear: server and generator both | N/A | N/A |

## Who owned the traffic

| Engine | Offered req/s | Share of the commands, by the thread or process that owns the key |
| --- | ---: | --- |
| kosh-4 | 200,000 | 25.0% · 24.9% · 24.7% · 25.4% |
| kosh-4 | 300,000 | 25.0% · 24.9% · 24.6% · 25.4% |
| kosh-4 | 448,000 | 25.0% · 25.0% · 24.6% · 25.3% |
| kosh-4 | 471,000 | 25.1% · 25.0% · 24.6% · 25.3% |
| kosh-4 | 496,000 | 25.0% · 25.0% · 24.6% · 25.3% |
| kosh-4 | 522,000 | 25.0% · 25.0% · 24.6% · 25.3% |
| kosh-4 | 549,000 | 25.0% · 25.0% · 24.6% · 25.3% |
| kosh-4 | 672,000 | 25.1% · 25.0% · 24.6% · 25.3% |

## Every run

| Run | Verdict | Good requests | Generator late (p99) | Server clock, MHz | Why |
| --- | --- | ---: | ---: | ---: | --- |
| round-1/001-kosh-4-672000-r1 | INCONCLUSIVE | 56.29% | 654 ms | 1,714 | missed the target, but the generator was late itself |
| round-1/002-kosh-4-448000-r1 | PASS | 99.99% | 61.7 µs | 1,521 | – |
| round-1/003-kosh-4-300000-r1 | PASS | 99.99% | 18.7 µs | 1,716 | – |
| round-1/004-kosh-4-200000-r1 | PASS | 100% | 11.7 µs | 1,879 | – |
| round-2/001-kosh-4-549000-r1 | INCONCLUSIVE | 85.25% | 51.6 ms | 1,418 | missed the target, but the generator was late itself |
| round-3/001-kosh-4-496000-r1 | PASS | 100% | 214 µs | 1,489 | – |
| round-4/001-kosh-4-522000-r1 | PASS | 99.99% | 446 µs | 1,480 | – |
| round-5/001-kosh-4-522000-r1 | PASS | 99.99% | 623 µs | 1,448 | – |
| round-5/002-kosh-4-549000-r1 | INCONCLUSIVE | 92.57% | 21.9 ms | 1,469 | missed the target, but the generator was late itself |
| round-6/001-kosh-4-549000-r1 | INCONCLUSIVE | 83.70% | 55.8 ms | 1,477 | missed the target, but the generator was late itself |
| round-6/002-kosh-4-522000-r1 | INCONCLUSIVE | 95.11% | 26.5 ms | 1,454 | missed the target, but the generator was late itself |
| round-7/001-kosh-4-496000-r1 | PASS | 99.99% | 134 µs | 1,500 | – |
| round-8/001-kosh-4-496000-r1 | INCONCLUSIVE | 98.07% | 8.85 ms | 1,528 | missed the target, but the generator was late itself |
| round-9/001-kosh-4-471000-r1 | PASS | 99.99% | 70.7 µs | 1,589 | – |
| round-10/001-kosh-4-471000-r1 | PASS | 99.99% | 41.7 µs | 1,640 | – |
| round-11/001-kosh-4-471000-r1 | PASS | 99.99% | 67.6 µs | 1,564 | – |

## Next

Rates that would tell more, as options for `run.py`:

- kosh-4: `--engines kosh-4 --rates 589000`

## Reproduce

```bash
python3 bench/loadlab/run.py round-1/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-2/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-3/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-4/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-5/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-6/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-7/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-8/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-9/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-10/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-11/manifest.json --out NEW_DIR
python3 bench/loadlab/analyze.py round-1 round-2 round-3 round-4 round-5 round-6 round-7 round-8 round-9 round-10 round-11
```

`analysis.json` has the exact command of every server and generator.
