# Hot keys: does the busiest thread decide the capacity?

Kosh gives every key one owner thread. If a few keys get most of the requests, one thread gets most of the commands. This study measures what that costs, on one laptop with native Linux, on the night of 2026-12-23, with [`skew.py`](../../loadlab/skew.py). The hypotheses and the rules were [committed](https://github.com/madhavthesiya/kosh/pull/25) before the first run.

## Results

**Hot keys didn't lower the capacity of Kosh with 2 threads,** though one thread ran up to 74% of the commands. Capacity here: the highest rate at which 99% of all requests are answered within the target.

| Target | Keys | Busiest thread's share | All 3 runs passed at | Failed at | If that share decided it |
|---|---|---:|---:|---:|---:|
| 1 ms | uniform | 50% | 612,000 req/s | 650,000 | |
| | Zipf 1.5 | 62% | 650,000 | 684,000 | 494,000 to 525,000 |
| | Zipf 2.0 | 74% | 650,000 | 684,000 | 412,000 to 438,000 |
| 5 ms | uniform | 50% | 880,000 | 950,000 | |
| | Zipf 1.5 | 62% | 999,000 | 1,050,000 | 710,000 to 767,000 |
| | Zipf 2.0 | 74% | 999,000 | 1,100,000 (at 1,050,000, 1 of 3 failed) | 593,000 to 640,000 |

**When the hot keys changed owners in the middle of a run, nothing happened.** At 80% of the capacity, no second of any run fell below 99.8% good requests after the change, with Kosh or with 2 Redis processes (3 runs each).

**What it does to 2 Redis processes isn't known yet.** They were to be the comparison, but the [load generator reached its own limit first](#the-comparison-with-2-redis-processes-failed).

## What this says about the hypotheses

| Hypothesis | Outcome |
|---|---|
| **H1:** the capacity falls as the busiest owner's share of the commands grows | **Wrong for Kosh.** At Zipf 2.0 it took at least 1.48 times what H1 allows. For 2 Redis processes: undecided |
| **H2:** Kosh loses less than H1 says, because reading, parsing and writing stay on the connection's thread | Fits: it lost nothing. The reason itself wasn't measured |

The CPU time doesn't settle it: both threads were 100% busy at these rates with every kind of keys, as a flooded event loop always is. A profile of the busiest thread would show where its time goes.

## Why did hot keys make it faster?

Not known. On one CPU there is no other owner, so skew should change nothing. But at the 1 ms target:

| One CPU | Uniform | Zipf 1.5 | Zipf 2.0 |
|---|---:|---:|---:|
| Kosh, passed at / failed at | 413,000 / 440,000 | 612,000 / 644,000 | 612,000 / 644,000 |
| Kosh, server clock at the passing rate | about 1,820 MHz | 2,000 | 2,000 |
| Redis 8.10.3 | 387,000 / 413,000 | 387,000 / 440,000 | 413,000 / 440,000 |

- **The clock explains only a part.** It was 10% higher with hot keys, and the capacity 48%.
- **A likely cause is the CPU cache.** With uniform keys nearly every request needs another part of memory; with Zipf 2.0 one key gets 61% of the requests. That would mean that Kosh waits for memory more than Redis does with uniform keys. A test for it is planned: uniform traffic over so few keys that all fit in the cache.

So hot keys have two effects here, a slower one that H1 describes and a faster one that it doesn't. **The table above shows their sum.** The loss from an uneven load may be larger than it looks.

## The comparison with 2 Redis processes failed

| Target | Uniform | Zipf 1.5 | Zipf 2.0 |
|---|---:|---:|---:|
| 1 ms, all 3 runs passed at | 1,100,000 | 826,000 | 727,000 |
| 5 ms, all 3 runs passed at | 1,240,000 | 900,000 | 773,000 |

**These are only lower bounds, and the drop may be the generator's, not Redis's.** Above these rates the generator was late itself. Each of its 6 threads had connections of only one of the two servers, so with hot keys three threads carried most of the traffic. Three runs at 986,000 req/s all ended with exactly 53.31% good requests, and 53.3% is what remains if only the two busiest generator threads fall behind.

The analysis didn't count these runs against Redis. The generator is [fixed](https://github.com/madhavthesiya/kosh/pull/26), and these runs will be repeated in the next sitting. Until then this page can't say whether Kosh handles hot keys better or worse than 2 Redis processes.

## The checks

| Check | Pass mark | Measured | |
|---|---|---|---|
| Health: generator lateness | max < 5 ms, p99 < 500 µs | 2.0 µs, 263 ns | PASS |
| Health: request p99 | < 500 µs | 28.9 µs | PASS |
| Repeat: p99 of 5 identical runs | all stated, within 10% | 44.3 to 44.5 µs, 0.6% apart | PASS |
| Clock during the repeats | within 5% of the reference | 8 of 8 runs | PASS |
| Clock during the searches | within 5% of the reference | 162 of 172 runs | **FAIL** |
| Clock during the shifts | within 5% of the reference | 6 of 6 runs | PASS |

Of the 10 runs with another clock, 9 are all of Kosh's runs on one CPU with uniform keys and the 1 ms target. The same happened in the [calibration](../loadlab-capacity/README.md#limits), and the cause isn't known. The tenth is Kosh on 2 threads at 950,000 req/s, which failed its target like the other two runs at that rate, whose clock was right.

## Limits

- **One laptop, one sitting, loopback, 2 threads.** With more threads a hot key is a larger multiple of a thread's fair share.
- **The rest of the traffic was light:** 64-byte values, `GET` and `SET` only. A command that takes long on its key would load the owner's thread more.
- **64 connections, evenly spread over both threads.** Uneven connections weren't tested.
- **Zipf 1.5 and 2.0 are extreme.** With the usual 0.99, the busiest of 2 threads gets 51% of the commands.

## Setup

HP laptop with an Intel Core Ultra 5 125H, Ubuntu 26.04.1 live USB, kernel 7.0.0-30, SMT off, on mains power, commit `76e6972`, GCC 15.2, default build type. The server ran on 2 fast cores (one-CPU servers on the last of them), the generator with 6 threads on 7 slow ones. All cores were set to 1,800 MHz; the fast ones really ran at 2,000.

100,000 keys, 64-byte values, 10% SET, random (Poisson) arrivals, 64 connections, nothing persisted. Each run had a new server, 3 s of warm-up and 15 s measured (60 s for the change of the hot keys). The six searches took turns.

**Data:** the [summary](raw/summary.md) as the program wrote it, a report for each search ([1 ms: uniform](raw/1ms-uniform.md), [Zipf 1.5](raw/1ms-zipf-1-5.md), [Zipf 2.0](raw/1ms-zipf-2-0.md); [5 ms: uniform](raw/5ms-uniform.md), [Zipf 1.5](raw/5ms-zipf-1-5.md), [Zipf 2.0](raw/5ms-zipf-2-0.md); [the change](raw/shift.md)), and everything in `raw/everything.tar.xz`.

## Running it

On the Ubuntu live USB, plugged in, with every other app closed:

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/madhavthesiya/kosh.git
bash kosh/bench/loadlab/sitting.sh skew     # about 75 minutes, writes ~/loadlab-skew.tar.gz
```
