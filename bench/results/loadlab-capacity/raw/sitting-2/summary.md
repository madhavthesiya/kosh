# Calibration

Server CPUs 0,1,3,6, generator CPUs 9,10,11,12,13,14,15.

| Check | Pass mark | Measured |  |
| --- | --- | --- | --- |
| health: latest request of the generator | < 5 ms | 1.73 µs | PASS |
| health: generator lateness, p99 | < 500 µs | 263 ns | PASS |
| health: request p99 | < 500 µs | 28.4 µs | PASS |
| repeat: p99 of 5 identical runs | all stated, within 10% | 43.3 µs to 44.3 µs, 2.4% apart | PASS |
| clock: during the repeats | within 5% of 1800 MHz in all | held in 8 of 8 runs | PASS |
| clock: during the baseline | within 5% of 1800 MHz in all | held in 88 of 90 runs | **FAIL** |

The clock fell in these runs, so their servers were slower than the others:

- baseline/round-10/001-kosh-2-879000-r1: 775 MHz
- baseline/round-6/003-kosh-1-1280000-r1: 1700 MHz

## Clock

| Clock tried, MHz | Under the heaviest load | Lowest, MHz |
| ---: | --- | ---: |
| 2,000 | held | 1,900 |

Every CPU ran at a fixed 1,800 MHz.

## Repeats

| Arrivals | p99 of each run | Generator late, p99 | Runs that could state a p99 |
| --- | ---: | ---: | ---: |
| constant | 43.8 µs · 43.3 µs · 43.8 µs · 44.3 µs · 43.8 µs | 1.77 µs · 1.78 µs · 1.83 µs · 1.8 µs · 1.81 µs | 5 |
| poisson | 57.9 µs · 56.8 µs · 57.6 µs | 8.89 µs · 8.77 µs · 8.7 µs | 0 |

## Threads

| Kosh threads | Generator threads | Every run passed at | Fails at | Notes |
| ---: | --- | ---: | ---: | --- |
| 4 | all | 471,000 | not reached | fewer than 3 repeats at some rates: a first look, not a result; undecided: 496,000, 522,000, 549,000, 672,000; nothing failed: the real limit is higher |
| 3 | all | 558,000 | not reached | fewer than 3 repeats at some rates: a first look, not a result; undecided: 587,000, 617,000, 756,000; nothing failed: the real limit is higher |
| 2 | all | 795,000 | 879,000 | fewer than 3 repeats at some rates: a first look, not a result; undecided: 836,000 |
| 2 | half | 504,000 | not reached | fewer than 3 repeats at some rates: a first look, not a result; undecided: 530,000, 795,000, 879,000; nothing failed: the real limit is higher |

**The studies use 2 threads**: the server failed while the generator was on time, but half the generator threads don't agree.

## Baseline

| Engine | Every run passed at | Fails at | Search settled | Notes |
| --- | ---: | ---: | --- | --- |
| kosh-1 | 894,000 | 1,040,000 | yes | fewer than 3 repeats at some rates: a first look, not a result; undecided: 940,000 |
| kosh-2 | 879,000 | 924,000 | yes | fewer than 3 repeats at some rates: a first look, not a result |
| redis-1 | 808,000 | 894,000 | yes | fewer than 3 repeats at some rates: a first look, not a result; undecided: 850,000 |
| redis-2x | 1,250,000 | not reached | yes | fewer than 3 repeats at some rates: a first look, not a result; undecided: 1,320,000, 1,390,000, 1,700,000; nothing failed: the real limit is higher |
| redis-io2 | 1,210,000 | not reached | yes | fewer than 3 repeats at some rates: a first look, not a result; undecided: 1,280,000, 1,350,000, 1,420,000, 1,570,000, 1,920,000; nothing failed: the real limit is higher |
