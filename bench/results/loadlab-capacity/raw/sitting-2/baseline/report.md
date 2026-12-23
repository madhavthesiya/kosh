# baseline

How much uniform traffic can each server take with 99% of requests within 5 ms?

## Answer

The target: 99% of all scheduled requests answered rightly within 5 ms of the moment they were due, and at most 0.1% errors.

| Engine | Every run passed at (req/s) | Fails at (req/s) | Notes |
| --- | ---: | ---: | --- |
| kosh-1 | 894,000 | 1,040,000 | fewer than 3 repeats at some rates: a first look, not a result; undecided: 940,000 |
| kosh-2 | 879,000 | 924,000 | fewer than 3 repeats at some rates: a first look, not a result |
| redis-1 | 808,000 | 894,000 | fewer than 3 repeats at some rates: a first look, not a result; undecided: 850,000 |
| redis-2x | 1,250,000 | not reached | fewer than 3 repeats at some rates: a first look, not a result; undecided: 1,320,000, 1,390,000, 1,700,000; nothing failed: the real limit is higher |
| redis-io2 | 1,210,000 | not reached | fewer than 3 repeats at some rates: a first look, not a result; undecided: 1,280,000, 1,350,000, 1,420,000, 1,570,000, 1,920,000; nothing failed: the real limit is higher |

The real limit is between the two rates. An inconclusive run counts for neither.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="capacity-dark.svg">
  <img alt="Share of good requests at each offered rate, for each engine. The same numbers are in the tables below." src="capacity-light.svg" width="100%">
</picture>

## Conditions

- Intel(R) Core(TM) Ultra 5 125H, kernel 7.0.0-30-generic, no virtual machine
- SMT off, turbo on, power profile performance
- commit `018ebffb965d`, c++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0, RelWithDebInfo
- Redis server v=8.10.3 sha=00000000:1 malloc=jemalloc-5.3.0 bits=64 build=9d0db866afef2763
- kosh-server 4.0.0
- each run: a new server, every key written first, 3 s warm-up, 15 s measured
- **main**: 100% of the offered rate, poisson arrivals, 100,000 keys (uniform), 64-byte values, 10% SET, 64 connections
- **kosh-1**: Kosh, 1 thread, on CPUs 6; the generator on CPUs 9,10,11,12,13,14,15
- **kosh-2**: Kosh, 2 threads, on CPUs 3,6; the generator on CPUs 9,10,11,12,13,14,15
- **redis-1**: Redis, on CPUs 6; the generator on CPUs 9,10,11,12,13,14,15
- **redis-2x**: Redis, 2 processes, on CPUs 3,6; the generator on CPUs 9,10,11,12,13,14,15
- **redis-io2**: Redis, io-threads 2, on CPUs 3,6; the generator on CPUs 9,10,11,12,13,14,15

## Every rate

Percentiles come from the histograms of all repeats added together; in brackets, the lowest and highest single run. N/A means that at least one run couldn't state it.

### kosh-1

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 50,000 | 1 | 1 / 0 / 0 | 100% | 35% | – | 14.4 µs | N/A |
| 75,000 | 1 | 1 / 0 / 0 | 100% | 50% | – | 15.6 µs | N/A |
| 112,000 | 1 | 1 / 0 / 0 | 100% | 67% | – | 16.9 µs | N/A |
| 168,000 | 1 | 1 / 0 / 0 | 100% | 90% | – | 26.2 µs | 95.7 µs |
| 252,000 | 1 | 1 / 0 / 0 | 100% | 100% | – | 185 µs | 379 µs |
| 378,000 | 1 | 1 / 0 / 0 | 100% | 100% | – | 467 µs | 852 µs |
| 567,000 | 1 | 1 / 0 / 0 | 100% | 100% | – | 831 µs | 1.41 ms |
| 850,000 | 1 | 1 / 0 / 0 | 100% | 100% | – | 1.57 ms | 3.16 ms |
| 894,000 | 3 | 3 / 0 / 0 | 99.94% – 99.99% | 100% | – | 1.74 ms (1.66 ms – 1.89 ms) | 3.7 ms (3.44 ms – 4.01 ms) |
| 940,000 | 3 | 2 / 1 / 0 | 98.95% – 99.67% | 100% | server | 2.16 ms (2.1 ms – 2.31 ms) | 4.75 ms (4.52 ms – 5.05 ms) |
| 1,040,000 | 1 | 0 / 1 / 0 | 94.37% | 100% | server | 2.95 ms | 6.52 ms |
| 1,280,000 | 1 | 0 / 0 / 1 | 0.00% | 100% | unclear: server and generator both | 2.11 s | 2.53 s |

