# LoadLab calibration and baseline capacity

**No capacity has been measured yet.** The first sitting, on 2026-12-23, passed the health check and failed the repeat check, so the script stopped there, as decided beforehand. The laptop's clock is the likely cause, and the next sitting fixes the clock. The pass marks below were on record before the first run and haven't changed.

The [pilot](../loadlab-pilot/README.md) left one test failed (repeatability) and two questions open: how many server threads the studies can use, and how far they get with uniform keys.

## The first sitting

Native Linux on an HP laptop with an Intel Core Ultra 5 125H, Ubuntu 26.04.1 live USB, kernel 7.0.0-30, SMT off, on mains power, commit `f7aa9c2`. Everything it wrote is in [`raw/sitting-1/`](raw/sitting-1/).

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

This is what the data fits, not a proof. A sitting at a fixed clock is the test of it.

**What changes:** one thing. Before anything else, the script looks for the highest clock that every fast core holds for a minute under the heaviest load, and fixes all cores one step below it. Every later run is checked for a fallen clock. A warm-up alone wouldn't do: a light run lets the power budget recover, and the next one would start with a burst again, so the order of the runs would show in the results.

### What it did answer

- **The smoke scenario works on native Linux:** 4 of 4 runs.
- **The counters of `INFO threads` cost next to nothing.** User instructions per request, median of 5 alternating runs (lowest – highest):

  | Threads | Before (`fdbab6e`) | After | Change |
  |---:|---:|---:|---:|
  | 1 | 3,581 (3,580 – 3,581) | 3,582 (3,582 – 3,582) | +0.03% |
  | 4 | 7,347 (7,332 – 7,363) | 7,360 (7,337 – 7,364) | +0.17% |

  On 4 threads the ranges overlap, so the change there isn't resolved.
- **256 KiB values don't make the small requests' generator late.** With 400 of them a second next to 100,000 small requests, it was 7.8 to 8.0 µs late at p99, against 5.9 to 6.1 µs without them. The mark was 500 µs.

## What will be measured

Native Linux on the same laptop, a fixed clock, a 5 ms deadline, 100,000 keys, 64-byte values, 10% SET, 64 connections. The server gets the fast cores and the generator the slow ones.

| Step | Pass mark, or how it decides |
|---|---|
| **Clock:** 2,000 MHz, then 1,800, 1,600, 1,400 and 1,200, a minute each under the heaviest load | the first that never falls by more than 5%; the runs use the one below it |
| **Health:** 2 min at 1,000 req/s | generator lateness: max < 5 ms, p99 < 500 µs; request p99 < 500 µs |
| **Repeat:** 5 runs at 200,000 req/s on 4 threads, a new server for each | every p99 stated, the highest within 10% of the lowest |
| **Threads:** the capacity of Kosh on 4, 3 and 2 threads, with 6 and with 3 generator threads | the most threads for which both find overlapping bounds |
| **Baseline:** Kosh and Redis 8 on one CPU and on as many as that chose, Redis also with io-threads | none, it's a measurement: at least 3 runs at each bound |

If health or repeat fails, no capacity is measured in that sitting. If no clock can be set or held, two minutes of full load take the place of a fixed one, and the repeat check decides. If the clock falls during a baseline run, that is reported with the run's name.

The repeat check sends evenly spaced requests, as the pilot's runs did. With random arrivals, requests that are due together wait for each other inside the generator, and it then refuses to state a p99 of some 50 µs however steady the machine is. Three runs with random arrivals are recorded without a pass mark. Everything after that uses random arrivals.

## Running it

On the Ubuntu live USB, plugged in, with every other app closed:

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/madhavthesiya/kosh.git
bash kosh/bench/results/loadlab-capacity/scripts/sitting.sh     # about an hour, writes ~/m6.tar.gz
```

`EXTRAS=1 bash ...` also repeats the three questions answered above ([`extras.py`](scripts/extras.py)).
