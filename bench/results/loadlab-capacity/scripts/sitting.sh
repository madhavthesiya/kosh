#!/usr/bin/env bash
# The whole calibration sitting on the Ubuntu live USB, in one command: installs
# what is missing, builds everything, sets the machine up, measures for about 45
# minutes, and packs the results into one file.
#
#   sudo apt-get update && sudo apt-get install -y git
#   git clone https://github.com/madhavthesiya/kosh.git
#   bash kosh/bench/results/loadlab-capacity/scripts/sitting.sh
#
# Everything goes to ~/m6 and ~/m6.tar.gz. The machine's settings last until it
# restarts. An argument replaces the directory; it must not exist yet.
# EXTRAS=1 before "bash" also runs extras.py, which the first sitting has answered.
set -euo pipefail
cd "$(dirname "$0")/../../../.."
OUT=$(realpath -m "${1:-$HOME/m6}")
# The commit before INFO threads, for the cost of its counters
BEFORE_COMMIT=fdbab6e
WORK=$HOME/loadlab-work

[ ! -e "$OUT" ] || { echo "$OUT exists already: move it away, or give another directory" >&2; exit 2; }
if [ "$(systemd-detect-virt || true)" != none ]; then
    echo "This is a virtual machine: the sitting needs native Linux" >&2
    exit 2
fi
mkdir -p "$OUT" "$WORK"
exec > >(tee "$OUT/sitting.log") 2>&1

pack() {
    trap - EXIT
    # The log is still being written, which tar reports as a warning
    tar -C "$(dirname "$OUT")" --warning=no-file-changed -czf "$OUT.tar.gz" "$(basename "$OUT")" || true
    echo
    echo "=================================================================="
    echo "The results are in this one file. Copy it before you shut down:"
    ls -lh "$OUT.tar.gz"
    echo "=================================================================="
}
trap pack EXIT

echo "== 1/4 Installing the tools ($(date +%H:%M))"
sudo apt-get update -qq
sudo apt-get install -y -qq build-essential cmake git curl python3
if [ -n "${EXTRAS:-}" ]; then
    # perf's package has had several names
    for package in "linux-tools-$(uname -r)" linux-perf linux-tools-generic; do
        if perf stat -- true > /dev/null 2>&1; then break; fi
        sudo apt-get install -y -qq "$package" || true
    done
fi

echo "== 2/4 Building Kosh and Redis ($(date +%H:%M))"
cmake -S . -B build > /dev/null
cmake --build build -j"$(nproc)" --target kosh-server kosh-loadgen
if [ -n "${EXTRAS:-}" ]; then
    mkdir -p "$WORK/before-src"
    git archive "$BEFORE_COMMIT" | tar -x -C "$WORK/before-src"
    cmake -S "$WORK/before-src" -B "$WORK/before" > /dev/null
    cmake --build "$WORK/before" -j"$(nproc)" --target kosh-server
fi
REDIS=$(bench/loadlab/get_engines.sh "$WORK/engines")

echo "== 3/4 Setting the machine up ($(date +%H:%M))"
echo off | sudo tee /sys/devices/system/cpu/smt/control > /dev/null
powerprofilesctl set performance || echo "   choose Performance in Settings > Power, then start again"
sudo sysctl -q -w kernel.perf_event_paranoid=1 || true
# Nothing may update itself or lock the screen in the middle of a run
sudo systemctl stop apt-daily.timer apt-daily-upgrade.timer unattended-upgrades 2> /dev/null || true
sudo snap refresh --hold=6h > /dev/null 2>&1 || true
gsettings set org.gnome.desktop.session idle-delay 0 2> /dev/null || true
gsettings set org.gnome.settings-daemon.plugins.power sleep-inactive-ac-type nothing 2> /dev/null || true

echo "== 4/4 Calibration, about 45 minutes ($(date +%H:%M)). Please don't use the laptop now."
code=0
python3 bench/loadlab/calibrate.py --out "$OUT/calibration" --redis "$REDIS" || code=$?
if [ "$code" -eq 130 ] || [ "$code" -eq 2 ]; then exit "$code"; fi

if [ -n "${EXTRAS:-}" ]; then
    echo "== Extras, about 4 minutes ($(date +%H:%M))"
    python3 bench/results/loadlab-capacity/scripts/extras.py --out "$OUT/extras" --before "$WORK/before" --redis "$REDIS" || code=$?
fi

echo
cat "$OUT/calibration/summary.md"
echo "Done at $(date +%H:%M), exit status $code"
exit "$code"