### kosh-2

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 100,000 | 1 | 1 / 0 / 0 | 100% | 50% | – | 22.8 µs | N/A |
| 150,000 | 1 | 1 / 0 / 0 | 100% | 66% | – | 25.5 µs | N/A |
| 224,000 | 1 | 1 / 0 / 0 | 100% | 81% | – | 29.6 µs | N/A |
| 336,000 | 1 | 1 / 0 / 0 | 100% | 95% | – | 51.5 µs | 157 µs |
| 504,000 | 1 | 1 / 0 / 0 | 100% | 100% | – | 183 µs | 561 µs |
| 756,000 | 1 | 1 / 0 / 0 | 99.96% | 100% | – | 475 µs | 2.02 ms |
| 836,000 | 1 | 1 / 0 / 0 | 99.88% | 100% | – | 668 µs | 3.15 ms |
| 879,000 | 3 | 3 / 0 / 0 | 99.48% – 99.57% | 100% | – | 823 µs (819 µs – 827 µs) | 4.23 ms (4.16 ms – 4.29 ms) |
| 924,000 | 3 | 1 / 2 / 0 | 98.01% – 99.03% | 100% | server | 995 µs (950 µs – 1.05 ms) | 5.51 ms (4.98 ms – 6.03 ms) |
| 971,000 | 2 | 0 / 2 / 0 | 95.18% – 95.66% | 100% | server | 1.29 ms (1.28 ms – 1.29 ms) | 8.13 ms (7.86 ms – 8.36 ms) |
| 1,020,000 | 1 | 0 / 1 / 0 | 89.69% | 100% | server | 1.66 ms | 11.5 ms |
| 1,130,000 | 1 | 0 / 1 / 0 | 62.90% | 100% | server | 3.47 ms | 33.3 ms |

### redis-1

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 50,000 | 1 | 1 / 0 / 0 | 100% | 42% | – | 16.1 µs | N/A |
| 75,000 | 1 | 1 / 0 / 0 | 100% | 60% | – | 17.9 µs | N/A |
| 112,000 | 1 | 1 / 0 / 0 | 100% | 76% | – | 20.2 µs | 59.6 µs |
| 168,000 | 1 | 1 / 0 / 0 | 100% | 96% | – | 39.2 µs | 166 µs |
| 252,000 | 1 | 1 / 0 / 0 | 100% | 100% | – | 268 µs | 524 µs |
| 378,000 | 1 | 1 / 0 / 0 | 100% | 100% | – | 504 µs | 967 µs |
| 567,000 | 1 | 1 / 0 / 0 | 100% | 100% | – | 897 µs | 1.68 ms |
| 694,000 | 1 | 1 / 0 / 0 | 100% | 100% | – | 1.3 ms | 2.46 ms |
| 768,000 | 1 | 1 / 0 / 0 | 100% | 100% | – | 1.62 ms | 3.08 ms |
| 808,000 | 3 | 3 / 0 / 0 | 99.98% – 99.99% | 100% | – | 1.9 ms (1.88 ms – 1.92 ms) | 3.62 ms (3.59 ms – 3.65 ms) |
| 850,000 | 3 | 2 / 1 / 0 | 98.67% – 99.95% | 100% | server | 2.29 ms (2.24 ms – 2.34 ms) | 4.75 ms (4.26 ms – 5.24 ms) |
| 894,000 | 2 | 0 / 2 / 0 | 95.23% – 98.50% | 100% | server | 2.77 ms (2.65 ms – 2.9 ms) | 5.57 ms (5.18 ms – 5.87 ms) |
| 940,000 | 1 | 0 / 1 / 0 | 89.00% | 100% | server | 3.28 ms | 6.19 ms |
| 1,040,000 | 1 | 0 / 0 / 1 | 0.00% | 100% | unclear: server and generator both | 1.57 s | 2.43 s |
| 1,280,000 | 1 | 0 / 0 / 1 | 0.00% | 100% | unclear: server and generator both | 4.83 s | N/A |

