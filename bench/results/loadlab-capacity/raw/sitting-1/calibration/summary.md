# Calibration

Server CPUs 0,1,3,6, generator CPUs 9,10,11,12,13,14,15.

| Check | Pass mark | Measured |  |
| --- | --- | --- | --- |
| health: latest request of the generator | < 5 ms | 130 µs | PASS |
| health: generator lateness, p99 | < 500 µs | 131 ns | PASS |
| health: request p99 | < 500 µs | 20.5 µs | PASS |
| repeat: p99 of 5 identical runs | all stated, within 10% | stated in 3 of 5 runs | **FAIL** |

Stopped after repeat: no capacity was measured.

## Repeats

| Arrivals | p99 of each run | Generator late, p99 | Runs that could state a p99 |
| --- | ---: | ---: | ---: |
| constant | 28.3 µs · 7.11 ms · 8.85 ms · 54.5 µs · 49.9 µs | 663 ns · 5.28 ms · 7.6 ms · 3.23 µs · 3.04 µs | 3 |
| poisson | 79.9 µs · 78.8 µs · 79.9 µs | 16.8 µs · 16.5 µs · 16.6 µs | 0 |
