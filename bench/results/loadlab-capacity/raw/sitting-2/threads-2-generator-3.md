# threads-2-generator-3

Is the server or the generator the limit?

## Answer

The target: 99% of all scheduled requests answered rightly within 5 ms of the moment they were due, and at most 0.1% errors.

| Engine | Every run passed at (req/s) | Fails at (req/s) | Notes |
| --- | ---: | ---: | --- |
| kosh-2 | 504,000 | not reached | fewer than 3 repeats at some rates: a first look, not a result; undecided: 530,000, 795,000, 879,000; nothing failed: the real limit is higher |

The real limit is between the two rates. An inconclusive run counts for neither.

## Conditions

- Intel(R) Core(TM) Ultra 5 125H, kernel 7.0.0-30-generic, no virtual machine
- SMT off, turbo on, power profile performance
- commit `018ebffb965d`, c++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0, RelWithDebInfo
- kosh-server 4.0.0
- each run: a new server, every key written first, 2 s warm-up, 8 s measured
- **main**: 100% of the offered rate, poisson arrivals, 100,000 keys (uniform), 64-byte values, 10% SET, 64 connections
- **kosh-2**: Kosh, 2 threads, on CPUs 3,6; the generator on CPUs 9,10,11,12,13,14,15

## Every rate

Percentiles come from the histograms of all repeats added together; in brackets, the lowest and highest single run. N/A means that at least one run couldn't state it.

### kosh-2

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 353,000 | 1 | 1 / 0 / 0 | 100% | 96% | – | 73.7 µs | N/A |
| 433,000 | 1 | 1 / 0 / 0 | 100% | 99% | – | 151 µs | N/A |
| 479,000 | 1 | 1 / 0 / 0 | 100% | 100% | – | 231 µs | N/A |
| 504,000 | 3 | 3 / 0 / 0 | 100% | 100% | – | 313 µs (299 µs – 336 µs) | N/A |
| 530,000 | 3 | 0 / 0 / 3 | 65.60% – 96.20% | 100% | unclear: server and generator both | N/A | N/A |
| 795,000 | 1 | 0 / 0 / 1 | 0.00% | 100% | unclear: server and generator both | N/A | N/A |
| 879,000 | 1 | 0 / 0 / 1 | 0.00% | 100% | unclear: server and generator both | N/A | N/A |

## Who owned the traffic

| Engine | Offered req/s | Share of the commands, by the thread or process that owns the key |
| --- | ---: | --- |
| kosh-2 | 353,000 | 49.7% · 50.3% |
| kosh-2 | 433,000 | 49.7% · 50.3% |
| kosh-2 | 479,000 | 49.7% · 50.3% |
| kosh-2 | 504,000 | 49.7% · 50.3% |
| kosh-2 | 530,000 | 49.7% · 50.3% |
| kosh-2 | 795,000 | 49.7% · 50.3% |
| kosh-2 | 879,000 | 49.7% · 50.3% |

## Every run

| Run | Verdict | Good requests | Generator late (p99) | Server clock, MHz | Why |
| --- | --- | ---: | ---: | ---: | --- |
| round-1/001-kosh-2-879000-r1 | INCONCLUSIVE | 0.00% | 6.64 s | 1,974 | missed the target, but the generator was late itself |
| round-1/002-kosh-2-795000-r1 | INCONCLUSIVE | 0.00% | 5.1 s | 1,987 | missed the target, but the generator was late itself |
| round-2/001-kosh-2-530000-r1 | INCONCLUSIVE | 96.20% | 6.03 ms | 1,999 | missed the target, but the generator was late itself |
| round-3/001-kosh-2-353000-r1 | PASS | 100% | 32.4 µs | 1,966 | – |
| round-4/001-kosh-2-433000-r1 | PASS | 100% | 60.7 µs | 1,976 | – |
| round-5/001-kosh-2-479000-r1 | PASS | 100% | 136 µs | 1,975 | – |
| round-6/001-kosh-2-504000-r1 | PASS | 100% | 598 µs | 1,968 | – |
| round-7/001-kosh-2-530000-r1 | INCONCLUSIVE | 65.61% | 200 ms | 1,968 | missed the target, but the generator was late itself |
| round-7/002-kosh-2-504000-r1 | PASS | 100% | 369 µs | 1,983 | – |
| round-8/001-kosh-2-504000-r1 | PASS | 100% | 440 µs | 1,979 | – |
| round-8/002-kosh-2-530000-r1 | INCONCLUSIVE | 65.60% | 164 ms | 1,974 | missed the target, but the generator was late itself |

## Next

Rates that would tell more, as options for `run.py`:

- kosh-2: `--engines kosh-2 --rates 630000`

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
python3 bench/loadlab/analyze.py round-1 round-2 round-3 round-4 round-5 round-6 round-7 round-8
```

`analysis.json` has the exact command of every server and generator.