### redis-2x

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 100,000 | 1 | 1 / 0 / 0 | 100% | 43% | – | 16.6 µs | N/A |
| 150,000 | 1 | 1 / 0 / 0 | 100% | 57% | – | 16.9 µs | N/A |
| 224,000 | 1 | 1 / 0 / 0 | 100% | 77% | – | 21 µs | N/A |
| 336,000 | 1 | 1 / 0 / 0 | 100% | 96% | – | 37.6 µs | 131 µs |
| 504,000 | 1 | 1 / 0 / 0 | 100% | 100% | – | 142 µs | 297 µs |
| 756,000 | 1 | 1 / 0 / 0 | 100% | 100% | – | 276 µs | 541 µs |
| 1,130,000 | 1 | 1 / 0 / 0 | 100% | 100% | – | 524 µs | 1.07 ms |
| 1,250,000 | 3 | 3 / 0 / 0 | 99.42% – 99.99% | 100% | – | 750 µs (705 µs – 848 µs) | N/A |
| 1,320,000 | 3 | 0 / 0 / 3 | 31.56% – 43.60% | 100% | unclear: server and generator both | N/A | N/A |
| 1,390,000 | 1 | 0 / 0 / 1 | 24.70% | 100% | unclear: server and generator both | N/A | N/A |
| 1,700,000 | 1 | 0 / 0 / 1 | 0.00% | 100% | unclear: server and generator both | N/A | N/A |

### redis-io2

| Offered req/s | Runs | Pass / fail / inconclusive | Good requests | Busiest thread | Limited by | p50 | p99 |
| ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| 50,000 | 1 | 1 / 0 / 0 | 100% | 51% | – | 32.5 µs | 60.4 µs |
| 75,000 | 1 | 1 / 0 / 0 | 100% | 67% | – | 36.1 µs | 74.8 µs |
| 112,000 | 1 | 1 / 0 / 0 | 100% | 82% | – | 43.3 µs | 102 µs |
| 168,000 | 1 | 1 / 0 / 0 | 100% | 97% | – | 86 µs | 213 µs |
| 252,000 | 1 | 1 / 0 / 0 | 100% | 100% | – | 313 µs | 545 µs |
| 378,000 | 1 | 1 / 0 / 0 | 100% | 100% | – | 475 µs | 872 µs |
| 567,000 | 1 | 1 / 0 / 0 | 100% | 100% | – | 709 µs | 1.43 ms |
| 850,000 | 1 | 1 / 0 / 0 | 100% | 100% | – | 1.11 ms | 2.26 ms |
| 1,040,000 | 1 | 1 / 0 / 0 | 100% | 100% | – | 1.5 ms | 2.52 ms |
| 1,150,000 | 1 | 1 / 0 / 0 | 100% | 100% | – | 1.71 ms | 2.8 ms |
| 1,210,000 | 3 | 3 / 0 / 0 | 99.99% – 100% | 100% | – | 1.81 ms (1.79 ms – 1.83 ms) | N/A |
| 1,280,000 | 3 | 2 / 0 / 1 | 56.44% – 99.98% | 100% | unclear: server and generator both | N/A | N/A |
| 1,350,000 | 3 | 0 / 0 / 3 | 31.25% – 31.61% | 100% | unclear: server and generator both | N/A | N/A |
| 1,420,000 | 1 | 0 / 0 / 1 | 21.97% | 100% | unclear: server and generator both | N/A | N/A |
| 1,570,000 | 1 | 0 / 0 / 1 | 0.00% | 100% | unclear: server and generator both | N/A | N/A |
| 1,920,000 | 1 | 0 / 0 / 1 | 0.00% | 100% | unclear: server and generator both | N/A | N/A |

## Who owned the traffic

| Engine | Offered req/s | Share of the commands, by the thread or process that owns the key |
| --- | ---: | --- |
| kosh-2 | 100,000 | 49.7% · 50.3% |
| kosh-2 | 150,000 | 49.7% · 50.3% |
| kosh-2 | 224,000 | 49.7% · 50.3% |
| kosh-2 | 336,000 | 49.7% · 50.3% |
| kosh-2 | 504,000 | 49.7% · 50.3% |
| kosh-2 | 756,000 | 49.7% · 50.3% |
| kosh-2 | 836,000 | 49.7% · 50.3% |
| kosh-2 | 879,000 | 49.7% · 50.3% |
| kosh-2 | 924,000 | 49.7% · 50.3% |
| kosh-2 | 971,000 | 49.7% · 50.3% |
| kosh-2 | 1,020,000 | 49.8% · 50.2% |
| kosh-2 | 1,130,000 | 49.8% · 50.2% |
| redis-2x | 100,000 | 50.0% · 50.0% |
| redis-2x | 150,000 | 50.0% · 50.0% |
| redis-2x | 224,000 | 50.0% · 50.0% |
| redis-2x | 336,000 | 50.0% · 50.0% |
| redis-2x | 504,000 | 50.0% · 50.0% |
| redis-2x | 756,000 | 50.0% · 50.0% |
| redis-2x | 1,130,000 | 50.0% · 50.0% |
| redis-2x | 1,250,000 | 50.0% · 50.0% |
| redis-2x | 1,320,000 | 50.0% · 50.0% |
| redis-2x | 1,390,000 | 50.0% · 50.0% |
| redis-2x | 1,700,000 | 50.0% · 50.0% |

