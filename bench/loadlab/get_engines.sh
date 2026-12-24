#!/usr/bin/env bash
# Downloads, checks and builds a server that LoadLab compares with. Needs a C
# compiler, make and curl. Prints the path of the server.
#
# Usage: get_engines.sh DIR [redis-8|redis-7|valkey]      (redis-8 by default)
set -euo pipefail

# Checksums from https://github.com/redis/redis-hashes and
# https://github.com/valkey-io/valkey-hashes (README)
case "${2:-redis-8}" in
    redis-8)
        name=redis-8.10.3; program=redis-server
        url=https://download.redis.io/releases/$name.tar.gz
        sha256=edde778f6bdee7581e42fc139ca9e07e2822212092f7501f99989656e3629d02;;
    redis-7)
        name=redis-7.0.15; program=redis-server
        url=https://download.redis.io/releases/$name.tar.gz
        sha256=98066f5363504b26c34dd20fbcc3c957990d764cdf42576c836fc021073f4341;;
    valkey)
        name=valkey-8.1.11; program=valkey-server
        url=https://github.com/valkey-io/valkey/archive/refs/tags/8.1.11.tar.gz
        sha256=db3642dfc2fb24e42313b9e9c1557cf0160acce3bf2cd366ce654ce291133b50;;
    *) echo "get_engines.sh: there is no '$2'" >&2; exit 2;;
esac
[ $# -ge 1 ] && [ $# -le 2 ] || { echo "Usage: get_engines.sh DIR [redis-8|redis-7|valkey]" >&2; exit 2; }
targets=$program
[ "$name" != redis-7.0.15 ] || targets="$program redis-benchmark"     # the client of the older benchmarks

mkdir -p "$1"
cd "$1"
server="$PWD/$name/src/$program"
if [ ! -x "$server" ]; then
    curl -fsSL --retry 3 -o "$name.tar.gz" "$url"
    # Checked before anything in it is unpacked or run
    echo "$sha256  $name.tar.gz" | sha256sum --check --quiet
    tar -xzf "$name.tar.gz"
    # Only what is needed: from the top, make also builds Redis's search and JSON modules
    # shellcheck disable=SC2086
    if ! make -C "$name/src" -j"$(nproc)" $targets > "$name-build.log" 2>&1; then
        tail -n 20 "$name-build.log" >&2
        exit 1
    fi
fi
"$server" --version >&2
echo "$server"
