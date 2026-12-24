# Hot keys

Server CPUs 3,6, generator CPUs 9,10,11,12,13,14,15.

| Check | Pass mark | Measured |  |
| --- | --- | --- | --- |
| health: latest request of the generator | < 5 ms | 2.02 µs | PASS |
| health: generator lateness, p99 | < 500 µs | 263 ns | PASS |
| health: request p99 | < 500 µs | 28.9 µs | PASS |
| repeat: p99 of 5 identical runs | all stated, within 10% | 44.3 µs to 44.5 µs, 0.6% apart | PASS |
| clock: during the repeats | within 5% of 1,997 (server) and 1,794 MHz (generator) in all | the same in 8 of 8 runs | PASS |
| clock: during the searches | within 5% of 1,997 (server) and 1,794 MHz (generator) in all | the same in 162 of 172 runs | **FAIL** |
| clock: during the shifts | within 5% of 1,997 (server) and 1,794 MHz (generator) in all | the same in 6 of 6 runs | PASS |

These runs had another clock than the rest, so they can't be compared with them:

- 1ms-uniform/round-1/003-kosh-1-300000-r1: the server fell to 1868 MHz
- 1ms-uniform/round-1/008-kosh-1-500000-r1: the server fell to 1800 MHz
- 1ms-uniform/round-2/002-kosh-1-387000-r1: the server fell to 1800 MHz
- 1ms-uniform/round-3/002-kosh-1-440000-r1: the server fell to 1800 MHz
- 1ms-uniform/round-4/004-kosh-1-413000-r1: the server fell to 1800 MHz
- 1ms-uniform/round-5/002-kosh-1-440000-r1: the server fell to 1800 MHz
- 1ms-uniform/round-5/004-kosh-1-413000-r1: the server fell to 1800 MHz
- 1ms-uniform/round-6/002-kosh-1-413000-r1: the server fell to 1800 MHz
- 1ms-uniform/round-6/006-kosh-1-440000-r1: the server fell to 1800 MHz
- 5ms-uniform/round-4/001-kosh-2-950000-r1: the server fell to 1803 MHz

## Clock

| Clock tried, MHz | For two minutes | Server's lowest, MHz | Generator's mean, MHz |
| ---: | --- | ---: | ---: |
| 2,000 | held | 2,000 | 1,984 |

Every CPU was set to 1,800 MHz. The server's really ran at 1,997 and the generator's at 1,794.

## Repeats

| Arrivals | p99 of each run | Generator late, p99 | Runs that could state a p99 |
| --- | ---: | ---: | ---: |
| constant | 44.3 µs · 44.5 µs · 44.5 µs · 44.5 µs · 44.5 µs | 1.57 µs · 1.5 µs · 1.82 µs · 1.85 µs · 1.55 µs | 5 |
| poisson | 64.8 µs · 65.5 µs · 65 µs | 7.9 µs · 7.97 µs · 8.06 µs | 0 |

## Hot keys, 99% within 1 ms

