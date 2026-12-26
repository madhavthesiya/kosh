# Throughput and latency

- **Date (UTC):** 2026-12-25 20:53
- **Commit:** `f5d64df8596a` (clean)
- **CPU:** Intel(R) Core(TM) Ultra 5 125H, 14 logical CPUs
- **Memory:** 15.0 GiB
- **Kernel:** Linux 7.0.0-30-generic
- **Compiler:** c++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0
- **Build:** CMake `RelWithDebInfo` (`-O2 -g -DNDEBUG`)
- **/home/ubuntu/loadlab-work/engines/redis-7.0.15/src/redis-server:** Redis server v=7.0.15 sha=00000000:0 malloc=jemalloc-5.2.1 bits=64 build=a11e9a27dbef0686
- **/home/ubuntu/loadlab-work/engines/redis-7.0.15/src/redis-benchmark:** redis-benchmark 7.0.15
- **taskset:** taskset from util-linux 2.41.3
- **Python:** 3.14.4

- **Load:** `-n 1,000,000` requests per test without pipelining and `-n 20,000,000` with it (redis-benchmark `--threads` rounds each run time up to its 250 ms timer, so fast runs need to be long), `-r 100,000` random keys, `-c 50` clients, 3-byte values; SET then GET on the same fresh server.
- **Pinning:** server on CPU 6, redis-benchmark on CPU 1,3 (2 threads).
- **Runs:** 3 per row, interleaved, with the server measured first alternating from run to run. The row shows the run with the median throughput; *spread* is (max - min) / median over all runs.
- **Server CPU:** 100% = one core fully busy. *In kernel* is the share of that CPU time spent in system calls (`stime` / (`utime` + `stime`)).
- **Client CPU:** redis-benchmark's CPU use (200% = all 2 threads busy). If the client is near its limit while the server is not, the row measures the client.

Commands (port and directory differ per run):

```
taskset -c 6 build-bench/kosh-server --port <port> --maxkeys 200000 --appendonly <yes|no> --appendfilename <tmp>/appendonly.aof --appendfsync no
taskset -c 6 redis-server --port <port> --bind 127.0.0.1 --dir <tmp> --save "" --appendonly <yes|no> --appendfsync no --auto-aof-rewrite-percentage 0 --logfile <tmp>/redis.log
taskset -c 1,3 redis-benchmark -h 127.0.0.1 -p <port> -t <set|get> -n <requests> -r 100000 -c 50 -P <pipeline> --csv --threads 2
```

| Server | AOF | Pipeline | Test | Requests/s | Spread | p50 ms | p99 ms | max ms | Server CPU | In kernel | Client CPU |
|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Kosh | on | 16 | SET | 1,052,133 | 2.6% | 0.783 | 0.991 | 3.8 | 99% | 29% | 78% |
| Redis | on | 16 | SET | 605,492 | 1.5% | 1.4 | 1.7 | 4.5 | 99% | 18% | 49% |
| Kosh | on | 16 | GET | 1,428,163 | 3.7% | 0.535 | 0.655 | 2.8 | 99% | 36% | 98% |
| Redis | on | 16 | GET | 1,126,443 | 2.8% | 0.695 | 0.911 | 2.8 | 100% | 30% | 90% |
| Kosh | off | 16 | SET | 1,310,960 | 1.6% | 0.599 | 0.759 | 3.5 | 99% | 37% | 93% |
| Redis | off | 16 | SET | 975,182 | 3.6% | 0.807 | 1.0 | 4.8 | 99% | 26% | 79% |
| Kosh | off | 16 | GET | 1,428,061 | 0.0% | 0.535 | 0.639 | 2.8 | 99% | 36% | 97% |
| Redis | off | 16 | GET | 1,126,380 | 2.8% | 0.687 | 0.903 | 2.2 | 99% | 31% | 89% |

## Kosh relative to Redis

| AOF | Pipeline | Test | Kosh req/s | Redis req/s | Kosh / Redis |
|---|---:|---|---:|---:|---:|
| on | 16 | SET | 1,052,133 | 605,492 | 1.74x |
| on | 16 | GET | 1,428,163 | 1,126,443 | 1.27x |
| off | 16 | SET | 1,310,960 | 975,182 | 1.34x |
| off | 16 | GET | 1,428,061 | 1,126,380 | 1.27x |
