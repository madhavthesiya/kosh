# LoadLab pilot: can one laptop measure what the capacity studies need?

Measured on 2026-12-23 on native Linux: an HP laptop with an Intel Core Ultra 5 125H, booted from an Ubuntu 26.04.1 live USB (kernel 7.0.0-30), on mains power. Kosh and `kosh-loadgen` were built from commit `a74f616` with GCC 15.2 and the default build type. Everything ran on loopback.

**Result: four of the five tests gave a usable answer, and the repeatability test (T2) failed its pass mark.** The failure is about 2 µs of generator lateness, against a planned latency target of 5 ms. The studies go ahead with that target, and repeatability is tested again before any capacity is measured (see [What this decides](#what-this-decides)).

The pass marks were written into [`scripts/pilot.py`](scripts/pilot.py) before the run. The complete output is in [`raw/`](raw/).

## Setup

| | |
|---|---|
| Kosh | the 4 fast cores (CPUs 0, 1, 3, 6), or one of them (CPU 6) for the 1-thread tests |
| Generator | up to 7 slow cores (CPUs 9-15) |
| Left for the desktop and the script | CPUs 8, 16 and 17 |
| SMT, turbo, power profile | off, on, performance |
| Workload | 10% SET, no AOF |

## Results

| Test | Pass mark | Measured | |
|---|---|---|---|
| **T1** noise: 10 min at 1,000 req/s, 1 thread | generator lateness: max < 5 ms, p99 < 500 µs; request p99 < 500 µs | max 5.3 µs, p99 177 ns; request p99 20.7 µs | PASS |
| **T2** repeat: 3 runs at 20,000 req/s, 1 thread | p99 stated in all 3 runs, and within 10% | stated in 2 of 3 | **FAIL** |
| **T3** heat: 30 one-minute runs at 210,000 req/s, 4 threads | CPU time per request, last 5 runs within 5% of the first 5 | +1.2% | PASS |
| **T4** generator ceiling | none, it's a measurement | see below | |
| **T5** 64 or 128 connections, at 150,000 req/s | none, it's a measurement | p99 44.3 and 44.8 µs, against 45.3 and 44.8 µs | |

### T2: why it failed

| Run | p50 | p99 | Generator lateness at p99 |
|---:|---:|---:|---:|
| 1 | 8.7 µs | 10.4 µs | 0.14 µs |
| 2 | 8.7 µs | refused (12.2 µs) | 1.96 µs |
| 3 | 8.7 µs | 10.2 µs | 0.14 µs |

`kosh-loadgen` refuses a percentile when its own lateness is over 1/10 of it. In run 2 the lateness was 1.96 µs, and the limit was 1.2 µs. Counting the refused value doesn't rescue the test: 12.2 µs is 19.5% above 10.2 µs, and the mark is 10%.

Timed from the moment the kernel took each request, the three p99s are 6.6, 6.5 and 6.5 µs, within 2%. So the difference came from the generator and not from Kosh. What delayed the generator in run 2 isn't known.

At the load the studies will use, repeats were closer: the 30 runs of T3 all have a valid p99, between 50.9 and 53.0 µs (4.0% apart). That was one server process running throughout, while T2 started a new one for each run.

### T4: how much load the generator can offer

Kosh on 4 threads, 64 connections, 10 s per step.

| Generator threads | Highest rate with a valid p99 | p99 there | Busiest Kosh thread |
|---:|---:|---:|---:|
| 2 | 200,000 req/s | 49.9 µs | 60% |
| 4 | 300,000 req/s | 63.5 µs | 78% |
| 6 | 400,000 req/s | 73.2 µs | 91% |

**This doesn't give Kosh's capacity on 4 threads.** At 600,000 req/s with 6 generator threads, Kosh's threads were 98% busy, but the generator was also late (64 ms at p99), so the run can't be blamed on either one.

One run stands out. At 50,000 req/s with 6 generator threads, Kosh used about 24 µs of CPU per request, against 10 µs with 4 generator threads just before it, and p99 was 181 µs instead of 24 µs. A lower clock speed would explain it, but T4 didn't record the clock, so the cause isn't known.

### T3: heat

CPU time per request rose by 1.2% over 30 minutes, so turbo stays on. The fast cores ran at about 1.9 to 2.0 GHz from the first run to the last, well below their 4.5 GHz maximum. The test therefore shows that this state is steady. It says nothing about a cold machine, because T4 and T5 had already warmed it up.

### The same workload on WSL2

T2 repeats a [published WSL2 measurement](../shard-per-core/README.md) on the same laptop.

| | WSL2 | Native Linux (T2, runs 1 and 3) |
|---|---:|---:|
| p50 | 631 µs | 8.7 µs |
| p99 | 1.47 ms | 10.4 and 10.2 µs |

The kernel, the compiler, SMT and the choice of cores differ too, so this compares two setups, and doesn't isolate the cost of WSL2.

## What this decides

- **Target:** 99% of requests within 5 ms, as planned. The noise found here is about 2 µs.
- **T2 stays a FAIL.** It isn't rerun until it passes. Instead, the capacity runs start with 5 repeats at the rate the studies use. Their p99s must be within 10% of each other, or no capacity is measured that day.
- **Turbo:** on.
- **Connections:** 64. Doubling them didn't change p99.
- **Clock speed:** recorded in every run from now on.
- **Kosh threads:** not decided. With 4, Kosh and the generator reach their limits at about the same rate, so the studies may need fewer.

## Limits

One laptop, one session, loopback only. Each T4 step ran once.

## Running it again

On the Ubuntu live USB, with the packages listed at the top of `setup.sh` installed:

```bash
bash bench/results/loadlab-pilot/scripts/setup.sh
python3 bench/results/loadlab-pilot/scripts/pilot.py --out ~/m0    # about 50 minutes
```
