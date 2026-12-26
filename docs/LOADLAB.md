<p align="center">
  <a href="../README.md"><picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-dark.svg">
    <img alt="Kosh" src="assets/logo-light.svg" height="32">
  </picture></a>
</p>

<p align="center">
  <a href="RUNNING.md">Running</a> &nbsp;·&nbsp;
  <a href="ARCHITECTURE.md">Architecture</a> &nbsp;·&nbsp;
  <a href="DECISIONS.md">Decisions</a> &nbsp;·&nbsp;
  <a href="COMMANDS.md">Commands</a> &nbsp;·&nbsp;
  <a href="COMPATIBILITY.md">Compatibility</a> &nbsp;·&nbsp;
  <a href="TESTING.md">Testing</a> &nbsp;·&nbsp;
  <a href="BENCHMARKS.md">Benchmarks</a> &nbsp;·&nbsp;
  <a href="HISTORY.md">History</a>
</p>

# LoadLab

How many requests per second can a server take while 99% of them are still answered in time? A throughput benchmark doesn't say: `redis-benchmark` waits for each reply before it sends more, so a slow server simply gets less load. LoadLab sends requests on a schedule, whether or not the server keeps up, and counts every one of them.

This page has the findings, the definitions and the limits. How to use the programs is in [`bench/loadlab`](../bench/loadlab/README.md).

**On this page:** [What it found](#what-it-found) &nbsp;·&nbsp; [What happens to a request](#what-happens-to-a-request) &nbsp;·&nbsp; [From runs to a capacity](#from-runs-to-a-capacity) &nbsp;·&nbsp; [Try it](#try-it) &nbsp;·&nbsp; [Repeat a study](#repeat-a-study) &nbsp;·&nbsp; [Limits](#limits)

## What it found

All on one laptop with native Linux. Each study's rules and pass marks, and its hypotheses if it had any, were committed before its runs.

| Question | Answer |
|---|---|
| [How much does one CPU take within 5 ms?](../bench/results/loadlab-capacity/README.md) | Kosh 894,000 requests/s, Redis 8.10.3 808,000 |
| [What does a second CPU add?](../bench/results/loadlab-capacity/README.md#why-the-second-thread-didnt-help) | Nothing for Kosh at that target. Two Redis processes, or one with `io-threads 2`, took at least 1.2 million |
| [Do hot keys overload the thread that owns them?](../bench/results/loadlab-skew/README.md) | Not with Kosh: no capacity was lost with 74% of the commands on one of 2 threads. Two Redis processes lost 28%, but had 1.5 times Kosh's capacity with even traffic |
| [Who pays for a few large values?](../bench/results/loadlab-large-values/README.md) | The small requests next to them: p99 up 5.3 times with Kosh and 6.2 times with Redis, while everything was still answered |
| [Do the speeds published from WSL2 hold on native Linux?](../bench/results/native-linux/README.md) | Against Redis 7 on one core, yes. The lead over Redis 8 on `GET` at 4 cores, no |

## What happens to a request

[`kosh-loadgen`](../bench/loadgen.cpp) decides when each request is due before the run starts. Latency counts from that moment, so time spent waiting for a busy server is part of it. Every request due in the measured part of the run ends in exactly one of seven outcomes:

| Outcome | Meaning |
|---|---|
| good | The right reply, within the deadline |
| late | The right reply, after the deadline |
| wrong | No value for a key that was written before, a wrong length, or an unexpected type |
| server error | An error reply |
| never sent | Still not sent when the run ended, because the server had stopped reading |
| no reply | Sent, and not answered by the end |
| connection lost | Its connection broke before the answer |

Their sum is the number of requests scheduled, and the tests check it. So nothing can drop out of the count, which is how a benchmark usually looks better than the server is.

## From runs to a capacity

**The target:** at least 99% of all scheduled requests good, and at most 0.1% wrong, refused or lost.

**A verdict per run.** A late generator can only make a server look worse. So a pass stands as long as the offered rate was really sent, and a failure counts only if the generator was on time. Otherwise the run is inconclusive.

**Who hit the limit** comes from the CPU time of each server thread and the lateness of the generator:

| Busiest server thread | Generator | Limited by |
|---|---|---|
| at least 90% busy | on time | the server |
| has time left | late | the generator |
| at least 90% busy | late | unclear |
| has time left | on time | unexplained, to be looked into |

**Capacity is two numbers:** the highest rate at which every repeat passed, and the lowest at which at least two of three failed. The limit is between them. If nothing failed, only the first is given, as "at least".

**No capacity on a bad day.** Before a study the machine must show that it is steady enough, with pass marks fixed beforehand. [One sitting failed that check](../bench/results/loadlab-capacity/README.md#the-first-sitting-which-failed) and gave no capacity.

## Try it

Linux, about half a minute. The numbers of this small scenario mean nothing; it shows the whole path, from two servers to a report:

```bash
cmake -B build && cmake --build build -j --target kosh-server kosh-loadgen
redis=$(bench/loadlab/get_engines.sh ~/loadlab-engines)      # Redis 8.10.3, checksum verified
python3 bench/loadlab/run.py bench/loadlab/scenarios/smoke.json --out ~/smoke --redis "$redis"
python3 bench/loadlab/analyze.py ~/smoke                     # writes ~/smoke/report.md
```

For your own question, copy [`smoke.json`](../bench/loadlab/scenarios/smoke.json) and change the traffic, the rates and the deadline. [Every field](../bench/loadlab/README.md#what-a-scenario-says).

## Repeat a study

A scenario and its seed decide every request: its key, its time and the order of the runs. Each result keeps the scenario, the commit, the machine's settings and the checksums of the programs. On an Ubuntu live USB, plugged in, with every other app closed:

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/madhavthesiya/kosh.git
bash kosh/bench/loadlab/sitting.sh skew-again large native   # or calibrate, or skew
```

It installs what is missing, checks the machine, runs the studies and packs the results into one file. These three take about four hours.

## Limits

- **One laptop.** Another CPU can give other ratios, not only other numbers.
- **Loopback.** Client and server share the machine, its memory and its heat. No real network was involved.
- **The clock couldn't be fixed.** The fast cores ran at 1.1 to 2.0 GHz depending on the load, whatever was set. Every run records its own clock, and each results page says where it differed.
- **A live USB keeps files in memory.** No result here says anything about a disk.
- **At most 2 server threads in the capacity studies,** as the generator needs the rest of the machine.

<br>

<p align="center">
  <sub><a href="BENCHMARKS.md">← Benchmarks</a> &nbsp;&nbsp;|&nbsp;&nbsp; <a href="HISTORY.md">History →</a></sub>
</p>
