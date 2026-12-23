# LoadLab calibration and baseline capacity

How much uniform traffic Kosh and Redis take on one laptop while 99% of requests finish within 5 ms. Measured on 2026-12-23 with [`calibrate.py`](../../loadlab/calibrate.py), in two sittings: the [first](#the-first-sitting-which-failed) failed its own repeat check and measured no capacity. The results are from the second.

## Results

| Server | CPUs | All 3 runs passed at | Failed at | Server clock at these rates |
|---|---:|---:|---:|---:|
| Kosh, 1 thread | 1 | 894,000 req/s | 1,040,000 (1 run; at 940,000, 1 of 3 failed) | about 1,820 MHz |
| Redis 8.10.3 | 1 | 808,000 | 894,000 (2 of 2 runs; at 850,000, 1 of 3 failed) | 2,000 MHz |
| Kosh, 2 threads | 2 | 879,000 | 924,000 (2 of 3 runs) | 1,900 to 2,000 MHz |
| Redis, 2 processes | 2 | 1,250,000 | not reached | 2,000 MHz |
| Redis, `io-threads 2` | 2 | 1,210,000 | not reached | 2,000 MHz |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="raw/sitting-2/baseline/capacity-dark.svg">
  <img alt="Share of good requests at each offered rate, for each server. The table above has the limits, and the linked report has every rate." src="raw/sitting-2/baseline/capacity-light.svg" width="100%">
</picture>

- **On one CPU, Kosh handled at least as much as Redis,** although its CPU ran about 9% slower at these rates. Why it ran slower isn't known (see [Limits](#limits)).
- **A second thread gave Kosh nothing at this target:** 879,000 against 894,000.
- **On two CPUs, both Redis setups handled at least 1.3 times what Kosh did.** Their real limits are higher: above these rates the generator was late itself.

[Every rate and every run](raw/sitting-2/baseline/report.md).

### Why the second thread didn't help

The first two points are measured, the last is only likely:

- **The servers were busy long before their limit.** On one CPU the busiest thread was at 100% from 252,000 req/s on, less than a third of the limit. After that, requests waited longer and were handled in larger batches, each costing less: Redis went from 1.1 commands per read at 50,000 req/s to 25 at 808,000. 5 ms leaves time for that, so this target rewards a server that handles long batches cheaply.
- **On 2 threads, half of the commands belonged to the other thread,** as expected with random keys. They were handed over in batches of 29 on average at 879,000 req/s, against 1.1 at 100,000 (counters of `INFO threads`, over the whole run).
- **Likely:** handing over, and waiting for the other thread's answer, costs about what the second CPU adds. No profile was taken to show it. The [WSL2 benchmark](../shard-per-core/README.md) with pipelining also found nothing gained at 2 threads (395,000 against 412,000), and 1.68 times as much at 4.

With a tighter deadline the picture may differ. The same runs, judged by 1 ms instead of 5:

| Server | Highest rate that passed | Lowest that didn't |
|---|---:|---:|
| Kosh, 1 thread | 378,000 | 567,000 |
| Kosh, 2 threads | 504,000 | 756,000 |
| Redis | 378,000 | 567,000 |
| Redis, 2 processes | 756,000 | 1,130,000 |
| Redis, `io-threads 2` | 378,000 | 567,000 |

**This table is an idea to test, not a result.** The 1 ms was chosen after seeing the data, and each rate ran once. The target of the studies stays 5 ms.

## The checks

| Check | Pass mark | Measured | |
|---|---|---|---|
| Health: generator lateness | max < 5 ms, p99 < 500 µs | 1.7 µs, 263 ns | PASS |
| Health: request p99 | < 500 µs | 28.4 µs | PASS |
| Repeat: p99 of 5 identical runs | all stated, within 10% | 43.3 to 44.3 µs, 2.4% apart | PASS |
| Clock during the repeats | never 5% below 1,800 MHz | 8 of 8 runs | PASS |
| Clock during the baseline | never 5% below 1,800 MHz | 88 of 90 runs | **FAIL** |

The two runs are Kosh on 2 threads at 879,000 (775 MHz in one second), which passed its target anyway, and Kosh on 1 thread at 1,280,000 (1,700 MHz), far above its limit. Neither changes a bound.

## The number of threads isn't settled

The studies were to use the most threads for which 6 generator threads and 3 find the same limit. The script chose 2, without the confirmation it asks for:

| Kosh threads | Generator threads | All 3 runs passed at | Failed at | |
|---:|---:|---:|---:|---|
| 4 | 6 | 471,000 | not reached | generator late |
| 3 | 6 | 558,000 | not reached | generator late |
| 2 | 6 | 795,000 | 879,000 | |
| 2 | 3 | 504,000 | not reached | generator late |

**The rows for 3 and 4 threads can't be used.** From 448,000 req/s on, the generator's cores averaged 1,080 to 1,420 MHz per run, with samples of 900, and the servers' 1,300 to 1,610. The laptop can't feed that many busy cores at this clock. The script didn't notice, because it only checked the server's cores, and only against a fall. That 3 generator threads give up at 504,000 also shows how much the generator matters at these rates.

## Limits

- **One laptop, one sitting, loopback only.** The bounds come from 1 to 3 runs each.
- **The clock wasn't the same for all.** All cores were set to 1,800 MHz. The fast ones ran at 2,000 most of the time, but Kosh on one thread got about 1,800 from 378,000 req/s on, and Redis on one thread only above its limit. This makes the comparison on one CPU harder on Kosh, not easier. The cause isn't known.
- **Correction:** the reports' tables "Share of the commands" are slightly off for Kosh with several threads. The analyzer counted commands from other threads twice. With uniform keys the error is small, as in 49% instead of 49.7% for one of two threads. No result on this page uses them.
- **64 connections.** With more of them, each would carry fewer requests, and the batches would be shorter.

**What changes in the tool:** `calibrate.py` now looks for the clock with a load that did throttle this laptop, demands it of the generator's cores too, measures what the cores then really run at, and names every run that differs from that by more than 5% in either direction. Tried afterwards on this sitting's data, with 2,000 MHz (server) and 1,800 (generator) as the reference, it names all 28 runs with 3 and 4 threads, and 11 of Kosh's 16 baseline runs on one thread. The hot-key study starts with it, and measures its own uniform baseline again.

## The first sitting, which failed

The same laptop, on the same day, commit `f7aa9c2`. Everything it wrote is in [`raw/sitting-1/`](raw/sitting-1/).

| Check | Pass mark | Measured | |
|---|---|---|---|
| Health: generator lateness | max < 5 ms, p99 < 500 µs | 130 µs, 131 ns | PASS |
| Health: request p99 | < 500 µs | 20.5 µs | PASS |
| Repeat: p99 of 5 identical runs | all stated, within 10% | stated in 3 of 5 | **FAIL** |

The five runs, 200,000 req/s on 4 threads, 18 seconds each, one after the other:

| Run | p99 | Late requests | Server clock during the run, MHz | Server CPU |
|---:|---:|---:|---|---|
| 1 | 28.3 µs | 0 | 4,300, falling to 3,175 | 160% to 196% |
| 2 | N/A (generator 5.3 ms late) | 2.1% | 2,756, falling, with samples of 400 | 225% to 298% |
| 3 | N/A (generator 7.6 ms late) | 6.9% | between 400 and 3,547 | about 300% |
| 4 | 54.5 µs | 0 | 1,400, rising to 1,800 | 302% to 267% |
| 5 | 49.9 µs | 0 | 1,700 to 1,900 | about 265% |

**What it looks like:** a cool laptop runs at more than twice the speed it can keep up. After about 15 seconds the clock fell, swung for half a minute, and then settled near 2 GHz. The two runs that failed are the ones during the swing. Three runs right after it, with random arrivals and a clock of 1.8 to 2.0 GHz, had p99s within 1.3% of each other. The pilot also ran at 1.9 to 2.0 GHz, for 30 minutes.

This was what the data fit, not a proof. The second sitting ran the same five runs at a fixed clock, and they agreed within 2.4%.

**What changed after it:** one thing. Before anything else, the script looked for the highest clock that every fast core holds for a minute under the heaviest load, and fixed all cores one step below it. Every later run was checked for a fallen clock. A warm-up alone wouldn't have done: a light run lets the power budget recover, and the next one would start with a burst again, so the order of the runs would show in the results.

### What it did answer

- **The smoke scenario works on native Linux:** 4 of 4 runs.
- **The counters of `INFO threads` cost next to nothing.** User instructions per request, median of 5 alternating runs (lowest – highest):

  | Threads | Before (`fdbab6e`) | After | Change |
  |---:|---:|---:|---:|
  | 1 | 3,581 (3,580 – 3,581) | 3,582 (3,582 – 3,582) | +0.03% |
  | 4 | 7,347 (7,332 – 7,363) | 7,360 (7,337 – 7,364) | +0.17% |

  On 4 threads the ranges overlap, so the change there isn't resolved.
- **256 KiB values don't make the small requests' generator late.** With 400 of them a second next to 100,000 small requests, it was 7.8 to 8.0 µs late at p99, against 5.9 to 6.1 µs without them. The mark was 500 µs.

## Setup

HP laptop with an Intel Core Ultra 5 125H, Ubuntu 26.04.1 live USB, kernel 7.0.0-30, SMT off, on mains power, commit `018ebff`, GCC 15.2, default build type. The server got the last of the 4 fast cores, the generator 6 threads on 7 slow ones. 100,000 keys, 64-byte values, 10% SET, random (Poisson) arrivals, 64 connections, nothing persisted. Each run had a new server, 3 s of warm-up and 15 s measured.

The pass marks were on record before the first sitting. What a pass, a failure and an inconclusive run are: [LoadLab](../../loadlab/README.md#how-runs-become-an-answer).

**The complete data** of the second sitting is in [`raw/sitting-2/everything.tar.xz`](raw/sitting-2/) (50 MB unpacked), with the reports next to it. The first sitting's is in [`raw/sitting-1/`](raw/sitting-1/).

## Running it

On the Ubuntu live USB, plugged in, with every other app closed:

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/madhavthesiya/kosh.git
bash kosh/bench/results/loadlab-capacity/scripts/sitting.sh     # about 80 minutes, writes ~/m6.tar.gz
```

`EXTRAS=1 bash ...` also repeats the three questions answered above ([`extras.py`](scripts/extras.py)).
