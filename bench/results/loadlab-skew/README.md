# Hot keys: does the busiest thread decide the capacity?

Kosh gives every key one owner thread. If a few keys get most of the requests, one thread gets most of the commands. This study measures what that costs, on one laptop with native Linux, with [`skew.py`](../../loadlab/skew.py). The hypotheses and the rules were committed before the runs: [the first sitting's](https://github.com/madhavthesiya/kosh/pull/25), on 2026-12-23, and [the second's](https://github.com/madhavthesiya/kosh/pull/28), on 2026-12-24, which asked again what the first had left open.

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

**2 Redis processes lost 28% with the hottest keys, and had 1.5 times Kosh's capacity without them.** This is the second sitting, with a target of 0.5 ms:

| Keys | Kosh, 2 threads: passed at / failed at | 2 Redis processes: passed at / failed at | Redis's busiest process | If that share decided Redis's |
|---|---:|---:|---:|---:|
| uniform | 466,000 / 490,000 | 700,000 / 775,000 | 50% | |
| Zipf 1.5 | 515,000 / 542,000 | 593,000 / 627,000 | 68% | 516,000 to 571,000 |
| Zipf 2.0 | 515,000 / 542,000 | 502,000 / 531,000 | 78% | 447,000 to 495,000 |

At the first number of each pair all 3 runs passed, at the second at least 2 of 3 failed. Between the two for Redis with uniform keys, at 737,000, 2 of 3 passed.

So hot keys cost Kosh nothing here, but only at Zipf 2.0, where one key gets 61% of the requests, does that make it equal to separate Redis processes. With even traffic they are much faster, as nothing has to pass between them.

## What this says about the hypotheses

| Hypothesis | Outcome |
|---|---|
| **H1:** the capacity falls as the busiest owner's share of the commands grows | **Wrong for Kosh.** At Zipf 2.0 it took at least 1.48 times what H1 allows at 1 ms, and 1.56 times at 0.5 ms. **Nearly right for 2 Redis processes:** their capacity fell with every step, by a little less than the share says |
| **H2:** Kosh loses less than H1 says, because reading, parsing and writing stay on the connection's thread | Fits: it lost nothing. The reason itself wasn't measured |

The CPU time doesn't settle it: both threads were 100% busy at these rates with every kind of keys, as a flooded event loop always is. A profile of the busiest thread would show where its time goes.

## Why did hot keys make it faster?

**Because fewer keys fit in the CPU's cache.** On one CPU there is no other owner, so skew should change nothing. But in the first sitting Kosh's capacity on one CPU rose by 48% with hot keys. The second sitting tested the cache as the cause, with uniform traffic over only 1,000 keys: no key is hot, but all fit in the cache. The rule from before the run: if that reaches 90% of the capacity with hot keys, the cache explains it.

| One CPU, 1 ms: passed at / failed at | 100,000 keys, uniform | 100,000 keys, Zipf 2.0 | 1,000 keys, uniform |
|---|---:|---:|---:|
| Kosh | 421,000 / 443,000 | 631,000 / 664,000 | 600,000 / 631,000 |
| Redis 8.10.3 | 380,000 / 407,000 | 407,000 / 436,000 | 407,000 / 436,000 |
| Kosh, server clock | 1,800 MHz | 2,000 | 2,000 |
| Redis, server clock | 2,000 MHz | 2,000 | 2,000 |

- **It does: 95% for Kosh, and the same for Redis.**
- **Kosh gains far more from it than Redis:** 43% against 7%. So with keys spread over much memory, Kosh spends more of its time waiting for it. Where in Kosh isn't measured.
- **The clock is a part of Kosh's gain, at most 11%.** All nine of its runs with 100,000 uniform keys ran at 1,800 MHz and all its others at 2,000. With 11% added, 421,000 would be 468,000, still far below 600,000.

So hot keys have two effects on Kosh, a slower one that H1 describes and a faster one from the cache. **The tables above show their sum.** The loss from an uneven load may be larger than it looks.

## What went wrong in the first sitting

It was to compare Kosh with 2 Redis processes at 1 and 5 ms, but the load generator reached its own limit first. Each of its 6 threads had connections of only one of the two servers, so with hot keys three threads carried most of the traffic. What remains are lower bounds for the 2 Redis processes, which can't be compared:

| Target | Uniform | Zipf 1.5 | Zipf 2.0 |
|---|---:|---:|---:|
| 1 ms, all 3 runs passed at | 1,100,000 | 826,000 | 727,000 |
| 5 ms, all 3 runs passed at | 1,240,000 | 900,000 | 773,000 |

The generator was [fixed](https://github.com/madhavthesiya/kosh/pull/26) before the second sitting. That one asked at 0.5 ms because at 1 ms two Redis processes with uniform keys are still beyond what the generator can send.

## The checks

| Check | Pass mark | First sitting | Second sitting |
|---|---|---|---|
| Health: generator lateness | max < 5 ms, p99 < 500 µs | 2.0 µs, 263 ns | 334 µs, 259 ns |
| Health: request p99 | < 500 µs | 28.9 µs | 26 µs |
| Repeat: p99 of 5 identical runs | all stated, within 10% | 0.6% apart | 2.3% apart |
| Clock during the repeats | within 5% of the reference | 8 of 8 runs | 8 of 8 runs |
| Clock during the searches | within 5% of the reference | **FAIL:** 162 of 172 runs | **FAIL:** 100 of 110 runs |
| Clock during the shifts | within 5% of the reference | 6 of 6 runs | not run |

**The clock follows the kind of work.** Every core is set to 1,800 MHz, and the fast ones really run at 2,000. But all 18 runs of Kosh on one CPU with 100,000 uniform keys and the 1 ms target, 9 in each sitting, ran at about 1,800. The same server ran at 2,000 with hot keys or few keys, minutes before and after. So it isn't heat or a lack of power. The CPU may choose the lower clock when a program mostly waits for memory, which isn't tested.

Of the other two runs with another clock, one is Kosh on 2 threads at 950,000 req/s, which failed its target like the other two runs at that rate. In the other, 2 Redis processes at 531,000 req/s, it was the generator's clock (1,701 MHz instead of 1,793). That run failed its target. Of the other two at its rate one failed and one passed, so without it the limit of 2 Redis processes at Zipf 2.0 is only known to be below 561,000, the next rate up.

## Limits

- **One laptop, two sittings, loopback, 2 threads.** With more threads a hot key is a larger multiple of a thread's fair share.
- **The rest of the traffic was light:** 64-byte values, `GET` and `SET` only. A command that takes long on its key would load the owner's thread more.
- **64 connections, evenly spread over both threads.** Uneven connections weren't tested.
- **Zipf 1.5 and 2.0 are extreme.** With the usual 0.99, the busiest of 2 threads gets 51% of the commands.

## Setup

HP laptop with an Intel Core Ultra 5 125H, Ubuntu 26.04.1 live USB, kernel 7.0.0-30, SMT off, on mains power, commit `76e6972` and for the second sitting `7612e38`, GCC 15.2, default build type. The server ran on 2 fast cores (one-CPU servers on the last of them), the generator with 6 threads on 7 slow ones. All cores were set to 1,800 MHz; the fast ones really ran at 2,000.

100,000 keys, 64-byte values, 10% SET, random (Poisson) arrivals, 64 connections, nothing persisted. Each run had a new server, 3 s of warm-up and 15 s measured (60 s for the change of the hot keys). The searches of one sitting took turns.

**Data of the first sitting:** the [summary](raw/summary.md) as the program wrote it, a report for each search ([1 ms: uniform](raw/1ms-uniform.md), [Zipf 1.5](raw/1ms-zipf-1-5.md), [Zipf 2.0](raw/1ms-zipf-2-0.md); [5 ms: uniform](raw/5ms-uniform.md), [Zipf 1.5](raw/5ms-zipf-1-5.md), [Zipf 2.0](raw/5ms-zipf-2-0.md); [the change](raw/shift.md)), and everything in `raw/everything.tar.xz`.

**Data of the second sitting:** the [summary](raw-2/summary.md), a report for each search ([0.5 ms: uniform](raw-2/0-5ms-uniform.md), [Zipf 1.5](raw-2/0-5ms-zipf-1-5.md), [Zipf 2.0](raw-2/0-5ms-zipf-2-0.md); [one CPU: 100,000 keys](raw-2/cache-1ms-uniform.md), [Zipf 2.0](raw-2/cache-1ms-zipf-2-0.md), [1,000 keys](raw-2/cache-1ms-uniform-1-000-keys.md)), and everything in `raw-2/everything.tar.xz`. The summary notes "fewer than 3 repeats at some rates" everywhere. That is about rates further from the limit: every rate in the tables above was run 3 times, except where the text says otherwise.

## Running it

On the Ubuntu live USB, plugged in, with every other app closed:

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/madhavthesiya/kosh.git
bash kosh/bench/loadlab/sitting.sh skew     # about 75 minutes, writes ~/loadlab-skew.tar.gz
bash kosh/bench/loadlab/sitting.sh skew-again     # the second sitting, about 50 minutes
```
