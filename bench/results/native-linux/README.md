# The published speed benchmarks again, on native Linux

Kosh's published speed numbers came from WSL2, a virtual machine on a laptop. Do they hold on real Linux? This is the same laptop started from an Ubuntu live USB, on 2026-12-25, with [`native.py`](../../loadlab/native.py). The rules were [committed](https://github.com/madhavthesiya/kosh/pull/28) before the first run. One of them: every number is published, also where a claim doesn't hold any more.

## In short

| Published from WSL2 | On native Linux |
|---|---|
| On one core, faster than Redis 7.0.15 in 12 of 12 paired runs | **Holds:** 24 of 24, in two sittings. 1.27× on `GET`, 1.34× and 1.37× on `SET` |
| At 4 cores, 2.3× the same server over one locked map on `GET` | **Holds in kind:** 1.74× |
| At 4 cores, 1.40× Redis 8 with `io-threads` on `GET` | **Doesn't hold:** 1.08×, and Kosh's cores had the higher clock. That is no clear lead |
| The same on `SET`, 1.26×, and with the AOF on, 1.67× | **Holds:** 1.37×, and 2.9× with the AOF in RAM |
| 4 separate Redis processes beat Kosh on `GET` and `SET` | **Holds for `GET`,** by more than it looks. On `SET` they are equal, with the Redis processes at a far lower clock |

The two machines' numbers aren't put into one ratio. A change can come from the machine or from Kosh, which was changed since, and this can't tell which.

## One core, against Redis 7.0.15

Pipeline 16, 50 connections, 20,000,000 requests a run, the median of 3 rounds. The server has a fast core and the client two others.

| Test | Kosh req/s | Redis req/s | Kosh / Redis | CPU time per request, Kosh / Redis | First sitting's ratio | Clock, Kosh / Redis |
|---|---:|---:|---:|---:|---:|---:|
| `GET`, AOF off | 1,428,061 | 1,126,380 | **1.27×** | 0.79× | 1.27× | 1,900 / 2,000 MHz |
| `SET`, AOF off | 1,310,960 | 975,182 | **1.34×** | 0.75× | 1.37× | 1,900 / 2,000 |
| `GET`, AOF on | 1,428,163 | 1,126,443 | 1.27× | 0.78× | 1.27× | 1,900 / 2,000 |
| `SET`, AOF in RAM | 1,052,133 | 605,492 | 1.74× | 0.58× | 1.74× | 2,000 / 2,000 |

Kosh was ahead in all 12 paired runs, and in all 12 of the [first sitting](raw/one-core/first-sitting.csv) on 2026-12-24. The clock of that sitting's runs wasn't kept.

**The last row is no disk result.** The live system keeps its files in memory, so it shows the servers' own work for the log.

## 1, 2 and 4 cores

The CPU chose another clock for each server, from 1.1 to 2.0 GHz, so **the throughputs alone can't be compared.** The number in brackets is the average clock of the server's cores in GHz. Thousands of requests per second, 1,600 connections, the median of 3 rounds:

**`GET`, pipeline 16**

| Server | 1 core | 2 cores | 4 cores |
|---|---:|---:|---:|
| Kosh | 903 (1.50) | 1,450 (1.56) | 2,103 (1.86) |
| One locked map | 939 (1.49) | 1,153 (1.70) | 1,211 (1.81) |
| Redis 8 `io-threads` | 825 (1.74) | 1,077 (1.73) | 1,953 (1.70) |
| Valkey 8.1 `io-threads` | 591 (1.44) | 922 (1.73) | 912 (1.70) |
| N Redis processes | – | 1,650 (1.76) | **2,518 (1.10)** |

**`SET`, pipeline 16**

| Server | 1 core | 2 cores | 4 cores |
|---|---:|---:|---:|
| Kosh | 878 (1.51) | 1,429 (1.61) | 2,152 (1.88) |
| One locked map | 921 (1.50) | 1,197 (1.69) | 1,086 (1.30) |
| Redis 8 `io-threads` | 709 (1.80) | 806 (1.65) | 1,571 (1.57) |
| Valkey 8.1 `io-threads` | 529 (1.50) | 761 (1.80) | 715 (1.74) |
| N Redis processes | – | 1,519 (1.84) | 2,103 (1.10) |

**`SET`, pipeline 16, AOF in RAM**

| Server | 1 core | 2 cores | 4 cores |
|---|---:|---:|---:|
| Kosh | 573 (1.60) | 1,197 (1.67) | 2,264 (1.80) |
| Redis 8 `io-threads` | 418 (1.84) | 680 (1.76) | 773 (1.71) |
| Valkey 8.1 `io-threads` | 336 (1.60) | 442 (1.86) | 456 (1.80) |
| N Redis processes | – | 943 (1.84) | 1,268 (1.10) |