| Server | Keys | Busiest owner's share | Every run passed at | Fails at | H1 predicts | Capacity is | Notes |
| --- | --- | ---: | ---: | ---: | ---: | --- | --- |
| kosh-1 | uniform | 100% | 413,000 | 440,000 | – | – | fewer than 3 repeats at some rates: a first look, not a result |
| kosh-1 | Zipf 1.5 | 100% | 612,000 | 644,000 | 413,000 – 440,000 | more than H1 predicts | fewer than 3 repeats at some rates: a first look, not a result |
| kosh-1 | Zipf 2.0 | 100% | 612,000 | 644,000 | 413,000 – 440,000 | more than H1 predicts | fewer than 3 repeats at some rates: a first look, not a result |
| kosh-2 | uniform | 50.14% | 612,000 | 650,000 | – | – | fewer than 3 repeats at some rates: a first look, not a result |
| kosh-2 | Zipf 1.5 | 62.13% | 650,000 | 684,000 | 494,000 – 525,000 | more than H1 predicts | fewer than 3 repeats at some rates: a first look, not a result |
| kosh-2 | Zipf 2.0 | 74.43% | 650,000 | 684,000 | 412,000 – 438,000 | more than H1 predicts | fewer than 3 repeats at some rates: a first look, not a result |
| redis-1 | uniform | 100% | 387,000 | 413,000 | – | – | fewer than 3 repeats at some rates: a first look, not a result |
| redis-1 | Zipf 1.5 | 100% | 387,000 | 440,000 | 387,000 – 413,000 | as H1 predicts | fewer than 3 repeats at some rates: a first look, not a result; undecided: 413,000 |
| redis-1 | Zipf 2.0 | 100% | 413,000 | 440,000 | 387,000 – 413,000 | more than H1 predicts | fewer than 3 repeats at some rates: a first look, not a result |
| redis-2x | uniform | 50.02% | 1,100,000 | not reached | – | – | fewer than 3 repeats at some rates: a first look, not a result; undecided: 1,160,000, 1,220,000, 1,500,000; nothing failed: the real limit is higher |
| redis-2x | Zipf 1.5 | 67.91% | 826,000 | not reached | 810,000 – not reached | undecided: a bound is missing | fewer than 3 repeats at some rates: a first look, not a result; undecided: 880,000, 1,000,000; nothing failed: the real limit is higher |
| redis-2x | Zipf 2.0 | 78.32% | 727,000 | not reached | 703,000 – not reached | undecided: a bound is missing | fewer than 3 repeats at some rates: a first look, not a result; undecided: 775,000, 1,000,000; nothing failed: the real limit is higher |

## Hot keys, 99% within 5 ms

| Server | Keys | Busiest owner's share | Every run passed at | Fails at | H1 predicts | Capacity is | Notes |
| --- | --- | ---: | ---: | ---: | ---: | --- | --- |
| kosh-2 | uniform | 50.14% | 880,000 | 950,000 | – | – | fewer than 3 repeats at some rates: a first look, not a result |
| kosh-2 | Zipf 1.5 | 62.13% | 999,000 | 1,050,000 | 710,000 – 767,000 | more than H1 predicts | fewer than 3 repeats at some rates: a first look, not a result |
| kosh-2 | Zipf 2.0 | 74.44% | 999,000 | 1,100,000 | 593,000 – 640,000 | more than H1 predicts | fewer than 3 repeats at some rates: a first look, not a result; undecided: 1,050,000 |
| redis-2x | uniform | 50.02% | 1,240,000 | not reached | – | – | fewer than 3 repeats at some rates: a first look, not a result; undecided: 1,300,000; nothing failed: the real limit is higher |
| redis-2x | Zipf 1.5 | 67.91% | 900,000 | not reached | 913,000 – not reached | undecided: a bound is missing | fewer than 3 repeats at some rates: a first look, not a result; undecided: 986,000, 1,080,000, 1,300,000; nothing failed: the real limit is higher |
| redis-2x | Zipf 2.0 | 78.32% | 773,000 | not reached | 792,000 – not reached | undecided: a bound is missing | fewer than 3 repeats at some rates: a first look, not a result; undecided: 813,000, 900,000, 1,300,000; nothing failed: the real limit is higher |

## The hot keys change owners at 30 s

| Server | Offered req/s | Worst second before | Bad seconds before | Worst second after | Bad seconds after | Good for good after |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| kosh-2 | 520,000 | 99.88% | 0 | 99.85% | 0 | 0 s |
| kosh-2 | 520,000 | 99.89% | 0 | 99.86% | 0 | 0 s |
| kosh-2 | 520,000 | 99.81% | 0 | 99.87% | 0 | 0 s |
| redis-2x | 582,000 | 99.70% | 0 | 99.88% | 0 | 0 s |
| redis-2x | 582,000 | 99.80% | 0 | 99.85% | 0 | 0 s |
| redis-2x | 582,000 | 99.80% | 0 | 99.86% | 0 | 0 s |
