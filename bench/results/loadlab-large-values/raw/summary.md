# Large values next to small ones

Server CPUs 3,6, generator CPUs 9,10,11,12,13,14,15.

| Check | Pass mark | Measured |  |
| --- | --- | --- | --- |
| health: latest request of the generator | < 5 ms | 347 µs | PASS |
| health: generator lateness, p99 | < 500 µs | 261 ns | PASS |
| health: request p99 | < 500 µs | 26 µs | PASS |
| repeat: p99 of 5 identical runs | all stated, within 10% | 44.3 µs to 44.8 µs, 1.2% apart | PASS |
| clock: during the repeats | within 5% of 1,999 (server) and 1,792 MHz (generator) in all | the same in 8 of 8 runs | PASS |
| clock: during the small requests alone | within 5% of 1,999 (server) and 1,792 MHz (generator) in all | the same in 19 of 27 runs | **FAIL** |
| the commands ran on the threads chosen | in every run | in every run | PASS |
| clock: next to large requests | within 5% of 1,999 (server) and 1,792 MHz (generator) in all | the same in 27 of 57 runs | **FAIL** |

These runs had another clock than the rest, so they can't be compared with them:

- small/round-1/002-kosh-1-500000-r1: the server fell to 1800 MHz
- small/round-2/002-kosh-1-387000-r1: the server fell to 1800 MHz
- small/round-3/003-kosh-1-440000-r1: the server fell to 1800 MHz
- small/round-4/002-kosh-1-469000-r1: the server fell to 1800 MHz
- small/round-5/002-kosh-1-469000-r1: the server fell to 1800 MHz
- small/round-5/004-kosh-1-440000-r1: the server fell to 1800 MHz
- small/round-6/003-kosh-1-440000-r1: the server fell to 1800 MHz
- small/round-6/005-kosh-1-469000-r1: the server fell to 1800 MHz
- large/kosh-1-1/001-kosh-1-3000-r1: the server fell to 1800 MHz
- large/kosh-1-1/002-kosh-1-1500-r1: the server fell to 1800 MHz
- large/kosh-1-1/003-kosh-1-750-r1: the server fell to 1800 MHz
- large/kosh-1-1/004-kosh-1-250-r1: the server fell to 1810 MHz
- large/kosh-1-2/001-kosh-1-750-r1: the server fell to 1800 MHz
- large/kosh-1-2/002-kosh-1-250-r1: the server fell to 1800 MHz
- large/kosh-1-2/003-kosh-1-1500-r1: the server fell to 1800 MHz
- large/kosh-1-2/004-kosh-1-3000-r1: the server fell to 1800 MHz
- large/kosh-1-3/001-kosh-1-3000-r1: the server fell to 1800 MHz
- large/kosh-1-3/002-kosh-1-250-r1: the server fell to 1800 MHz
- large/kosh-1-3/003-kosh-1-1500-r1: the server fell to 1797 MHz
- large/kosh-1-3/004-kosh-1-750-r1: the server fell to 1800 MHz
- large/redis-1-1/001-redis-1-3000-r1: the server fell to 1800 MHz
- large/redis-1-1/002-redis-1-1500-r1: the server fell to 1800 MHz
- large/redis-1-1/003-redis-1-750-r1: the server fell to 1800 MHz
- large/redis-1-2/001-redis-1-750-r1: the server fell to 1802 MHz
- large/redis-1-2/002-redis-1-250-r1: the server fell to 1800 MHz
- large/redis-1-2/003-redis-1-1500-r1: the server fell to 1800 MHz
- large/redis-1-2/004-redis-1-3000-r1: the server fell to 1800 MHz
- large/redis-1-3/001-redis-1-3000-r1: the server fell to 1800 MHz
- large/redis-1-3/003-redis-1-1500-r1: the server fell to 1800 MHz
- large/redis-1-3/004-redis-1-750-r1: the server fell to 1800 MHz
- large/kosh-2-other-1/001-kosh-2-3000-r1: the server fell to 1800 MHz
- large/kosh-2-other-1/002-kosh-2-1500-r1: the server fell to 1844 MHz
- large/kosh-2-other-1/003-kosh-2-750-r1: the server fell to 1813 MHz
- large/kosh-2-other-2/003-kosh-2-1500-r1: the server fell to 1805 MHz
- large/kosh-2-other-2/004-kosh-2-3000-r1: the server fell to 1800 MHz
- large/kosh-2-other-3/001-kosh-2-3000-r1: the server fell to 1800 MHz
- large/kosh-2-other-3/003-kosh-2-1500-r1: the server fell to 1800 MHz
- large/kosh-2-other-3/004-kosh-2-750-r1: the server fell to 1856 MHz

## Clock

| Clock tried, MHz | For two minutes | Server's lowest, MHz | Generator's mean, MHz |
| ---: | --- | ---: | ---: |
| 2,000 | held | 2,000 | 1,982 |

Every CPU was set to 1,800 MHz. The server's really ran at 1,999 and the generator's at 1,792.

## Repeats

