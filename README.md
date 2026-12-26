<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-dark.svg">
    <img alt="Kosh" src="docs/assets/logo-light.svg" height="64">
  </picture>
</p>

<p align="center">
  <strong>A Redis-compatible in-memory key-value server, written from scratch in C++17.</strong><br>
  It speaks RESP2 and RESP3, works with <code>redis-cli</code>, <code>redis-py</code> and <code>node-redis</code>,<br>
  and every performance number here links to how it was measured.
</p>

<p align="center">
  <a href="https://github.com/madhavthesiya/kosh/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/madhavthesiya/kosh/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://github.com/madhavthesiya/kosh/releases"><img alt="Release" src="https://img.shields.io/github/v/release/madhavthesiya/kosh"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue"></a>
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> &nbsp;·&nbsp;
  <a href="#results">Results</a> &nbsp;·&nbsp;
  <a href="#how-it-works">How it works</a> &nbsp;·&nbsp;
  <a href="#whats-guaranteed">Guarantees</a> &nbsp;·&nbsp;
  <a href="#documentation">Documentation</a>
</p>

<p align="center">
  <a href="https://youtu.be/WtDxnOUFpXs"><img alt="Demo: 8 clients save shopping carts, the server is killed with kill -9 and started again. 15,227 carts were confirmed before the crash and 15,227 are found after it." src="docs/demo/preview.gif" width="100%"></a><br>
  <sub>A real run, waits cut: <code>kill -9</code> while 8 clients write, then a restart. <a href="https://youtu.be/WtDxnOUFpXs"><b>Watch the 75-second demo</b></a> &nbsp;·&nbsp; <a href="https://youtu.be/-6gB5BGM1iM">the full 3 minutes</a></sub>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/stats-dark.svg">
    <img alt="2.1 million GET/s at 4 threads and pipeline 16. 0 heap allocations per request on one thread. 113 bytes per key at 800,000 keys, against Redis's 120. 250 of 252 replies byte-identical to Redis 7.0.15." src="docs/assets/stats-light.svg" width="100%">
  </picture>
</p>

On a laptop with native Linux: faster than Redis 7 on one core in 24 of 24 paired runs (1.27× on `GET`), and 2.1 million `GET`/s at 4 threads. Four separate Redis processes are still faster there, and against Redis 8 with `io-threads` `GET` is undecided.

