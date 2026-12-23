# LoadLab calibration and baseline capacity

**Not measured yet.** This page has only the plan and the pass marks, so that they are on record before the first run.

The [pilot](../loadlab-pilot/README.md) left one test failed (repeatability) and two questions open: how many server threads the studies can use, and how far they get with uniform keys.

## What will be measured

Native Linux on the same laptop, a 5 ms deadline, 100,000 keys, 64-byte values, 10% SET, 64 connections. The server gets the fast cores and the generator the slow ones.

| Step | Pass mark, or how it decides |
|---|---|
| **Health:** 2 min at 1,000 req/s | generator lateness: max < 5 ms, p99 < 500 µs; request p99 < 500 µs |
| **Repeat:** 5 runs at 200,000 req/s on 4 threads, a new server for each | every p99 stated, the highest within 10% of the lowest |
| **Threads:** the capacity of Kosh on 4, 3 and 2 threads, with 6 and with 3 generator threads | the most threads for which both find overlapping bounds |
| **Baseline:** Kosh and Redis 8 on one CPU and on as many as that chose, Redis also with io-threads | none, it's a measurement: at least 3 runs at each bound |

If health or repeat fails, no capacity is measured in that sitting.

The repeat check sends evenly spaced requests, as the pilot's runs did. With random arrivals, requests that are due together wait for each other inside the generator, and it then refuses to state a p99 of some 50 µs however steady the machine is. Three runs with random arrivals are recorded without a pass mark. Everything after that uses random arrivals.

The same sitting answers three questions from earlier changes: whether the smoke scenario works on native Linux, what the counters of `INFO threads` cost in instructions per request, and whether 256 KiB values make the small requests' generator late (pass mark: at most 500 µs late at p99).

## Running it

On the Ubuntu live USB, plugged in, with every other app closed:

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/madhavthesiya/kosh.git
bash kosh/bench/results/loadlab-capacity/scripts/sitting.sh     # about an hour, writes ~/m6.tar.gz
```
