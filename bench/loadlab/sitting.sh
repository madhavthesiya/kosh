#!/usr/bin/env bash
# A whole sitting on the Ubuntu live USB, in one command: installs what is
# missing, builds everything, sets the machine up, runs one study and packs the
# results into one file.
#
#   sudo apt-get update && sudo apt-get install -y git
#   git clone https://github.com/madhavthesiya/kosh.git
#   bash kosh/bench/loadlab/sitting.sh skew
#
# The studies are calibrate and skew. Everything goes to ~/loadlab-STUDY and
# ~/loadlab-STUDY.tar.gz. The machine's settings last until it restarts. A second
# argument replaces the directory; it must not exist yet.
set -euo pipefail
case "${1:-}" in
    calibrate) MINUTES=75;;
    skew) MINUTES=100;;
    *) echo "usage: sitting.sh calibrate|skew [DIRECTORY]" >&2; exit 2;;
esac
STUDY=$1
OUT=$(realpath -m "${2:-$HOME/loadlab-$STUDY}")
cd "$(dirname "$0")/../.."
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

echo "== 2/4 Building Kosh and Redis ($(date +%H:%M))"
cmake -S . -B build > /dev/null
cmake --build build -j"$(nproc)" --target kosh-server kosh-loadgen
REDIS=$(bench/loadlab/get_engines.sh "$WORK/engines")

echo "== 3/4 Setting the machine up ($(date +%H:%M))"
echo off | sudo tee /sys/devices/system/cpu/smt/control > /dev/null
powerprofilesctl set performance || echo "   choose Performance in Settings > Power, then start again"
# Nothing may update itself or lock the screen in the middle of a run
sudo systemctl stop apt-daily.timer apt-daily-upgrade.timer unattended-upgrades 2> /dev/null || true
sudo snap refresh --hold=6h > /dev/null 2>&1 || true
gsettings set org.gnome.desktop.session idle-delay 0 2> /dev/null || true
gsettings set org.gnome.settings-daemon.plugins.power sleep-inactive-ac-type nothing 2> /dev/null || true

echo "== 4/4 Measuring, at most about $MINUTES minutes ($(date +%H:%M)). Please don't use the laptop now."
code=0
python3 "bench/loadlab/$STUDY.py" --out "$OUT/study" --redis "$REDIS" || code=$?
if [ "$code" -eq 130 ] || [ "$code" -eq 2 ]; then exit "$code"; fi

echo
cat "$OUT/study/summary.md"
echo "Done at $(date +%H:%M), exit status $code"
exit "$code"