## Every run

| Run | Verdict | Good requests | Generator late (p99) | Server clock, MHz | Why |
| --- | --- | ---: | ---: | ---: | --- |
| round-1/001-redis-io2-168000-r1 | PASS | 100% | 6.97 µs | 1,997 | – |
| round-1/002-redis-2x-150000-r1 | PASS | 100% | 6.62 µs | 1,997 | – |
| round-1/003-kosh-2-100000-r1 | PASS | 100% | 6.01 µs | 1,988 | – |
| round-1/004-redis-1-75000-r1 | PASS | 100% | 5.79 µs | 1,990 | – |
| round-1/005-kosh-2-224000-r1 | PASS | 100% | 8.51 µs | 1,986 | – |
| round-1/006-kosh-2-336000-r1 | PASS | 100% | 11.1 µs | 1,989 | – |
| round-1/007-kosh-1-75000-r1 | PASS | 100% | 5.79 µs | 1,990 | – |
| round-1/008-redis-io2-112000-r1 | PASS | 100% | 5.92 µs | 1,984 | – |
| round-1/009-redis-2x-224000-r1 | PASS | 100% | 8.57 µs | 1,989 | – |
| round-1/010-kosh-1-112000-r1 | PASS | 100% | 6.08 µs | 1,986 | – |
| round-1/011-redis-io2-75000-r1 | PASS | 100% | 5.66 µs | 1,989 | – |
| round-1/012-redis-1-168000-r1 | PASS | 100% | 6.88 µs | 1,973 | – |
| round-1/013-redis-1-112000-r1 | PASS | 100% | 5.95 µs | 1,985 | – |
| round-1/014-kosh-2-150000-r1 | PASS | 100% | 7.13 µs | 1,987 | – |
| round-1/015-kosh-1-50000-r1 | PASS | 100% | 5.34 µs | 1,990 | – |
| round-1/016-redis-1-50000-r1 | PASS | 100% | 5.28 µs | 1,990 | – |
| round-1/017-redis-io2-50000-r1 | PASS | 100% | 5.21 µs | 1,989 | – |
| round-1/018-redis-2x-336000-r1 | PASS | 100% | 10.8 µs | 1,999 | – |
| round-1/019-redis-2x-100000-r1 | PASS | 100% | 6.17 µs | 1,993 | – |
| round-1/020-kosh-1-168000-r1 | PASS | 100% | 7.36 µs | 1,990 | – |
| round-2/001-redis-1-252000-r1 | PASS | 100% | 7.78 µs | 1,988 | – |
| round-2/002-redis-io2-252000-r1 | PASS | 100% | 8.16 µs | 1,985 | – |
| round-2/003-kosh-2-504000-r1 | PASS | 100% | 13.7 µs | 1,977 | – |
| round-2/004-kosh-1-252000-r1 | PASS | 100% | 8.1 µs | 1,964 | – |
| round-2/005-redis-2x-504000-r1 | PASS | 100% | 14 µs | 1,979 | – |
| round-3/001-redis-2x-756000-r1 | PASS | 100% | 21.5 µs | 1,985 | – |
| round-3/002-redis-1-378000-r1 | PASS | 100% | 9.28 µs | 2,000 | – |
| round-3/003-redis-io2-378000-r1 | PASS | 100% | 9.66 µs | 1,981 | – |
| round-3/004-kosh-1-378000-r1 | PASS | 100% | 9.47 µs | 1,832 | – |
| round-3/005-kosh-2-756000-r1 | PASS | 99.96% | 21.6 µs | 1,954 | – |
| round-4/001-redis-2x-1130000-r1 | PASS | 100% | 97.8 µs | 1,983 | – |
| round-4/002-kosh-2-1130000-r1 | FAIL | 62.90% | 82.9 µs | 1,973 | 62.91% good |
| round-4/003-redis-1-567000-r1 | PASS | 100% | 12.2 µs | 2,000 | – |
| round-4/004-redis-io2-567000-r1 | PASS | 100% | 13.1 µs | 1,995 | – |
| round-4/005-kosh-1-567000-r1 | PASS | 100% | 12.4 µs | 1,793 | – |
| round-5/001-kosh-2-924000-r1 | PASS | 99.03% | 30.5 µs | 1,984 | – |
| round-5/002-kosh-1-850000-r1 | PASS | 100% | 22.9 µs | 1,811 | – |
| round-5/003-redis-1-850000-r1 | PASS | 99.28% | 23 µs | 1,989 | – |
| round-5/004-redis-io2-850000-r1 | PASS | 100% | 24.1 µs | 1,985 | – |
| round-5/005-redis-2x-1700000-r1 | INCONCLUSIVE | 0.00% | 5.64 s | 1,984 | missed the target, but the generator was late itself |
| round-6/001-redis-2x-1390000-r1 | INCONCLUSIVE | 24.70% | 1.81 s | 1,988 | missed the target, but the generator was late itself |
| round-6/002-redis-io2-1280000-r1 | PASS | 99.98% | 741 µs | 1,985 | – |
| round-6/003-kosh-1-1280000-r1 | INCONCLUSIVE | 0.00% | 38.5 ms | 1,787 | missed the target, but the generator was late itself |
| round-6/004-redis-1-1280000-r1 | INCONCLUSIVE | 0.00% | 700 ms | 1,857 | missed the target, but the generator was late itself |
| round-6/005-kosh-2-1020000-r1 | FAIL | 89.69% | 43.3 µs | 1,979 | 89.70% good |
| round-7/001-redis-2x-1250000-r1 | PASS | 99.42% | 3.72 ms | 1,984 | – |
| round-7/002-kosh-1-1040000-r1 | FAIL | 94.37% | 41 µs | 1,815 | 94.38% good |
| round-7/003-redis-1-1040000-r1 | INCONCLUSIVE | 0.00% | 11.5 ms | 1,809 | missed the target, but the generator was late itself |
| round-7/004-redis-io2-1920000-r1 | INCONCLUSIVE | 0.00% | 9.06 s | 1,993 | missed the target, but the generator was late itself |
| round-7/005-kosh-2-971000-r1 | FAIL | 95.66% | 34.6 µs | 1,987 | 95.66% good |
| round-8/001-redis-1-940000-r1 | FAIL | 89.00% | 30.1 µs | 1,990 | 89.00% good |
| round-8/002-redis-2x-1320000-r1 | INCONCLUSIVE | 31.56% | 476 ms | 1,990 | missed the target, but the generator was late itself |
| round-8/003-kosh-2-924000-r1 | FAIL | 98.01% | 30.5 µs | 1,969 | 98.01% good |
| round-8/004-kosh-1-940000-r1 | FAIL | 98.95% | 33.8 µs | 1,839 | 98.96% good |
| round-8/005-redis-io2-1570000-r1 | INCONCLUSIVE | 0.00% | 3.81 s | 2,000 | missed the target, but the generator was late itself |
| round-8/006-kosh-2-971000-r1 | FAIL | 95.18% | 35.6 µs | 1,964 | 95.18% good |
| round-9/001-kosh-1-894000-r1 | PASS | 99.94% | 27.9 µs | 1,838 | – |
| round-9/002-kosh-2-836000-r1 | PASS | 99.88% | 25.5 µs | 1,970 | – |
| round-9/003-redis-1-894000-r1 | FAIL | 95.23% | 26.5 µs | 1,990 | 95.24% good |
| round-9/004-redis-io2-1420000-r1 | INCONCLUSIVE | 21.97% | 1.78 s | 1,979 | missed the target, but the generator was late itself |
| round-9/005-redis-2x-1250000-r1 | PASS | 99.99% | 1.5 ms | 1,987 | – |
| round-9/006-redis-2x-1320000-r1 | INCONCLUSIVE | 43.60% | 889 ms | 1,993 | missed the target, but the generator was late itself |
| round-10/001-kosh-2-879000-r1 | PASS | 99.57% | 27.4 µs | 1,917 | – |
| round-10/002-kosh-1-940000-r1 | PASS | 99.64% | 31.9 µs | 1,811 | – |
| round-10/003-redis-2x-1250000-r1 | PASS | 99.99% | 1.82 ms | 1,992 | – |
| round-10/004-redis-1-850000-r1 | FAIL | 98.67% | 24.1 µs | 1,990 | 98.68% good |
| round-10/005-redis-1-894000-r1 | FAIL | 98.50% | 26 µs | 1,989 | 98.51% good |
| round-10/006-redis-io2-1350000-r1 | INCONCLUSIVE | 31.25% | 1.39 s | 1,995 | missed the target, but the generator was late itself |
| round-10/007-redis-2x-1320000-r1 | INCONCLUSIVE | 31.71% | 1.23 s | 1,985 | missed the target, but the generator was late itself |
| round-10/008-kosh-1-894000-r1 | PASS | 99.99% | 24.2 µs | 1,807 | – |
| round-11/001-kosh-1-940000-r1 | PASS | 99.67% | 28.7 µs | 1,823 | – |
| round-11/002-redis-io2-1350000-r1 | INCONCLUSIVE | 31.61% | 1.25 s | 1,989 | missed the target, but the generator was late itself |
| round-11/003-kosh-2-879000-r1 | PASS | 99.57% | 26.6 µs | 1,964 | – |
| round-11/004-redis-io2-1280000-r1 | PASS | 99.88% | 877 µs | 1,985 | – |
| round-11/005-kosh-1-894000-r1 | PASS | 99.99% | 24.1 µs | 1,821 | – |
| round-11/006-redis-1-694000-r1 | PASS | 100% | 14.9 µs | 1,990 | – |
| round-11/007-kosh-2-924000-r1 | FAIL | 98.64% | 31.1 µs | 1,987 | 98.65% good |
| round-12/001-kosh-2-879000-r1 | PASS | 99.48% | 28.2 µs | 1,984 | – |
| round-12/002-redis-io2-1350000-r1 | INCONCLUSIVE | 31.25% | 814 ms | 1,989 | missed the target, but the generator was late itself |
| round-12/003-redis-1-768000-r1 | PASS | 100% | 18.8 µs | 2,000 | – |
| round-12/004-redis-io2-1280000-r1 | INCONCLUSIVE | 56.44% | 124 ms | 1,981 | missed the target, but the generator was late itself |
| round-13/001-redis-io2-1040000-r1 | PASS | 100% | 45.8 µs | 1,996 | – |
| round-13/002-redis-1-808000-r1 | PASS | 99.99% | 20.2 µs | 1,994 | – |
| round-14/001-redis-1-808000-r1 | PASS | 99.98% | 20.4 µs | 1,995 | – |
| round-14/002-redis-1-850000-r1 | PASS | 99.95% | 22.4 µs | 1,990 | – |
| round-14/003-redis-io2-1150000-r1 | PASS | 100% | 148 µs | 1,990 | – |
| round-15/001-redis-1-808000-r1 | PASS | 99.99% | 20.6 µs | 2,000 | – |
| round-15/002-redis-io2-1210000-r1 | PASS | 99.99% | 651 µs | 1,995 | – |
| round-16/001-redis-io2-1210000-r1 | PASS | 100% | 164 µs | 1,990 | – |
| round-17/001-redis-io2-1210000-r1 | PASS | 100% | 247 µs | 1,986 | – |

## Next

Rates that would tell more, as options for `run.py`:

- kosh-1: `--engines kosh-1 --rates 964000`
- kosh-2: `--engines kosh-2 --rates 901000`
- redis-1: `--engines redis-1 --rates 850000`
- redis-2x: `--engines redis-2x --rates 1560000`
- redis-io2: `--engines redis-io2 --rates 1510000`

## Reproduce

```bash
python3 bench/loadlab/run.py round-1/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-2/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-3/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-4/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-5/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-6/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-7/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-8/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-9/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-10/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-11/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-12/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-13/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-14/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-15/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-16/manifest.json --out NEW_DIR
python3 bench/loadlab/run.py round-17/manifest.json --out NEW_DIR
python3 bench/loadlab/analyze.py round-1 round-2 round-3 round-4 round-5 round-6 round-7 round-8 round-9 round-10 round-11 round-12 round-13 round-14 round-15 round-16 round-17
```

`analysis.json` has the exact command of every server and generator.
