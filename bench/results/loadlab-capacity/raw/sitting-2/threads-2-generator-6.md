# threads-2-generator-6

Is the server or the generator the limit?

## Answer

The target: 99% of all scheduled requests answered rightly within 5 ms of the moment they were due, and at most 0.1% errors.

| Engine | Every run passed at (req/s) | Fails at (req/s) | Notes |
| --- | ---: | ---: | --- |
| kosh-2 | 795,000 | 879,000 | fewer than 3 repeats at some rates: a first look, not a result; undecided: 836,000 |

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
| 100,000 | 1 | 1 / 0 / 0 | 100% | 50% | – | 22.8 µs | N/A |
| 150,000 | 1 | 1 / 0 / 0 | 100% | 66% | – | 25.3 µs | N/A |
| 224,000 | 1 | 1 / 0 / 0 | 100% | 82% | – | 30.7 µs | N/A |
| 336,000 | 1 | 1 / 0 / 0 | 100% | 95% | – | 51.2 µs | 147 µs |
| 504,000 | 1 | 1 / 0 / 0 | 100% | 100% | – | 179 µs | 532 µs |
| 756,000 | 1 | 1 / 0 / 0 | 99.93% | 100% | – | 469 µs | 2.02 ms |
| 795,000 | 3 | 3 / 0 / 0 | 99.92% – 99.93% | 100% | – | 639 µs (618 µs – 664 µs) | 3.08 ms (2.95 ms – 3.18 ms) |
| 836,000 | 3 | 2 / 1 / 0 | 98.76% – 99.83% | 100% | server | 717 µs (659 µs – 778 µs) | 4.11 ms (3.18 ms – 5.41 ms) |
| 879,000 | 3 | 1 / 2 / 0 | 97.64% – 99.11% | 100% | server | 897 µs (856 µs – 954 µs) | 5.57 ms (4.85 ms – 6.72 ms) |
| 924,000 | 2 | 0 / 1 / 1 | 86.78% – 96.78% | 100% | server; unclear: server and generator both | 1.2 ms (1.14 ms – 1.27 ms) | N/A |
| 1,130,000 | 1 | 0 / 1 / 0 | 68.22% | 100% | server | 3.05 ms | 26.1 ms |

## Who owned the traffic

| Engine | Offered req/s | Share of the commands, by the thread or process that owns the key |
| --- | ---: | --- |
| kosh-2 | 100,000 | 49.7% · 50.3% |
| kosh-2 | 150,000 | 49.7% · 50.3% |
| kosh-2 | 224,000 | 49.7% · 50.3% |
| kosh-2 | 336,000 | 49.7% · 50.3% |
| kosh-2 | 504,000 | 49.7% · 50.3% |
| kosh-2 | 756,000 | 49.7% · 50.3% |
| kosh-2 | 795,000 | 49.7% · 50.3% |
| kosh-2 | 836,000 | 49.7% · 50.3% |
| kosh-2 | 879,000 | 49.7% · 50.3% |
| kosh-2 | 924,000 | 49.7% · 50.3% |
| kosh-2 | 1,130,000 | 49.7% · 50.3% |

## Every run

| Run | Verdict | Good requests | Generator late (p99) | Server clock, MHz | Why |
| --- | --- | ---: | ---: | ---: | --- |
| round-1/001-kosh-2-336000-r1 | PASS | 100% | 11.1 µs | 1,996 | – |
| round-1/002-kosh-2-224000-r1 | PASS | 100% | 9.02 µs | 1,969 | – |
| round-1/003-kosh-2-150000-r1 | PASS | 100% | 7.1 µs | 1,980 | – |
| round-1/004-kosh-2-100000-r1 | PASS | 100% | 6.08 µs | 1,974 | – |
| round-2/001-kosh-2-504000-r1 | PASS | 100% | 13.9 µs | 1,974 | – |
| round-3/001-kosh-2-756000-r1 | PASS | 99.93% | 21.2 µs | 1,981 | – |
| round-4/001-kosh-2-1130000-r1 | FAIL | 68.22% | 70.7 µs | 1,977 | 68.23% good |
| round-5/001-kosh-2-924000-r1 | FAIL | 96.78% | 33.5 µs | 1,949 | 96.79% good |
| round-6/001-kosh-2-836000-r1 | PASS | 99.83% | 26.2 µs | 1,947 | – |
| round-7/001-kosh-2-879000-r1 | PASS | 99.11% | 28.7 µs | 1,963 | – |
| round-8/001-kosh-2-879000-r1 | FAIL | 98.98% | 31.4 µs | 1,964 | 98.99% good |
| round-8/002-kosh-2-924000-r1 | INCONCLUSIVE | 86.78% | 44.3 ms | 1,924 | missed the target, but the generator was late itself |
| round-9/001-kosh-2-836000-r1 | FAIL | 98.76% | 43.5 µs | 1,916 | 98.77% good |
| round-9/002-kosh-2-879000-r1 | FAIL | 97.64% | 48.6 µs | 1,959 | 97.64% good |
| round-10/001-kosh-2-795000-r1 | PASS | 99.92% | 27.4 µs | 1,938 | – |
| round-11/001-kosh-2-795000-r1 | PASS | 99.92% | 25 µs | 1,966 | – |
| round-11/002-kosh-2-836000-r1 | PASS | 99.75% | 36.6 µs | 1,943 | – |
| round-12/001-kosh-2-795000-r1 | PASS | 99.93% | 23.6 µs | 1,974 | – |

## Next

Rates that would tell more, as options for `run.py`:

- kosh-2: `--engines kosh-2 --rates 836000`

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
python3 bench/loadlab/run.py round-12/manifest.json --out NEW_DIR
python3 bench/loadlab/analyze.py round-1 round-2 round-3 round-4 round-5 round-6 round-7 round-8 round-9 round-10 round-11 round-12
```

`analysis.json` has the exact command of every server and generator.
