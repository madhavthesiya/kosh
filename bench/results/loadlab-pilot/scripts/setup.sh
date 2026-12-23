#!/usr/bin/env bash
# Prepares the Ubuntu live USB for the M0 pilot. Run from anywhere, after:
#   sudo apt-get update && sudo apt-get install -y build-essential cmake git
#   git clone --branch loadlab-m0-pilot https://github.com/madhavthesiya/kosh.git
#
# It builds the two binaries the pilot uses, with the same build type as every
# published number (the CMake default, RelWithDebInfo), then turns SMT off and
# sets the performance power profile. Both last until the machine restarts.
# The build comes first, so it can still use every CPU.
set -euo pipefail
cd "$(dirname "$0")/../../../.."

echo "== Building kosh-server and kosh-loadgen"
cmake -S . -B build
cmake --build build -j"$(nproc)" --target kosh-server kosh-loadgen

echo "== Turning SMT off: each fast core shows as one CPU until the next restart"
echo off | sudo tee /sys/devices/system/cpu/smt/control >/dev/null

echo "== Performance power profile"
if ! powerprofilesctl set performance; then
    echo "   powerprofilesctl failed: choose Performance in Settings > Power instead"
fi

echo
echo "CPUs online now: $(cat /sys/devices/system/cpu/online)"
echo "Fast cores:      $(cat /sys/devices/cpu_core/cpus 2>/dev/null || echo 'not reported')"
echo "Slow cores:      $(cat /sys/devices/cpu_atom/cpus 2>/dev/null || echo 'not reported')"
echo
echo "Next, with every other app closed and the laptop plugged in:"
echo "  python3 bench/results/loadlab-pilot/scripts/pilot.py --out ~/m0"
