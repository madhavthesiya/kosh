#!/usr/bin/env bash
# Downloads, checks and builds the Redis that LoadLab compares with. Needs a
# C compiler, make and curl. Prints the path to give to run.py --redis.
#
# Usage: get_engines.sh DIR
set -euo pipefail

VERSION=8.10.3
# From https://github.com/redis/redis-hashes (README)
SHA256=edde778f6bdee7581e42fc139ca9e07e2822212092f7501f99989656e3629d02

[ $# -eq 1 ] || { echo "Usage: get_engines.sh DIR" >&2; exit 2; }
mkdir -p "$1"
cd "$1"
server="$PWD/redis-$VERSION/src/redis-server"
if [ ! -x "$server" ]; then
    curl -fsSL --retry 3 -o "redis-$VERSION.tar.gz" "https://download.redis.io/releases/redis-$VERSION.tar.gz"
    # Checked before anything in it is unpacked or run
    echo "$SHA256  redis-$VERSION.tar.gz" | sha256sum --check --quiet
    tar -xzf "redis-$VERSION.tar.gz"
    # Only the server: from the top, make also builds the search and JSON modules
    if ! make -C "redis-$VERSION/src" -j"$(nproc)" redis-server > "redis-$VERSION-build.log" 2>&1; then
        tail -n 20 "redis-$VERSION-build.log" >&2
        exit 1
    fi
fi
"$server" --version >&2
echo "$server"
