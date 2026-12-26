#!/usr/bin/env bash
# A whole sitting on the Ubuntu live USB, in one command: installs what is
# missing, builds everything, sets the machine up, runs one study after another
# and packs the results into one file.
#
#   sudo apt-get update && sudo apt-get install -y git
#   git clone https://github.com/madhavthesiya/kosh.git
#   bash kosh/bench/loadlab/sitting.sh skew-again large native
#
# The studies are calibrate, skew, skew-again (what the first hot-key sitting
# left open), large and native. The results of STUDY alone go to ~/loadlab-STUDY,
# those of several to ~/loadlab-sitting; next to it is the same as a .tar.gz,
# renewed after every study, so a sitting that is broken off keeps the ones that
# ended. -o DIR replaces the directory; it must not exist yet.
# The machine's settings last until it restarts.
set -euo pipefail
usage() { echo "usage: sitting.sh [-o DIRECTORY] calibrate|skew|skew-again|large|native ..." >&2; exit 2; }
OUT=
if [ "${1:-}" = -o ]; then
    [ $# -ge 2 ] || usage
    OUT=$2
    shift 2
fi
[ $# -ge 1 ] || usage
MINUTES=0
for study in "$@"; do
    case "$study" in
        calibrate) MINUTES=$((MINUTES + 75));;
        skew) MINUTES=$((MINUTES + 100));;
        skew-again | large) MINUTES=$((MINUTES + 60));;
        native) MINUTES=$((MINUTES + 130));;
        *) usage;;
    esac
done
[ "$(printf '%s\n' "$@" | sort | uniq -d)" = "" ] || { echo "a study is named twice" >&2; exit 2; }
if [ $# -eq 1 ]; then NAME=$1; else NAME=sitting; fi
OUT=$(realpath -m "${OUT:-$HOME/loadlab-$NAME}")
cd "$(dirname "$0")/../.."
WORK=$HOME/loadlab-work

for taken in "$OUT" "$OUT.tar.gz"; do
    [ ! -e "$taken" ] || { echo "$taken exists already: move it away, or give another directory with -o" >&2; exit 2; }
done
if [ "$(systemd-detect-virt || true)" != none ]; then
    echo "This is a virtual machine: the sitting needs native Linux" >&2
    exit 2
fi
mkdir -p "$OUT" "$WORK"
exec > >(tee "$OUT/sitting.log") 2>&1

pack() {
    # Next to it first, so that there is always a whole file. The log is still
    # being written, which tar reports as a warning
    tar -C "$(dirname "$OUT")" --warning=no-file-changed -czf "$OUT.tar.gz.new" "$(basename "$OUT")" || true
    mv "$OUT.tar.gz.new" "$OUT.tar.gz"
}
finish() {
    trap - EXIT
    pack
    echo
    echo "=================================================================="
    echo "The results are in this one file. Copy it before you shut down:"
    ls -lh "$OUT.tar.gz"
    echo "=================================================================="
}
trap finish EXIT

echo "== 1/4 Installing the tools ($(date +%H:%M))"
sudo apt-get update -qq
sudo apt-get install -y -qq build-essential cmake git curl python3

echo "== 2/4 Building the servers ($(date +%H:%M))"
cmake -S . -B build > /dev/null
cmake --build build -j"$(nproc)" --target kosh-server kosh-loadgen
REDIS=$(bench/loadlab/get_engines.sh "$WORK/engines")
if [[ " $* " == *" native "* ]]; then
    bench/loadlab/get_engines.sh "$WORK/engines" redis-7
    bench/loadlab/get_engines.sh "$WORK/engines" valkey
    # Kosh before threads, and with threads that share one locked map
    for old in main:8ba5b8f locked:dd5e505; do
        source=$WORK/engines/builds/${old%%:*}
        mkdir -p "$source"
        git archive "${old##*:}" | tar -x -C "$source"
        cmake -S "$source" -B "$source/build" > /dev/null
        cmake --build "$source/build" -j"$(nproc)" --target kosh-server
    done
    mkdir -p "$WORK/engines/builds/final"
    ln -sfn "$PWD/build" "$WORK/engines/builds/final/build"
fi

echo "== 3/4 Setting the machine up ($(date +%H:%M))"
echo off | sudo tee /sys/devices/system/cpu/smt/control > /dev/null
powerprofilesctl set performance || echo "   choose Performance in Settings > Power, then start again"
# Nothing may update itself or lock the screen in the middle of a run
sudo systemctl stop apt-daily.timer apt-daily-upgrade.timer unattended-upgrades 2> /dev/null || true
sudo snap refresh --hold=12h > /dev/null 2>&1 || true
gsettings set org.gnome.desktop.session idle-delay 0 2> /dev/null || true
gsettings set org.gnome.settings-daemon.plugins.power sleep-inactive-ac-type nothing 2> /dev/null || true

echo "== 4/4 Measuring, at most about $MINUTES minutes ($(date +%H:%M)). Please don't use the laptop now."
worst=0
for study in "$@"; do
    echo
    echo "######## $study ($(date +%H:%M))"
    more=()
    case "$study" in
        skew-again) more=(--again);;
        native) more=(--engines "$WORK/engines");;
    esac
    code=0
    python3 "bench/loadlab/${study%-again}.py" --out "$OUT/$study" --redis "$REDIS" "${more[@]}" || code=$?
    [ "$code" -ne 130 ] || exit 130
    # A study that fails doesn't cost the next one its night
    if [ -e "$OUT/$study/summary.md" ]; then cat "$OUT/$study/summary.md"; fi
    echo "$study ended at $(date +%H:%M), exit status $code"
    [ "$code" -le "$worst" ] || worst=$code
    pack
done
exit "$worst"
