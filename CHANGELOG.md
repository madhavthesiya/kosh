# Changelog

What changed in each release of Kosh. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and from 3.0.0 on,
versions follow [Semantic Versioning](https://semver.org/): a change that can
break a working setup raises the major number.

Earlier milestones were tagged by name (`v1-correct`, `v2-fast`,
`v2.5-memory`), not as semantic versions; they are listed at the end.

## [Unreleased]

### Fixed

- `HGET`, `HGETALL`, `HLEN`, `LRANGE`, `LLEN`, `SMEMBERS`, `SISMEMBER` and `SCARD`
  count as a use of the key, as in Redis. Only `GET` and `MGET` did, so with
  `--maxkeys` reached, a hash, list or set that was read all the time but not
  written was evicted as if nobody used it. These reads now also remove a key
  whose TTL has passed, as `GET` does.
- `kosh-cli` prints Kosh's version when it starts, not "v2.0".

## [4.1.0] - 2026-12-26

LoadLab: how much load a server takes before replies are late, measured on native
Linux. A minor version, as nothing breaks a working setup: the server has one new
option and one new `INFO` section, and `kosh-loadgen` keeps its command lines.

### Added

- `kosh-loadgen` puts every measured request in exactly one of seven outcomes:
  good, late, wrong, server error, never sent, no reply, connection lost. They
  always add up to the requests scheduled. A missing key or a value of the
  wrong length used to pass as an ordinary answer; it now counts as wrong.
- `kosh-loadgen --deadline-us N`: a right reply later than this counts as late.
- `kosh-loadgen --json` has `schema_version` 2: it adds the outcomes, good
  requests per second of the run, and the full histograms, so that runs can be
  merged exactly. Every earlier field is still there, and so are the exit codes.
- `kosh-loadgen` can send uneven traffic: Poisson arrivals (`--arrivals`), Zipf
  keys (`--dist zipf:S`), a rate that changes (`--steps`), a hot set that moves
  (`--shift-at`, `--shift-by`) and hash-tagged keys (`--tag`). Several traffic
  classes (`--class`) can run side by side, each on its own connections and
  threads. The JSON shows what each server and the 20 hottest keys were sent,
  next to what the distribution says.
- `INFO threads`: one line per thread with its commands, the commands it sent to
  other threads and ran for them, its batches, clients and keys. A plain `INFO`
  is unchanged.
- `kosh-server --routing-seed HEX` fixes which thread owns each key, for
  benchmarks that must be repeatable. The default is still random. A seed that
  isn't the one existing AOF files were written with is refused, and the seed is
  never logged.
- `bench/loadlab/run.py` runs a load scenario from a JSON file: Kosh or Redis,
  one process or several, at every rate and repeat in a shuffled order. It keeps
  the machine, the binaries' checksums, every counter and each server thread's
  CPU time next to the results, and marks a run whose keys were evicted or
  missing as invalid.
- `bench/loadlab/analyze.py` turns those runs into a report: the highest rate at
  which every repeat met the target and the lowest at which it was missed. A run
  in which the load generator itself was late can't count as a failure.
- `bench/loadlab/search.py` finds those two rates by itself: it closes in on them
  round by round, then repeats both. `bench/loadlab/calibrate.py` first checks
  that the machine is steady enough and how many server threads the generator can
  load, with pass marks fixed beforehand. It also fixes the CPU clock to one that
  server and generator can hold, as a laptop's first seconds are more than twice
  as fast, and names every run whose CPUs ran at another speed. If a check fails,
  it measures no capacity.
- `bench/loadlab/skew.py`, a study of what hot keys do to the capacity, and its
  results (`bench/results/loadlab-skew/README.md`): with 74% of the commands on
  one of 2 threads, Kosh's capacity didn't fall. Two Redis processes lost 28%, but
  had 1.5 times Kosh's capacity with even traffic. On one CPU Kosh is 43% faster
  when its keys fit in the CPU's cache, and Redis 7%. `bench/loadlab/sitting.sh`
  runs the studies on an Ubuntu live USB, from installing the tools to one file
  with the results.
- `bench/loadlab/large.py`, a study of what a few large values do to the small
  requests next to them, and its results
  (`bench/results/loadlab-large-values/README.md`): at 3,000 replies of 256 KiB
  per second the small requests' p99 was 5.3 times as high with Kosh and 6.2 times
  with Redis, while everything was still answered. A second thread that owns the
  large keys removes only about a quarter of the growth.
- `bench/loadlab/native.py` repeats the two published speed benchmarks, which were
  measured under WSL2, on native Linux. The results
  (`bench/results/native-linux/README.md`): on one core Kosh is faster than Redis
  7.0.15 in 24 of 24 paired runs, 1.27 times on `GET`. At 4 cores the published
  lead over Redis 8 on `GET` (1.40 times) isn't confirmed: 1.08 times, with a
  higher clock for Kosh. `bench/shard_bench.py` now raises the limit of open files,
  says why a client failed, takes the CPUs to use, and marks results that the
  client may have limited.
- `bench/loadlab/sitting.sh` runs several studies one after another and packs the
  results after each.
- The first capacity results on native Linux
  (`bench/results/loadlab-capacity/README.md`): 99% of requests within 5 ms at
  894,000 req/s for Kosh on one CPU and 808,000 for Redis 8.10.3. A second thread
  gave Kosh nothing at this target, while two Redis processes or `io-threads 2`
  handled at least 1.2 million.
- `docs/LOADLAB.md`: what LoadLab found, its definitions and its limits.
- `kosh-loadgen --prefill-only` writes the keys and stops, and its JSON says when
  the measured part began (`measured_from_ns`).
- On Linux the event loops' threads are named `kosh-loop-1` and up, for `top -H`
  and `perf`.

### Changed

- `kosh-loadgen --ports`: every thread now serves connections of every server.
  With 2 servers and 6 threads each thread had connections of only one, so with
  Zipf keys half of the threads carried most of the traffic and were late first.
- `kosh-loadgen` picks each request's key from the seed and the request's
  position, not from a generator drawn from as requests are sent. The same
  seed now gives the same requests even when a socket fills up, but not the
  same ones as in 4.0.0.
- The source files moved from the repository's root to `src/`. The code
  itself didn't change.
- The README and the pages in `docs/` share one layout, with figures drawn by
  `docs/assets/make_figures.py`.
- The README's results are from native Linux. The lead over Redis 8 on `GET` at
  4 cores, published with 4.0.0 as 1.40 times, is no longer claimed.

### Fixed

- `PEXPIRE key 0`, and any expiry that is already past, deletes the key at once
  every time. When the millisecond changed in the middle of the command (about 1
  in 20,000), builds with GCC kept the key for one more millisecond, logged a
  `PEXPIREAT` instead of a `DEL` and counted it as expired.

## [4.0.0] - 2026-11-09

A new major version because the server's design changed: it can now run on
several threads, each owning its keys. Nothing breaks a working setup: with one
thread, the default, the server behaves as before.

### Added

- `kosh-loadgen` (Linux): an open-loop load generator for Redis-compatible
  servers. Latency counts from each request's intended send time, and a
  percentile the run can't support prints as N/A.
- `--threads N` (Linux, `epoll`): shard-per-core. Each thread owns its keys,
  its share of `--maxkeys` and its own AOF file; commands for another thread
  travel through lock-free rings. With one thread, the default, nothing changes.
- A `{tag}` in a key routes it by the tag, as in Redis Cluster. `MSET` and
  `MULTI` with keys on several threads are refused with `-CROSSSLOT`; `MGET`,
  `DEL` and `EXISTS` are split across threads.
- `kosh-loadgen --ports` drives several separate servers.
- `INFO` reports `peak_pending_replies`, the most replies one client has had in
  flight between threads.

### Changed

- The README is now a short front page, and the detail moved to `docs/`.

## [3.1.0] - 2026-11-08

### Added

- `PTTL`, `PEXPIRE`, `PERSIST` and `DBSIZE`, with Redis 7.0.15's replies.
  `PERSIST` is written to the AOF as `PERSIST`, as Redis writes it.
  `EXPIRE`/`PEXPIRE` options (`NX`, `XX`, `GT`, `LT`) are not supported.
- `SCAN cursor [MATCH pattern] [COUNT n] [TYPE type]`, as Redis's: a key
  present for the whole iteration comes back at least once, however the
  table grows between calls. `MATCH` takes Redis's glob patterns, matched
  as Redis matches them, with the same 1,000-level depth limit as the Redis
  7.0.15 Ubuntu ships.
- `FLUSHALL` and `FLUSHDB` (`[ASYNC|SYNC]`; one database, so the same; served
  synchronously), written to the AOF.
- CI runs tair-opensource's resp-compatibility suite against Kosh, as a report.
- GitHub Actions pinned by commit and Docker base images by digest, kept
  current by Dependabot.

### Changed

- `EXPIRE`, `PEXPIRE` and `PEXPIREAT` with a time already past delete the key
  at once, as Redis does, logged as `DEL` and not counted in `INFO`'s
  `expired_keys` (Redis doesn't count them either). Before, the key stayed
  until something touched it.

## [3.0.0] - 2026-11-08

The first release under the name Kosh, and the first meant for others to run.

### Breaking

- The project is renamed from Mini-Redis to Kosh. The binaries are now
  `kosh-server` (was `mini_redis_server`) and `kosh-cli` (was `mini_redis`).
  The repository moved to `github.com/madhavthesiya/kosh`; GitHub redirects
  the old address.
- The server listens on 127.0.0.1 by default (it listened on every interface).
  `--bind 0.0.0.0` listens everywhere; with no password, protected mode then
  refuses clients on other machines, as Redis's does.
- Integer arguments are read as Redis reads them: `EXPIRE k 010`, `-0` and
  `LRANGE l 01 1` are now errors.
- `CLIENT` with an unknown subcommand is an error (it replied `OK`).

### Added

- RESP3 and `HELLO`, so client libraries that open with `HELLO 3` connect
  (redis-py 8, node-redis 6); `CLIENT ID`, `GETNAME`, `SETNAME`, `HELP`.
- Transactions: `MULTI`, `EXEC`, `DISCARD`, written to the AOF all or nothing.
  `WATCH` is not supported.
- `INCR`, `DECR`, `INCRBY`, `DECRBY`, `MGET`, `MSET`; `DEL` and `EXISTS` take
  several keys.
- `INFO` with Redis's sections and field names: hits, misses, expired and
  evicted keys, commands, memory, clients, keyspace.
- Passwords: `--requirepass-file` (or `--requirepass`) and `AUTH`, compared in
  constant time, with Redis's limits on what an unauthenticated client may send.
- `--bind` and `--protected-mode`.
- `--version`; the start-up log names the version.
- A Dockerfile: multi-stage, runs as a non-root user, 37.5 MB.
- `SECURITY.md`: how to report a vulnerability, and the threat model.
- Released under the MIT License.

### Changed

- Keys are hashed with SipHash-1-3 under a random key per process, so a client
  can't choose keys that all collide (hash flooding).
- Replies match Redis's byte for byte: an unknown command's error, `PING` with
  a message. 178 of 179 test commands give the same bytes as Redis 7.0.15
  (the 179th is `WATCH`).

### Fixed

- The log is written a line at a time when stdout is a file or a pipe
  (systemd, `docker logs`); a line could appear only after dozens more.
- On Windows, another socket could bind the port Kosh listens on.

## Before semantic versions

- **`v2.5-memory`** (2026-11-04): SIEVE eviction, the default (exact LRU with
  `--eviction lru`); `KeyTable`, a hash table with cache-line buckets, one
  allocation per key and no stall when it grows.
- **`v2-fast`** (2026-11-03): epoll on Linux, `--maxclients`, `--poller`;
  `--appendfsync always|everysec|no`; group commit; no heap allocation per
  request once warmed up.
- **`v1-correct`** (2026-11-03): network and persistence correctness: non-blocking
  sockets with reply buffers, parser limits, clean shutdown on SIGTERM, AOF
  rewrite through a temporary file, damage detection at start-up, retried AOF
  writes, absolute expiry times in the AOF.
- **`v0-baseline`** (2026-10-31): the project before any of this work.

[Unreleased]: https://github.com/madhavthesiya/kosh/compare/v4.1.0...HEAD
[4.1.0]: https://github.com/madhavthesiya/kosh/compare/v4.0.0...v4.1.0
[4.0.0]: https://github.com/madhavthesiya/kosh/compare/v3.1.0...v4.0.0
[3.1.0]: https://github.com/madhavthesiya/kosh/compare/v3.0.0...v3.1.0
[3.0.0]: https://github.com/madhavthesiya/kosh/compare/v2.5-memory...v3.0.0