> [!IMPORTANT]
> **Not a Redis replacement.** It has no replication, Lua, Pub/Sub, sorted sets or TLS. [What it doesn't do](docs/COMPATIBILITY.md#known-limitations). For production, use Redis or Valkey. Use Kosh to see how a server like this is built and proven, or run `kosh-loadgen` to test any Redis-compatible server.

## Inside

<table>
  <tr>
    <td width="50%" valign="top">
      <b>Shard-per-core, built and measured</b><br>
      With <code>--threads N</code>, each thread owns its keys and sends commands for other threads through lock-free rings. At 4 cores: 1.7× the <code>GET</code> throughput of the same server over one locked map. <a href="docs/ARCHITECTURE.md#several-threads">How it works</a>
    </td>
    <td width="50%" valign="top">
      <b>No heap allocation per request</b><br>
      On one thread, commands parse into reused strings, and replies and AOF records are built in place. <a href="docs/BENCHMARKS.md">Measured</a>
    </td>
  </tr>
  <tr>
    <td valign="top">
      <b>A load generator that refuses to guess</b><br>
      <code>kosh-loadgen</code> measures latency from each request's intended send time, and prints N/A rather than a percentile its own lateness would distort. <a href="bench/results/open-loop/README.md">Results</a>
    </td>
    <td valign="top">
      <b>Durability that is tested, not assumed</b><br>
      A reply means its record is with the OS. Tests kill the server under load and make writes fail at a chosen point, then check every acknowledged write. <a href="docs/ARCHITECTURE.md#3-aof-persistence">Details</a>
    </td>
  </tr>
  <tr>
    <td valign="top">
      <b>Its own hash table and eviction</b><br>
      Cache-line buckets with incremental rehashing. SIEVE misses 13–17% less than LRU on Zipf traces. <a href="docs/ARCHITECTURE.md#4-the-key-table-and-eviction">Details</a>
    </td>
    <td valign="top">
      <b>Safe by default</b><br>
      It listens on 127.0.0.1, refuses other machines unless a password is set, compares passwords in constant time, and hashes keys with a keyed SipHash so clients can't flood a bucket. <a href="SECURITY.md">Details</a>
    </td>
  </tr>
  <tr>
    <td valign="top">
      <b>Tested by trying to break it</b><br>
      ASan, UBSan, TSan, fuzzing, and a byte-for-byte comparison with Redis. The threading work alone was checked with over 70 planted bugs. <a href="docs/TESTING.md">Details</a>
    </td>
    <td valign="top">
      <b>What it serves</b><br>
      Strings, lists, sets and hashes; TTLs; <code>MULTI</code>/<code>EXEC</code>; <code>SCAN</code>; <code>INFO</code>; an AOF with three sync policies; SIEVE or LRU; <code>AUTH</code>; <code>epoll</code> on Linux and <code>select()</code> elsewhere. <a href="docs/COMMANDS.md">All commands</a>
    </td>
  </tr>
</table>

> [!TIP]
> **If you read one page:** [the bugs that shaped it](docs/DECISIONS.md), such as the 1,021st client that crashed the server, and a stall that turned out to be the memory allocator.

## Quick start

On Linux, with Git, CMake 3.16+ and a C++17 compiler:

```bash
git clone https://github.com/madhavthesiya/kosh.git && cd kosh
cmake -B build && cmake --build build -j --target kosh-server
./build/kosh-server                       # then, in another terminal: redis-cli ping
./build/kosh-server --threads 4           # or one thread per core you want to use
```

Or with Docker, no compiler needed:

```bash
docker build -t kosh https://github.com/madhavthesiya/kosh.git
docker run -d --name kosh -p 127.0.0.1:6379:6379 kosh --protected-mode no
redis-cli ping                            # PONG
```

Linux and Windows binaries are on the [releases page](https://github.com/madhavthesiya/kosh/releases). [All options, passwords, Docker and building on Windows](docs/RUNNING.md).

## Results

**One core, against Redis 7.0.15**, pipeline 16, native Linux. Kosh was ahead in every paired run of two sittings, 24 of 24:

| Test | Kosh req/s | Redis req/s | Kosh / Redis | CPU time per request |
|---|---:|---:|---:|---:|
| `GET` | 1,428,000 | 1,126,000 | **1.27×** | 0.79× |
| `SET` | 1,311,000 | 975,000 | **1.34×** | 0.75× |

**Four cores:**

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/results-dark.svg">
  <img alt="Bar chart of throughput on 4 cores with each server's clock. GET: 4 Redis processes 2,518k at 1.10 GHz, Kosh 2,103k at 1.86, Redis 8 with io-threads 1,953k at 1.70, one locked map 1,211k at 1.81, Valkey 912k at 1.70. SET: 4 Redis processes 2,103k at 1.10 GHz, Kosh 2,152k at 1.88, Redis 8 1,571k at 1.57, one locked map 1,086k at 1.30, Valkey 715k at 1.74." src="docs/assets/results-light.svg" width="100%">
</picture>

The laptop's CPU gave every server another clock, whatever was set, so the bars alone can't be compared. What holds with and without the difference in clock:

- **Kosh beats one locked map** (1.7× on `GET`), **and Redis 8 with `io-threads` on `SET`.**
- **`GET` against Redis 8 is undecided:** 1.08×, but with a higher clock for Kosh. Under WSL2 it was 1.4×, which native Linux didn't confirm.
- **Four separate Redis processes beat it on `GET`,** at a much lower clock. They pay no routing cost, but the client has to do the sharding itself.

**More threads help only when one core is the limit.** And a request that crosses threads costs more: at 20,000 requests/s under WSL2, p99 was 1.47 ms on one core and 2.28 ms on four.

**How it was measured.** `redis-benchmark` with 50 connections on one core and 1,600 on four, servers pinned to the same cores, the load generator on others, the same keys, values and persistence for every server. All on one laptop, over loopback.

[Full results on native Linux](bench/results/native-linux/README.md) &nbsp;·&nbsp; [under WSL2, with 8 cores and latency](bench/results/shard-per-core/README.md)

## LoadLab: how much load before replies are late?

A throughput number hides slow replies. [LoadLab](docs/LOADLAB.md) sends requests on a schedule, counts what became of every one, and finds the highest rate at which 99% are still answered in time. On native Linux it found:

- **One CPU, within 5 ms:** Kosh took 894,000 requests/s, Redis 8 took 808,000. [Capacity](bench/results/loadlab-capacity/README.md)
- **A second thread gave Kosh nothing at that target,** while two Redis processes took at least 1.2 million.
- **Hot keys cost Kosh no capacity,** even with 74% of the commands on one of 2 threads. Two Redis processes lost 28%, but with even traffic they had 1.5 times Kosh's capacity. [Hot keys](bench/results/loadlab-skew/README.md)
- **A few large values made the small ones next to them slower:** p99 rose 5.3 times with Kosh and 6.2 times with Redis, while everything was still answered. [Large values](bench/results/loadlab-large-values/README.md)

**Why it has its own load generator:** with Redis frozen for 1 second of a 30-second run, `kosh-loadgen` reported a p99 of 713 ms, where arithmetic says 700. `memtier_benchmark` reported 1.4 ms, though its maximum did show the freeze. (WSL2, one run each. [Results](bench/results/open-loop/README.md))

## How it works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/threads-dark.svg">
  <img alt="Clients connect to one of N threads. Each thread owns its keys and its own AOF file, and threads exchange batches of commands and replies through lock-free rings. A manifest records the thread count and routing key." src="docs/assets/threads-light.svg" width="100%">
</picture>

A connection stays on one thread. A key belongs to the thread `SipHash(key) mod N`, and a `{tag}` in a key keeps related keys together. Commands for another thread go there in a batch, run, and come back with their replies, and numbered slots keep a pipeline's replies in order. With one thread, the default, none of this exists: it is one event loop, as in Redis.

[Architecture](docs/ARCHITECTURE.md) &nbsp;·&nbsp; [Why it's built this way](docs/DECISIONS.md)

## What's guaranteed

| | One thread (default) | Several threads |
|---|---|---|
| A reply means | its record is with the OS, or on disk with `--appendfsync always` | the same, on every thread it touched |
| After a process crash | nothing acknowledged is lost | the same |
| After a power cut, `everysec` | at most about a second lost, and what remains is a prefix of history | at most about a second per thread, but the threads' files can stop at different points |
| `MSET`, `MULTI`/`EXEC` | atomic | atomic when all keys are on one thread; otherwise refused with `-CROSSSLOT` |
| `MGET`, `DEL`, `EXISTS` | atomic | each thread's part is atomic; the whole is not a snapshot |
| `SCAN` | a key present throughout is returned | the same |
| Changing the thread count | – | refused at startup: the AOF layout depends on it |

## How it grew

| When | Stage | What changed |
|---|---|---|
| Jan 2026 | Mini-Redis | A command-line cache of about 500 lines, with LRU eviction and TTLs |
| Apr–May 2026 | | Tests and thread safety, then a TCP server and an append-only file |
| Oct 2026 | `v0-baseline` | Measure first, before changing anything |
| Nov 2026 | `v1-correct` | Networking and persistence made correct |
| | `v2-fast` | `epoll`, group commit, no allocation per request |
| | `v2.5-memory` | SIEVE eviction and its own hash table |
| | 3.0.0, 3.1.0 | Safe for other people to run; the rename to Kosh; more of Redis |
| | 4.0.0 | An honest latency tool, and finally threads |
| Dec 2026 | 4.1.0 | LoadLab, and every speed measured again on native Linux |

[The whole story, stage by stage](docs/HISTORY.md)

## Documentation

| Page | Read it for |
|---|---|
| [Running it](docs/RUNNING.md) | Options, passwords, Docker, building |
| [Architecture](docs/ARCHITECTURE.md) | The layers, the event loop, the AOF, the key table, threads |
| [Decisions](docs/DECISIONS.md) | The bugs that shaped it, and the trade-offs |
| [Commands](docs/COMMANDS.md) | Every command, and its complexity |
| [Compatibility](docs/COMPATIBILITY.md) | What matches Redis, and the known limitations |
| [Testing](docs/TESTING.md) | The suites, CI, sanitizers |
| [Benchmarks](docs/BENCHMARKS.md) | All results and how to run them |
| [LoadLab](docs/LOADLAB.md) | Capacity within a deadline: findings, definitions, limits |
| [History](docs/HISTORY.md) | From Mini-Redis to Kosh, every stage |

[Changelog](CHANGELOG.md) &nbsp;·&nbsp; [Security](SECURITY.md)

<br>

<p align="center">
  <sub>Kosh (कोश) is Sanskrit and Hindi for a treasury. Formerly Mini-Redis.<br>
  Made by <a href="https://www.linkedin.com/in/madhavthesiya/">Madhav Thesiya</a> &nbsp;·&nbsp; <a href="LICENSE">MIT License</a></sub>
</p>