**What can be said in spite of the clock.** The second ratio is what remains if the throughput followed the clock exactly. It doesn't quite, as waiting for memory takes the same time at any clock, so the truth lies between the two. A lead counts here only if both show it. This rule was made after seeing the clocks.

| Kosh at 4 cores against | `GET` | `SET` | `SET`, AOF in RAM |
|---|---:|---:|---:|
| One locked map | 1.74×, 1.69× | 1.98×, 1.37× | – |
| Redis 8 `io-threads` | **1.08×, 0.98×: undecided** | 1.37×, 1.14× | 2.93×, 2.78× |
| Valkey 8.1 `io-threads` | 2.30×, 2.11× | 3.01×, 2.77× | 4.96×, 4.95× |
| 4 Redis processes | **0.84×, 0.49×: behind** | **1.02×, 0.60×: behind or equal** | 1.79×, 1.09× |

- **Kosh with 4 threads takes 2.3 times the `GET`s of one thread and 2.5 times the `SET`s.** Its clock was higher with 4 by about a quarter, so a part of that is the clock's.
- **On one core Kosh is 2 to 4% slower than before it had threads** (`kosh-main` in the [summary](raw/summary.md): 939, 895 and 591). Under WSL2 that difference was within the noise.
- **Without pipelining only one core says something:** Kosh 188, Redis 8 168, Redis 7 162, Valkey 171. With more cores the client was full, and every server is at least as fast as its number.

## The checks

| Check | Pass mark | Measured | |
|---|---|---|---|
| Every run gave a result | 0 failed | 0 of 207 failed | PASS |
| Repeat: p99 of 5 identical runs | within 10% | 2.3% apart | PASS |
| The highest clock the machine holds for 2 minutes | – | 1,200 MHz | |
| Clock during the repeats | within 5% of the reference | 0 of 8 runs | **FAIL** |
| Clock on one core | below the reference in at most 2% of the seconds | 0.43% | PASS |
| Clock on 1, 2 and 4 cores | the same | 23.9% of the seconds | **FAIL** |

**The clock couldn't be fixed.** Every core was set to 1,200 MHz, and the slow ones ran at that. The fast ones ran at anything from 1,100 to 2,000. It wasn't random: most servers got nearly the same clock in all 3 rounds, half an hour or more apart, and all but one test repeated within 11% (Redis 8, `SET` at 4 cores: 18%). So the CPU seems to choose by the load. Why it gives 4 Redis processes 1.1 GHz and Kosh 1.9 isn't known.

## What went wrong in the first sitting

On 2026-12-24 every run with 1,600 connections failed, as a terminal on the live USB allows a process 1,024 open files. The script [raises that limit now](https://github.com/madhavthesiya/kosh/pull/29), and the whole study ran again.

One thing was changed after this run: the summary gave the clock of the fastest of the 4 cores, also for a server that ran on one of the others. [The one here](raw/summary.md) was made again from the same data with the clock of each server's own cores. The original is in `raw/everything.tar.xz`.

## Limits

- **One laptop, loopback, client and server on the same CPU.** They share its power, so a client that works harder may slow the server.
- **`redis-benchmark` measures time in steps of 250 ms.** The shortest runs took 7 s, so a number can be up to 4% too low.
- **No 8 cores.** The laptop has 4 fast ones, and the slow ones ran the client.

## Setup

HP laptop with an Intel Core Ultra 5 125H, Ubuntu 26.04 live USB, kernel 7.0.0-30, SMT off, on mains power, Kosh at commit `f5d64df`, GCC 15.2. Redis 7.0.15 and 8.10.3 and Valkey 8.1.11 built from source with default options. The locked map is Kosh at `dd5e505`, and `kosh-main` is Kosh at `8ba5b8f`. Workloads as in the published runs: [one core](../after-memory-fixes/README.md), [several](../shard-per-core/README.md).

**Data:** [summary](raw/summary.md), every run of [one core](raw/one-core/throughput-runs.csv) and of [several](raw/scaling/peak.jsonl), the [log](raw/sitting.log), and everything with each second's clock in `raw/everything.tar.xz`.

## Running it

On the Ubuntu live USB, plugged in, with every other app closed:

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/madhavthesiya/kosh.git
bash kosh/bench/loadlab/sitting.sh native     # about 2 hours, writes ~/loadlab-native.tar.gz
```