| Arrivals | p99 of each run | Generator late, p99 | Runs that could state a p99 |
| --- | ---: | ---: | ---: |
| constant | 44.8 µs · 44.8 µs · 44.3 µs · 44.3 µs · 44.3 µs | 1.79 µs · 1.56 µs · 1.53 µs · 1.54 µs · 1.55 µs | 5 |
| poisson | 65.5 µs · 66.6 µs · 65 µs | 8.13 µs · 8 µs · 8.06 µs | 0 |

## Small requests alone, 99% within 1 ms

| Server | Every run passed at | Fails at | Notes |
| --- | ---: | ---: | --- |
| kosh-1 | 440,000 | 469,000 | fewer than 3 repeats at some rates: a first look, not a result |
| kosh-2 | 612,000 | 650,000 | fewer than 3 repeats at some rates: a first look, not a result |
| redis-1 | 363,000 | 387,000 | fewer than 3 repeats at some rates: a first look, not a result |

## Small requests at half of that, next to large ones

Small requests per second: kosh-1 220,000, kosh-2 306,000, redis-1 182,000. Of the repeats, a p99 is that of all together (lowest – highest), and a share is the worst.

| Server | Large/s offered | Large MB/s | p99 of the small | Within 1 ms | Within 5 ms | All requests answered | Busiest thread | p99 against alone | CPU time of a large reply |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| kosh-1 | 0 | 0 | 256 µs (253 µs – 259 µs) | 99.98% | 100% | 100% | 99.64% | – | – |
| kosh-1 | 250 | 66 | 418 µs (414 µs – 424 µs) | 99.97% | 100% | 100% | 99.99% | 1.6× | N/A |
| kosh-1 | 750 | 200 | 610 µs (598 µs – 618 µs) | 99.94% | 100% | 100% | 99.99% | 2.4× | N/A |
| kosh-1 | 1,500 | 396 | 836 µs (831 µs – 840 µs) | 99.72% | 100% | 100% | 100.00% | 3.3× | N/A |
| kosh-1 | 3,000 | 787 | 1.35 ms (1.34 ms – 1.37 ms) | 94.06% | 100% | 100% | 99.92% | 5.3× | N/A |
| redis-1 | 0 | 0 | 212 µs (207 µs – 219 µs) | 99.98% | 100% | 100% | 98.71% | – | – |
| redis-1 | 250 | 66 | 336 µs (332 µs – 338 µs) | 99.99% | 100% | 100% | 99.42% | 1.6× | N/A |
| redis-1 | 750 | 200 | 524 µs (522 µs – 528 µs) | 99.96% | 100% | 100% | 99.93% | 2.5× | N/A |
| redis-1 | 1,500 | 396 | 795 µs (791 µs – 803 µs) | 99.86% | 100% | 100% | 99.99% | 3.7× | N/A |
| redis-1 | 3,000 | 787 | 1.31 ms (1.29 ms – 1.32 ms) | 93.48% | 100% | 100% | 100.07% | 6.2× | N/A |
| kosh-2-same | 0 | 0 | 161 µs (153 µs – 173 µs) | 99.96% | 99.99% | 100% | 97.21% | – | – |
| kosh-2-same | 250 | 66 | 264 µs (262 µs – 266 µs) | 99.96% | 99.99% | 100% | 98.14% | 1.6× | N/A |
| kosh-2-same | 750 | 200 | 358 µs (350 µs – 362 µs) | 99.92% | 99.97% | 100% | 98.50% | 2.2× | N/A |
| kosh-2-same | 1,500 | 396 | 463 µs (459 µs – 467 µs) | 99.96% | 100% | 100.00% | 98.85% | 2.9× | N/A |
| kosh-2-same | 3,000 | 787 | 729 µs (725 µs – 741 µs) | 99.76% | 100% | 100% | 99.49% | 4.5× | N/A |
| kosh-2-other | 0 | 0 | 161 µs (153 µs – 173 µs) | 99.96% | 99.99% | 100% | 97.21% | – | – |
| kosh-2-other | 250 | 66 | 242 µs (233 µs – 247 µs) | 99.99% | 100% | 100% | 98.21% | 1.5× | N/A |
| kosh-2-other | 750 | 200 | 295 µs (293 µs – 299 µs) | 99.95% | 99.99% | 100% | 97.85% | 1.8× | N/A |
| kosh-2-other | 1,500 | 396 | 377 µs (365 µs – 395 µs) | 99.89% | 99.97% | 100.00% | 97.50% | 2.3× | N/A |
| kosh-2-other | 3,000 | 787 | 573 µs (561 µs – 586 µs) | 99.86% | 99.98% | 100% | 97.56% | 3.6× | N/A |

Do the hypotheses hold?

- H1: kosh-1 yes, redis-1 yes, kosh-2-same yes, kosh-2-other yes
- H2: kosh-1 undecided, redis-1 undecided, kosh-2-same undecided, kosh-2-other undecided
- H3: 250 yes, 750 yes, 1500 yes, 3000 yes
- H4: 250 yes, 750 yes, 1500 no, 3000 no
