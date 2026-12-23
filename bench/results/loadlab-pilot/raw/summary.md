# M0 pilot summary

- When: 2026-12-23 07:23:50 +0000
- Virtualization: none
- Kernel: 7.0.0-30-generic
- SMT: off, no_turbo: 0, power profile: performance
- Commit: a74f616d11bf990eb5a12b3715b6c1696ca7feb1

## T1

- PASS: generator lateness, max: 5.3 µs (needs < 5 ms)
- PASS: generator lateness, p99: 177 ns (needs < 500 µs)
- PASS: request p99: 20.7 µs (needs < 500 µs)

p50 13.0 µs, p99 20.7 µs (ok), p99.9 34.8 µs, max 3.79 ms; generator lateness p99 177 ns, max 5.3 µs

## T2

- FAIL: p99 stated in every run: 2 (needs 3 of 3)
- FAIL: p99 spread (max/min - 1): None (needs <= 10%)

- Run 1: p50 8.7 µs, p99 10.4 µs (ok), p99.9 24.6 µs, max 2.93 ms; generator lateness p99 136 ns, max 23.5 µs
- Run 2: p50 8.7 µs, p99 N/A (client_late), p99.9 N/A, max 3.10 ms; generator lateness p99 2.0 µs, max 72.6 µs
- Run 3: p50 8.7 µs, p99 10.2 µs (ok), p99.9 22.9 µs, max 421.6 µs; generator lateness p99 135 ns, max 400.0 µs

Published on WSL2 (bench/results/shard-per-core): p50 631.0 µs, p99 1.47 ms.

## T4


| rate | gen threads | p99 | lateness p99 | generator on time | within 5 ms | unanswered | busiest server thread |
|---:|---:|---:|---:|---|---|---:|---:|
| 25000 | 2 | 25.9 µs (ok) | 135 ns | True | True | 0 | 0.063 |
| 25000 | 4 | 24.4 µs (ok) | 135 ns | True | True | 0 | 0.062 |
| 25000 | 6 | 26.0 µs (ok) | 243 ns | True | True | 0 | 0.065 |
| 50000 | 4 | 24.4 µs (ok) | 160 ns | True | True | 0 | 0.131 |
| 50000 | 6 | 181.2 µs (ok) | 5.7 µs | True | True | 0 | 0.316 |
| 50000 | 2 | 28.2 µs (ok) | 2.0 µs | True | True | 0 | 0.162 |
| 100000 | 6 | 41.5 µs (ok) | 401 ns | True | True | 0 | 0.393 |
| 100000 | 2 | 33.5 µs (ok) | 1.4 µs | True | True | 0 | 0.335 |
| 100000 | 4 | 38.4 µs (ok) | 393 ns | True | True | 0 | 0.356 |
| 150000 | 2 | 41.2 µs (ok) | 2.8 µs | True | True | 0 | 0.492 |
| 150000 | 4 | 43.5 µs (ok) | 2.1 µs | True | True | 0 | 0.522 |
| 150000 | 6 | 50.4 µs (ok) | 1.8 µs | True | True | 0 | 0.539 |
| 200000 | 4 | 49.4 µs (ok) | 2.3 µs | True | True | 0 | 0.623 |
| 200000 | 6 | 47.1 µs (ok) | 2.9 µs | True | True | 0 | 0.634 |
| 200000 | 2 | 49.9 µs (ok) | 3.3 µs | True | True | 0 | 0.596 |
| 300000 | 6 | 56.1 µs (ok) | 3.3 µs | True | True | 0 | 0.805 |
| 300000 | 2 | N/A (client_late) | 160.43 ms | False | False | 0 | 0.717 |
| 300000 | 4 | 63.5 µs (ok) | 4.3 µs | True | True | 0 | 0.779 |
| 400000 | 2 | N/A (client_late) | 4.110 s | False | False | 0 | 0.718 |
| 400000 | 4 | N/A (client_late) | 118.3 µs | True | False | 0 | 0.855 |
| 400000 | 6 | 73.2 µs (ok) | 5.5 µs | True | True | 0 | 0.908 |
| 600000 | 4 | N/A (client_late) | 4.933 s | False | False | 0 | 0.873 |
| 600000 | 6 | N/A (client_late) | 63.96 ms | False | False | 0 | 0.981 |
| 800000 | 6 | N/A (client_late) | 3.758 s | False | False | 0 | 0.976 |
| 800000 | 4 | N/A (client_late) | 10.469 s | False | False | 3 | 0.888 |

Generator on time up to (by generator threads): {2: 200000, 4: 400000, 6: 400000}
...and Kosh within 5 ms up to: {2: 200000, 4: 300000, 6: 400000}

## T5


Rate 150000 (50% of T4's highest rate with the generator on time and p99 within 5 ms), 4 generator threads.

- 64 connections: p99 44.3 µs
- 128 connections: p99 45.3 µs
- 64 connections: p99 44.8 µs
- 128 connections: p99 44.8 µs

## T3

- PASS: CPU per request, mean of last 5 runs vs first 5: +1.2% (needs within ±5%)

Rate 210000 (70% of T4's highest rate with the generator on time and p99 within 5 ms), 4 generator threads.

| run | CPU µs per request | fast cores MHz | p99 |
|---:|---:|---:|---:|
| 1 | 12.251 | 1988 | 51.2 µs |
| 2 | 12.242 | 1988 | 50.9 µs |
| 3 | 12.281 | 1975 | 50.9 µs |
| 4 | 12.3 | 1964 | 50.9 µs |
| 5 | 12.261 | 1978 | 50.9 µs |
| 6 | 12.344 | 1965 | 51.2 µs |
| 7 | 12.279 | 1974 | 50.9 µs |
| 8 | 12.332 | 1958 | 50.9 µs |
| 9 | 12.324 | 1971 | 51.2 µs |
| 10 | 12.333 | 1960 | 50.9 µs |
| 11 | 12.328 | 1956 | 51.2 µs |
| 12 | 12.291 | 1960 | 50.9 µs |
| 13 | 12.334 | 1929 | 52.2 µs |
| 14 | 12.362 | 1938 | 52.7 µs |
| 15 | 12.368 | 1935 | 52.2 µs |
| 16 | 12.398 | 1928 | 51.5 µs |
| 17 | 12.371 | 1935 | 51.5 µs |
| 18 | 12.459 | 1972 | 51.2 µs |
| 19 | 12.372 | 1942 | 50.9 µs |
| 20 | 12.398 | 1937 | 51.7 µs |
| 21 | 12.423 | 1942 | 51.7 µs |
| 22 | 12.434 | 1924 | 52.2 µs |
| 23 | 12.434 | 1921 | 51.5 µs |
| 24 | 12.511 | 1907 | 53.0 µs |
| 25 | 12.404 | 1923 | 51.2 µs |
| 26 | 12.416 | 1932 | 51.7 µs |
| 27 | 12.389 | 1946 | 51.2 µs |
| 28 | 12.405 | 1917 | 52.2 µs |
| 29 | 12.441 | 1938 | 51.2 µs |
| 30 | 12.425 | 1924 | 51.5 µs |

