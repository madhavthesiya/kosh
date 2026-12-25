# Hot keys

Server CPUs 3,6, generator CPUs 9,10,11,12,13,14,15.

| Check | Pass mark | Measured |  |
| --- | --- | --- | --- |
| health: latest request of the generator | < 5 ms | 334 µs | PASS |
| health: generator lateness, p99 | < 500 µs | 259 ns | PASS |
| health: request p99 | < 500 µs | 26 µs | PASS |
| repeat: p99 of 5 identical runs | all stated, within 10% | 43.8 µs to 44.8 µs, 2.3% apart | PASS |
| clock: during the repeats | within 5% of 2,000 (server) and 1,793 MHz (generator) in all | the same in 8 of 8 runs | PASS |
| clock: during the searches of 'skew' | within 5% of 2,000 (server) and 1,793 MHz (generator) in all | the same in 56 of 57 runs | **FAIL** |
| clock: during the searches of 'cache' | within 5% of 2,000 (server) and 1,793 MHz (generator) in all | the same in 44 of 53 runs | **FAIL** |

These runs had another clock than the rest, so they can't be compared with them:

- 0-5ms-zipf-2-0/round-5/004-redis-2x-531000-r1: the generator fell to 1701 MHz
- cache-1ms-uniform/round-1/003-kosh-1-600000-r1: the server fell to 1800 MHz
- cache-1ms-uniform/round-1/004-kosh-1-400000-r1: the server fell to 1800 MHz
- cache-1ms-uniform/round-2/001-kosh-1-490000-r1: the server fell to 1800 MHz
- cache-1ms-uniform/round-3/002-kosh-1-443000-r1: the server fell to 1800 MHz
- cache-1ms-uniform/round-4/002-kosh-1-421000-r1: the server fell to 1800 MHz
- cache-1ms-uniform/round-5/002-kosh-1-421000-r1: the server fell to 1800 MHz
- cache-1ms-uniform/round-5/003-kosh-1-443000-r1: the server fell to 1800 MHz
- cache-1ms-uniform/round-6/001-kosh-1-443000-r1: the server fell to 1800 MHz
- cache-1ms-uniform/round-6/002-kosh-1-421000-r1: the server fell to 1800 MHz

## Clock

| Clock tried, MHz | For two minutes | Server's lowest, MHz | Generator's mean, MHz |
| ---: | --- | ---: | ---: |
| 2,000 | held | 2,000 | 1,982 |

Every CPU was set to 1,800 MHz. The server's really ran at 2,000 and the generator's at 1,793.

## Repeats

| Arrivals | p99 of each run | Generator late, p99 | Runs that could state a p99 |
| --- | ---: | ---: | ---: |
| constant | 43.8 µs · 43.8 µs · 44.8 µs · 44 µs · 44 µs | 1.56 µs · 1.65 µs · 1.7 µs · 1.56 µs · 1.66 µs | 5 |
| poisson | 67.1 µs · 67.1 µs · 65.3 µs | 8.13 µs · 8.13 µs · 8 µs | 0 |

## Hot keys, 99% within 0.5 ms

| Server | Keys | Busiest owner's share | Every run passed at | Fails at | H1 predicts | Capacity is | Notes |
| --- | --- | ---: | ---: | ---: | ---: | --- | --- |
| kosh-2 | uniform | 50.13% | 466,000 | 490,000 | – | – | fewer than 3 repeats at some rates: a first look, not a result |
| kosh-2 | Zipf 1.5 | 62.12% | 515,000 | 542,000 | 376,000 – 395,000 | more than H1 predicts | fewer than 3 repeats at some rates: a first look, not a result |
| kosh-2 | Zipf 2.0 | 74.43% | 515,000 | 542,000 | 314,000 – 330,000 | more than H1 predicts | fewer than 3 repeats at some rates: a first look, not a result |
| redis-2x | uniform | 50.02% | 700,000 | 775,000 | – | – | fewer than 3 repeats at some rates: a first look, not a result; undecided: 737,000 |
| redis-2x | Zipf 1.5 | 67.92% | 593,000 | 627,000 | 516,000 – 571,000 | more than H1 predicts | fewer than 3 repeats at some rates: a first look, not a result |
| redis-2x | Zipf 2.0 | 78.32% | 502,000 | 531,000 | 447,000 – 495,000 | more than H1 predicts | fewer than 3 repeats at some rates: a first look, not a result |

## Hot keys or few keys, one CPU, 99% within 1 ms

| Server | Keys | Every run passed at | Fails at | Notes |
| --- | --- | ---: | ---: | --- |
| kosh-1 | uniform | 421,000 | 443,000 | fewer than 3 repeats at some rates: a first look, not a result |
| kosh-1 | Zipf 2.0 | 631,000 | 664,000 | fewer than 3 repeats at some rates: a first look, not a result |
| kosh-1 | uniform, 1,000 keys | 600,000 | 631,000 | fewer than 3 repeats at some rates: a first look, not a result |
| redis-1 | uniform | 380,000 | 407,000 | fewer than 3 repeats at some rates: a first look, not a result |
| redis-1 | Zipf 2.0 | 407,000 | 436,000 | fewer than 3 repeats at some rates: a first look, not a result |
| redis-1 | uniform, 1,000 keys | 407,000 | 436,000 | fewer than 3 repeats at some rates: a first look, not a result |

Does the cache explain it?

- kosh-1: yes: few keys are as fast as hot ones
- redis-1: yes: few keys are as fast as hot ones
