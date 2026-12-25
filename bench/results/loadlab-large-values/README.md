# Large values next to small ones: who pays?

A reply of 256 KiB takes a server far longer than one of 64 bytes, and an event loop answers one request after another. This study measures what a few large replies do to the small requests next to them, on one laptop with native Linux, on 2026-12-24, with [`large.py`](../../loadlab/large.py). The hypotheses and the rules were [committed](https://github.com/madhavthesiya/kosh/pull/28) before the run.

## Results

**A few large replies made the small requests 4 to 6 times slower while every request was still answered.** At the highest step the large replies were 1 to 2% of all requests. A throughput number alone would have shown nothing wrong.

p99 of the small requests, from the moment each was due:

| Large replies per second | MB/s | Kosh, 1 CPU | Redis 8.10.3, 1 CPU | Kosh, 2 threads, large keys on the same thread | Kosh, 2 threads, large keys on the other thread |
|---:|---:|---:|---:|---:|---:|
| 0 | 0 | 256 µs | 212 µs | 161 µs | 161 µs |
| 250 | 66 | 418 µs | 336 µs | 264 µs | 242 µs |
| 750 | 200 | 610 µs | 524 µs | 358 µs | 295 µs |
| 1,500 | 396 | 836 µs | 795 µs | 463 µs | 377 µs |
| 3,000 | 787 | **1,350 µs** | **1,310 µs** | 729 µs | 573 µs |
| 3,000 against 0 | | 5.3× | 6.2× | 4.5× | 3.6× |

Only on one CPU at 3,000 large replies per second was the 1 ms target missed: 94.1% of the small requests made it with Kosh and 93.5% with Redis, in the worst of 3 runs. All of them were answered within 5 ms.

**A second thread that owns the large keys helps the small requests only a little.** It takes away 22 to 32% of the growth, not all of it. The thread of a connection writes the reply, whichever thread owns the key, and each thread has half of the small connections.

The small requests came at half of what each server can do with them alone, so the columns had different loads: 220,000 per second for Kosh on one CPU, 182,000 for Redis, 306,000 for Kosh with 2 threads. That is fair for asking what the large ones change, and not for comparing two columns' microseconds.

## What this says about the hypotheses

| Hypothesis | Outcome |
|---|---|
| **H1:** at some step the small requests' p99 at least doubles while 99% of all requests are answered | **Right** in all four cases |
| **H2:** at the first step the p99 grows by at most three times the CPU time of a large reply | **Undecided.** That time couldn't be measured: the threads were already 97 to 100% busy with the small requests alone |
| **H3:** large keys on the other thread remove less than half of the growth | **Right** at every step: 22%, 32%, 28% and 27% |
| **H4:** on one CPU the p99 grows more with Kosh than with Redis, at every step | **Wrong.** At the two lower steps it grew more with Kosh (162 against 124 µs, and 354 against 312), at the two higher ones by the same (580 against 583, and 1,096 against 1,099) |

H4 came from a trial under WSL2, in which a large reply took Kosh 1.7 times Redis's CPU time. Here that didn't show in the latency at high rates.

## The checks

| Check | Pass mark | Measured | |
|---|---|---|---|
| Health: generator lateness | max < 5 ms, p99 < 500 µs | 347 µs, 261 ns | PASS |
| Health: request p99 | < 500 µs | 26 µs | PASS |
| Repeat: p99 of 5 identical runs | all stated, within 10% | 1.2% apart | PASS |
| The commands ran on the threads chosen | in every run | in every run | PASS |
| Clock during the repeats | within 5% of the reference | 8 of 8 runs | PASS |
| Clock with the small requests alone | within 5% of the reference | 19 of 27 runs | **FAIL** |
| Clock next to large requests | within 5% of the reference | 27 of 57 runs | **FAIL** |

**The clock fell with the kind of work, and this is a part of the result.** All cores are set to 1,800 MHz and the fast ones really run at 2,000. Next to large replies the server's fell to about 1,800 in many runs: in all 12 of Kosh's on one CPU, in 10 of Redis's 12, in 8 of 12 with the large keys on the other thread, and in none of 12 with them on the same thread. Without large replies none of these servers fell in the runs compared here. What this means:

- **Up to 10% of the slowdown on one CPU may be the clock's.** It is caused by the large replies too, but on a machine whose clock doesn't move it wouldn't be there. A growth of 5 times isn't explained by it.
- **H3 stands.** The case that came out better had the lower clock.
- **H4 is a comparison of two servers that both fell.** At the lowest step Redis's clock was a little higher, which may explain some of its lead there.

The same drop appeared with [many keys spread over memory](../loadlab-skew/README.md#the-checks). Both kinds of work wait for memory a lot, but whether that is the cause isn't tested.

## Limits

- **One laptop, one sitting, loopback.** A real network would be the bottleneck long before 787 MB/s.
- **Large `GET`s only.** Large `SET`s weren't measured.
- **One size, 256 KiB,** from 16 connections of their own. Clients that mix large and small requests on one connection would wait longer.
- **The capacity with small requests alone** (440,000 per second for Kosh on one CPU, 363,000 for Redis, 612,000 for Kosh with 2 threads) only served to choose the load.

## Setup

HP laptop with an Intel Core Ultra 5 125H, Ubuntu 26.04 live USB, kernel 7.0.0-30, SMT off, on mains power, commit `7612e38`, GCC 15.2, default build type. The server ran on 2 fast cores (one-CPU servers on the last of them), the generator on 7 slow ones.

Small requests: 100,000 keys, 64-byte values, 10% SET, 64 connections, 4 generator threads. Large ones: `GET`s of 256 KiB over 1,000 keys, 16 connections, 2 threads. Random (Poisson) arrivals, nothing persisted. Each run had a new server, 3 s of warm-up and 15 s measured. Each step ran 3 times, in rounds with an order of their own; a p99 is that of the 3 runs together.

**Data:** the [summary](raw/summary.md) as the program wrote it, a report for each case ([small alone](raw/small.md), [Kosh, 1 CPU](raw/kosh-1.md), [Redis](raw/redis-1.md), [same thread](raw/kosh-2-same.md), [other thread](raw/kosh-2-other.md)), the [log](raw/sitting.log) of the whole sitting with its other two studies, and everything in `raw/everything.tar.xz`.

## Running it

On the Ubuntu live USB, plugged in, with every other app closed:

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/madhavthesiya/kosh.git
bash kosh/bench/loadlab/sitting.sh large     # about 45 minutes, writes ~/loadlab-large.tar.gz
```
