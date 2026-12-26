# The published benchmarks on native Linux

Server CPUs 0,1,3,6, generator CPUs 9,10,11,12,13,14,15.

| Check | Pass mark | Measured |  |
| --- | --- | --- | --- |
| health: latest request of the generator | < 5 ms | 20.8 µs | PASS |
| health: generator lateness, p99 | < 500 µs | 387 ns | PASS |
| health: request p99 | < 500 µs | 32.5 µs | PASS |
| repeat: p99 of 5 identical runs | all stated, within 10% | 45.3 µs to 46.3 µs, 2.3% apart | PASS |
| clock: during the repeats | within 5% of 1,595 (server) and 1,200 MHz (generator) in all | the same in 0 of 8 runs | **FAIL** |
| clock: during one_core | below 1,595 MHz in at most 2% | lower in 0.43% of the seconds | PASS |
| clock: during scaling | below 1,595 MHz in at most 2% | lower in 23.94% of the seconds | **FAIL** |
| scaling: every run gave a result | 0 failed | 0 failed | PASS |

These runs had another clock than the rest, so they can't be compared with them:

- repeat-constant/001-kosh-4-200000-r1: the server ran at 2000 MHz
- repeat-constant/002-kosh-4-200000-r2: the server ran at 2000 MHz
- repeat-constant/003-kosh-4-200000-r3: the server ran at 2000 MHz
- repeat-constant/004-kosh-4-200000-r4: the server ran at 2000 MHz
- repeat-constant/005-kosh-4-200000-r5: the server ran at 2000 MHz
- repeat-poisson/001-kosh-4-200000-r1: the server ran at 2000 MHz
- repeat-poisson/002-kosh-4-200000-r2: the server ran at 2000 MHz
- repeat-poisson/003-kosh-4-200000-r3: the server ran at 2000 MHz

## Clock

| Clock tried, MHz | For two minutes | Server's lowest, MHz | Generator's mean, MHz |
| ---: | --- | ---: | ---: |
| 2,000 | fell | 1,100 | 1,856 |
| 1,800 | fell | 1,400 | 1,265 |
| 1,600 | fell | 1,400 | 1,280 |
| 1,400 | fell | 1,400 | 1,245 |
| 1,200 | held | 1,500 | 1,197 |

Every CPU was set to 1,200 MHz. The server's really ran at 1,595 and the generator's at 1,200.

## Repeats

| Arrivals | p99 of each run | Generator late, p99 | Runs that could state a p99 |
| --- | ---: | ---: | ---: |
| constant | 46.3 µs · 46.1 µs · 45.8 µs · 46.3 µs · 45.3 µs | 2.5 µs · 2.56 µs · 2.54 µs · 2.54 µs · 2.61 µs | 5 |
| poisson | 71.7 µs · 69.1 µs · 68.6 µs | 14.7 µs · 14.1 µs · 14.1 µs | 0 |

## One core, against Redis 7.0.15, pipeline 16

Medians. *AOF on* writes to a file in RAM. The client has 2 CPUs.

| Test | AOF | Kosh req/s | Redis req/s | Kosh / Redis | Kosh ahead in | CPU per request, Kosh / Redis | Client's CPUs, most | Server's clock, Kosh / Redis |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| SET | on | 1,052,133 | 605,492 | 1.74× | 3 of 3 | 0.58× | 0.8 | 2,000 / 2,000 |
| GET | on | 1,428,163 | 1,126,443 | 1.27× | 3 of 3 | 0.78× | 1.0 | 1,900 / 2,000 |
| SET | off | 1,310,960 | 975,182 | 1.34× | 3 of 3 | 0.75× | 0.9 | 1,900 / 2,000 |
| GET | off | 1,428,061 | 1,126,380 | 1.27× | 3 of 3 | 0.79× | 1.0 | 1,900 / 2,000 |

## Cores

Thousands of requests per second, the median, and at what clock the server's cores ran on average, in GHz. The CPU chooses it by the load, so it differs between servers. \* The client was nearly full in at least one round, so the server may be faster.

**GET, pipeline 1**

| Server | 1 core | 2 cores | 4 cores |
| --- | ---: | ---: | ---: |
| kosh | 188 (2.00) | 355\* (2.00) | 368\* (2.00) |
| locked | 192 (1.96) | 355\* (2.00) | 368\* (2.00) |
| redis8 | 168 (1.97) | 174 (1.99) | 342\* (1.60) |
| valkey | 171 (2.00) | 181 (2.00) | 342\* (1.84) |
| nredis | – | 343\* (2.00) | 347\* (1.50) |
| kosh-main | 192 (1.95) | – | – |
| redis7 | 162 (1.93) | – | – |

**GET, pipeline 16**

| Server | 1 core | 2 cores | 4 cores |
| --- | ---: | ---: | ---: |
| kosh | 903 (1.50) | 1,450 (1.56) | 2,103 (1.86) |
| locked | 939 (1.49) | 1,153 (1.70) | 1,211 (1.81) |
| redis8 | 825 (1.74) | 1,077 (1.73) | 1,953 (1.70) |
| valkey | 591 (1.44) | 922 (1.73) | 912 (1.70) |
| nredis | – | 1,650 (1.76) | 2,518 (1.10) |
| kosh-main | 939 (1.50) | – | – |
| redis7 | 520 (1.30) | – | – |

**SET, pipeline 16**

| Server | 1 core | 2 cores | 4 cores |
| --- | ---: | ---: | ---: |
| kosh | 878 (1.51) | 1,429 (1.61) | 2,152 (1.88) |
| locked | 921 (1.50) | 1,197 (1.69) | 1,086 (1.30) |
| redis8 | 709 (1.80) | 806 (1.65) | 1,571 (1.57) |
| valkey | 529 (1.50) | 761 (1.80) | 715 (1.74) |
| nredis | – | 1,519 (1.84) | 2,103 (1.10) |
| kosh-main | 895 (1.45) | – | – |
| redis7 | 467 (1.40) | – | – |

**SET, pipeline 16, AOF in RAM**

| Server | 1 core | 2 cores | 4 cores |
| --- | ---: | ---: | ---: |
| kosh | 573 (1.60) | 1,197 (1.67) | 2,264 (1.80) |
| redis8 | 418 (1.84) | 680 (1.76) | 773 (1.71) |
| valkey | 336 (1.60) | 442 (1.86) | 456 (1.80) |
| nredis | – | 943 (1.84) | 1,268 (1.10) |
| kosh-main | 591 (1.55) | – | – |
| redis7 | 287 (1.50) | – | – |
