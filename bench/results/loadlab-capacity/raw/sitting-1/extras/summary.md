# Extras

## smoke: done

Every run of the smoke scenario was ok.

## instructions: done

`instructions:u` per request, median (lowest – highest) of 5:

| Threads | Before | After | Change |
| ---: | ---: | ---: | ---: |
| 1 | 3,581 (3,580 – 3,581) | 3,582 (3,582 – 3,582) | +0.03% |
| 4 | 7,347 (7,332 – 7,363) | 7,360 (7,337 – 7,364) | +0.17% |

## large: done

| Traffic | Small class's generator late, p99 | On time in every run | Small p99 |
| --- | ---: | --- | ---: |
| small-only | 6.11 µs · 5.92 µs · 6.14 µs | yes | N/A · N/A · N/A |
| small-and-large | 7.97 µs · 7.84 µs · 7.93 µs | yes | 89.1 µs · 86.5 µs · 86.5 µs |
