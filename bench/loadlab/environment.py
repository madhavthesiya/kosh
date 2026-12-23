"""What the machine and the binaries were, for the evidence next to the results"""

import hashlib
import os
import pathlib
import platform
import subprocess
import time

from benchlib import CLK_TCK, REPO_ROOT, cmake_cache, cpu_list, cpu_model, smt_siblings


def read(path):
    try:
        return pathlib.Path(path).read_text().strip()
    except OSError:
        return None


def output(*argv):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def uncommitted_changes(repo=REPO_ROOT):
    # Without optional locks: a sitting stopped during a plain "git status" leaves
    # .git/index.lock behind, and every later commit is refused
    return bool(output("git", "--no-optional-locks", "-C", str(repo), "status", "--porcelain", "--untracked-files=no"))


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def virtual_machine():
    """What kind of VM this is, or None on real hardware"""
    if "microsoft" in platform.release().lower():
        return "WSL2"
    kind = output("systemd-detect-virt")
    return None if kind in (None, "", "none") else kind


def describe(binaries, build_dir, used_cpus):
    cache = cmake_cache(build_dir)
    build_type = cache.get("CMAKE_BUILD_TYPE", "")
    per_cpu = "/sys/devices/system/cpu/cpu{}/cpufreq/{}"
    return {
        "schema_version": 1,
        "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "virtual_machine": virtual_machine(),
        "kernel": platform.release(),
        "os": next((line.split("=", 1)[1].strip('"') for line in (read("/etc/os-release") or "").splitlines()
                    if line.startswith("PRETTY_NAME=")), None),
        "cpu": cpu_model(),
        "cpus_online": read("/sys/devices/system/cpu/online"),
        "fast_cores": read("/sys/devices/cpu_core/cpus"),
        "slow_cores": read("/sys/devices/cpu_atom/cpus"),
        "smt": read("/sys/devices/system/cpu/smt/control"),
        "turbo_off": read("/sys/devices/system/cpu/intel_pstate/no_turbo"),
        "power_profile": output("powerprofilesctl", "get"),
        "governor": {c: read(per_cpu.format(c, "scaling_governor")) for c in used_cpus},
        "max_khz": {c: read(per_cpu.format(c, "cpuinfo_max_freq")) for c in used_cpus},
        "on_mains_power": [read(p / "online") for p in pathlib.Path("/sys/class/power_supply").glob("*")
                           if read(p / "type") == "Mains"],
        "memory": next((line.split(":", 1)[1].strip() for line in (read("/proc/meminfo") or "").splitlines()
                        if line.startswith("MemTotal:")), None),
        "load_average": read("/proc/loadavg"),
        "clock_ticks_per_second": CLK_TCK,
        "git_commit": output("git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"),
        "uncommitted_changes": uncommitted_changes(),
        "compiler": (output(cache.get("CMAKE_CXX_COMPILER", "c++"), "--version") or "").split("\n")[0],
        "build_type": build_type,
        "build_flags": " ".join(filter(None, (cache.get("CMAKE_CXX_FLAGS"),
                                              cache.get(f"CMAKE_CXX_FLAGS_{build_type.upper()}")))),
        "sanitizers": cache.get("SANITIZE", ""),
        "binaries": {name: {"version": (output(str(path), "--version") or "").split("\n")[0], "sha256": sha256(path)}
                     for name, path in binaries.items()},
    }


def warnings(scenario, environment):
    """What makes the numbers worth less, said before the time is spent"""
    found = []
    if environment["virtual_machine"]:
        found.append(f"this is a virtual machine ({environment['virtual_machine']}): plumbing only, "
                     "its numbers aren't results")
    if environment["smt"] == "on":
        shared = {e["name"] for e in scenario["engines"]
                  if smt_siblings(e["server_cpus"]) & smt_siblings(e["generator_cpus"])}
        found.append("SMT is on, so two CPUs can share a core" +
                     (f"; server and generator do for {', '.join(sorted(shared))}" if shared else ""))
    if "0" in environment["on_mains_power"]:
        found.append("the laptop isn't plugged in")
    if environment["power_profile"] not in (None, "", "performance"):
        found.append(f"the power profile is {environment['power_profile']}, not performance")
    if environment["uncommitted_changes"]:
        found.append("the repository has uncommitted changes")
    if environment["build_type"] not in ("Release", "RelWithDebInfo") or environment["sanitizers"]:
        found.append(f"the build isn't optimised ({environment['build_type'] or 'no build type'}"
                     f"{', ' + environment['sanitizers'] if environment['sanitizers'] else ''})")
    return found


def online_cpus():
    return cpu_list(read("/sys/devices/system/cpu/online") or f"0-{(os.cpu_count() or 1) - 1}")
