#!/usr/bin/env python3
"""Reads the directories run.py wrote and says what they show: a verdict for
every run, then the highest rate each engine is known to handle and the lowest
it is known not to.

The target: at least 99% of the scheduled requests answered rightly within the
scenario's deadline, and at most 0.1% wrong, refused or lost. A request that
was never sent or never answered counts as scheduled, so it counts against it.

A run's verdict can be trusted in one direction only. Latency counts from the
moment a request was due, so a late generator can make a server look worse but
never better:
  PASS          the target was met, and the offered rate was really sent (within
                1%, or within what chance allows for random arrivals)
  FAIL          it wasn't, and the generator was on time
  INCONCLUSIVE  anything else, with the reason

Usage: analyze.py DIR [DIR ...] [--out DIR]
Several directories must hold the same scenario, run with the same programs on
the same machine; only the engines, rates and repeats may differ. Writes
analysis.json, report.md and capacity-{light,dark}.svg to --out (by default the
first directory) and changes nothing else.
"""

import argparse
import collections
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import manifest
import report

# Fixed on 2026-12-01, before any run was made
TARGET_GOOD = 0.99
MAX_ERRORS = 0.001
ON_TIME_FRACTION = 0.1      # how late the generator may be at the 99th percentile, as part of the deadline
SENT_WITHIN = 0.01          # how far the rate sent may be from the rate offered
BUSY = 0.9                  # a thread this busy has no time left
CLOSE_ENOUGH = 1.05         # bounds this near each other need no more runs
LADDER_STEP = 1.25

PASS, FAIL, INCONCLUSIVE = "PASS", "FAIL", "INCONCLUSIVE"


class BadBundle(Exception):
    pass


# ---------------------------------------------------------------- histograms

def upper_edge(bucket, sub_bits):
    """Histogram::upperEdge in LoadgenCore.h: the largest value of a bucket"""
    if bucket < 1 << sub_bits:
        return bucket
    shift = (bucket >> sub_bits) - 1
    return (((1 << sub_bits) + (bucket & ((1 << sub_bits) - 1))) << shift) + (1 << shift) - 1


def quantile(buckets, sub_bits, per_mille, total=None):
    """The value `per_mille` of `total` requests are at or below, or None if
    fewer than that were recorded: the missing ones were slower than any seen"""
    recorded = sum(count for _, count in buckets)
    total = recorded if total is None else total
    if total == 0:
        return None
    rank = max(1, (total * per_mille + 999) // 1000)
    seen = 0
    for bucket, count in sorted(buckets):
        seen += count
        if seen >= rank:
            return upper_edge(bucket, sub_bits)
    return None


# ---------------------------------------------------------------- one run

def busiest_thread(result):
    """The largest share of one CPU that any server thread used during the
    measured seconds, or None if too few samples fall into them"""
    start = result["loadgen"]["measured_from_ns"]
    end = start + result["loadgen"]["duration_s"] * 10**9
    inside = [s for s in result["cpu_samples"] if start <= s["t_ns"] <= end]
    if len(inside) < 2:
        return None
    first, last = inside[0], inside[-1]
    seconds = (last["t_ns"] - first["t_ns"]) / 1e9
    ticks_per_second = result["clock_ticks_per_second"]
    return max((ticks - first["ticks"].get(tid, 0)) / ticks_per_second / seconds for tid, ticks in last["ticks"].items())


def key_owner_shares(result):
    """Which part of the commands each thread (Kosh) or process ran on its own
    keys: the busiest one's share is what a hot key raises"""
    before, after = result["counters_before"], result["counters_after"]

    def ran(b, a):
        return a["total_commands_processed"] - b["total_commands_processed"]
    if len(after) == 1 and after[0]["threads"]:
        # Commands of its own clients that it ran itself, and those it ran for others
        done = [(a["commands"] - b["commands"]) - (a["forwarded_out"] - b["forwarded_out"])
                + (a["ran_for_others"] - b["ran_for_others"])
                for b, a in zip(before[0]["threads"], after[0]["threads"])]
    else:
        done = [ran(b, a) for b, a in zip(before, after)]
    total = sum(done)
    return [d / total for d in done] if total else None


def judge(measured, offered, duration_s, deadline_us, poisson):
    """The verdict on one class of one run"""
    outcomes, scheduled = measured["outcomes"], measured["scheduled"]
    if sum(outcomes.values()) != scheduled:
        raise BadBundle(f"the outcomes add up to {sum(outcomes.values())}, not to the {scheduled} requests scheduled")
    errors = outcomes["wrong"] + outcomes["server_error"] + outcomes["connection_lost"]
    late_ns = quantile(measured["histograms"]["lag"], measured["histograms"]["sub_bits"], 990)
    on_time = late_ns is not None and late_ns <= deadline_us * 1000 * ON_TIME_FRACTION
    result = {
        "offered": offered, "scheduled": scheduled,
        "good_fraction": outcomes["good"] / scheduled if scheduled else 0.0,
        "error_fraction": errors / scheduled if scheduled else 0.0,
        "sent_rate": (scheduled - outcomes["never_sent"]) / duration_s,
        "good_rate": outcomes["good"] / duration_s,
        "generator_late_p99_ns": late_ns, "generator_on_time": on_time,
        "outcomes": outcomes,
        # As the generator stated them: a refused percentile stays None
        "percentiles_ns": {q["name"]: q["value_ns"] if q["status"] == "ok" else None for q in measured["intended"]},
        "refusals": {q["name"]: q["status"] for q in measured["intended"] if q["status"] != "ok"},
    }
    met = result["good_fraction"] >= TARGET_GOOD and result["error_fraction"] <= MAX_ERRORS
    if met:
        # How many random arrivals fall into the run varies by itself: with a
        # standard deviation of sqrt(n), so by 0.1% at a million requests, but
        # by 8% at 150. That is the traffic asked for, not a generator's fault.
        by_chance = 3 / (offered * duration_s) ** 0.5 if poisson else 0
        off = abs(result["sent_rate"] / offered - 1)
        verdict = (PASS, "") if off <= max(SENT_WITHIN, by_chance) else (
            INCONCLUSIVE, f"met the target, but {result['sent_rate']:,.0f} requests/s were sent, not {offered:,}")
    elif on_time:
        verdict = FAIL, (f"{result['good_fraction']:.2%} good" if result["good_fraction"] < TARGET_GOOD
                         else f"{result['error_fraction']:.2%} errors")
    else:
        verdict = INCONCLUSIVE, "missed the target, but the generator was late itself"
    result["met_target"] = met
    result["verdict"], result["reason"] = verdict
    return result


def who_was_the_limit(met_target, on_time, busiest):
    if met_target:
        return None
    if busiest is None:
        return "unknown: too few CPU samples"
    if busiest >= BUSY:
        return "server" if on_time else "unclear: server and generator both"
    return "unexplained: neither was busy" if on_time else "generator"


def analyze_run(scenario, planned, directory, ticks_per_second):
    run = {**planned, "directory": directory.name, "verdict": INCONCLUSIVE, "classes": {}, "limit": None}
    try:
        status = json.loads((directory / "status.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {**run, "status": "missing", "reason": "it never ran"}
    run["status"] = status["status"]
    if status["status"] != "ok":
        reason = "; ".join(status["reasons"]) or "the runner itself was killed"
        return {**run, "reason": f"{status['status']}: {reason}"}
    result = json.loads((directory / "result.json").read_text(encoding="utf-8"))
    result["clock_ticks_per_second"] = ticks_per_second
    measured = result["loadgen"]
    if result["id"] != planned["id"] or measured["deadline_us"] != scenario["deadline_us"]:
        raise BadBundle(f"{directory} isn't the run the manifest describes")

    by_name = {c["name"]: c for c in measured["classes"]}
    for c in scenario["classes"]:
        run["classes"][c["name"]] = judge(by_name[c["name"]], manifest.class_rate(c, planned["rate"]),
                                          measured["duration_s"], measured["deadline_us"], c["arrivals"] == "poisson")
    judged = [run["classes"][c["name"]] for c in scenario["classes"] if c["judged"]]
    verdicts = [c["verdict"] for c in judged]
    # One class that surely missed its target is enough to fail; passing takes all
    run["verdict"] = FAIL if FAIL in verdicts else INCONCLUSIVE if INCONCLUSIVE in verdicts else PASS
    run["reason"] = "; ".join(
        (f"{name}: " if len(run["classes"]) > 1 else "") + c["reason"] for name, c in run["classes"].items()
        if c in judged and c["verdict"] == run["verdict"] and c["reason"])
    run["good_fraction"] = min(c["good_fraction"] for c in judged)
    run["busiest_thread"] = busiest_thread(result)
    run["owner_shares"] = key_owner_shares(result)
    run["limit"] = who_was_the_limit(all(c["met_target"] for c in judged), all(c["generator_on_time"] for c in judged),
                                     run["busiest_thread"])
    clocks = [s["mhz"] for s in result["cpu_samples"] if s["mhz"] is not None]
    run["server_mhz"] = round(sum(clocks) / len(clocks)) if clocks else None
    run["commands"] = {"servers": result["server_commands"], "generator": result["generator_command"]}
    # Kept until the repeats are merged, then dropped
    run["histograms"] = {name: (by_name[name]["histograms"], by_name[name]["scheduled"]) for name in run["classes"]}
    return run


# ---------------------------------------------------------------- repeats and ladders

def merged_percentiles(runs, name):
    """Percentiles of all repeats of one configuration together, from the sum
    of their histograms: an average of p99s is no p99 of anything. None where
    any of the runs couldn't state it."""
    result = {}
    for label, per_mille in (("p50", 500), ("p99", 990), ("p99.9", 999)):
        stated = [r["classes"][name]["percentiles_ns"][label] for r in runs]
        if not runs or None in stated:
            result[label] = {"value_ns": None, "low_ns": None, "high_ns": None}
            continue
        buckets, scheduled = collections.Counter(), 0
        for r in runs:
            histograms, count = r["histograms"][name]
            scheduled += count
            for bucket, n in histograms["intended"]:
                buckets[bucket] += n
        value = quantile(list(buckets.items()), runs[0]["histograms"][name][0]["sub_bits"], per_mille, scheduled)
        result[label] = {"value_ns": value, "low_ns": min(stated), "high_ns": max(stated)}
    return result


def analyze_rate(rate, runs, class_names):
    """All repeats of one engine at one rate"""
    verdicts = collections.Counter(r["verdict"] for r in runs)
    if verdicts[PASS] == len(runs):
        state = "passes"
    elif 3 * verdicts[FAIL] >= 2 * len(runs):
        state = "fails"
    else:
        state = "undecided"
    usable = [r for r in runs if r["status"] == "ok"]
    return {
        "rate": rate, "state": state, "repeats": len(runs),
        "verdicts": {v: verdicts[v] for v in (PASS, FAIL, INCONCLUSIVE)},
        "good_fraction": [min(r["good_fraction"] for r in usable), max(r["good_fraction"] for r in usable)] if usable else None,
        "busiest_thread": max((r["busiest_thread"] for r in usable if r["busiest_thread"] is not None), default=None),
        "limits": sorted({r["limit"] for r in runs if r["limit"]}),
        "largest_owner_share": max((max(r["owner_shares"]) for r in usable if r["owner_shares"]), default=None),
        "classes": {name: merged_percentiles(usable, name) for name in class_names},
    }


def three_digits(rate):
    """Rounded to three significant digits: finer steps than that are noise"""
    scale = 10 ** max(0, len(str(int(rate))) - 3)
    return max(1, round(rate / scale) * scale)


def capacity(ladder):
    """What the ladder of rates proves: never one number, but the highest rate
    that surely works and the lowest that surely doesn't"""
    passes = [step["rate"] for step in ladder if step["state"] == "passes"]
    fails = [step["rate"] for step in ladder if step["state"] == "fails"]
    lower, upper = max(passes, default=None), min(fails, default=None)
    notes, further = [], []
    if lower is not None:
        doubts = [step["rate"] for step in ladder if step["rate"] < lower and step["verdicts"][FAIL]]
        if doubts:
            notes.append(f"not monotonic: a run failed at {', '.join(f'{r:,}' for r in doubts)}, below a rate that passed")
    if lower is not None and upper is not None and upper < lower:
        # Neither bound means anything until this is understood
        return {"lower": None, "upper": None, "notes": notes, "next_rates": sorted({upper, lower})}
    if min((step["repeats"] for step in ladder), default=0) < 3:
        notes.append("fewer than 3 repeats at some rates: a first look, not a result")
    undecided = [step["rate"] for step in ladder if step["state"] == "undecided"
                 and (lower is None or step["rate"] > lower) and (upper is None or step["rate"] < upper)]
    if undecided:
        notes.append(f"undecided: {', '.join(f'{r:,}' for r in undecided)}")
    if lower is None and upper is None:
        further = undecided
    elif upper is None:
        notes.append("nothing failed: the real limit is higher")
        further = [three_digits(lower * LADDER_STEP)]
    elif lower is None:
        notes.append("nothing passed: the real limit is lower")
        further = [three_digits(upper / LADDER_STEP)]
    elif upper / lower > CLOSE_ENOUGH:
        middle = three_digits((lower * upper) ** 0.5)
        further = [middle] if lower < middle < upper else []
    return {"lower": lower, "upper": upper, "notes": notes, "next_rates": further}


# ---------------------------------------------------------------- bundles

def read_bundle(path):
    def read(name):
        try:
            return json.loads((path / name).read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise BadBundle(f"{path / name}: {error}") from None
    plan, about = read("manifest.json"), read("environment.json")
    if plan["schema_version"] != 1 or about["schema_version"] != 1:
        raise BadBundle(f"{path}: a schema this version doesn't know")
    try:
        scenario = manifest.recheck(plan["scenario"])       # fills in fields newer than the bundle
    except manifest.ManifestError as error:
        raise BadBundle(f"{path / 'manifest.json'}: {error}") from None
    return {"path": path, "scenario": scenario, "runs": plan["runs"], "environment": about}


def comparable(bundle):
    """What must be equal in bundles that are analysed together"""
    s, e = bundle["scenario"], bundle["environment"]
    return {
        "scenario": {k: v for k, v in s.items() if k not in ("rates", "repeats", "engines", "question", "order_seed")},
        "engines": {engine["name"]: {k: v for k, v in engine.items() if k != "rates"} for engine in s["engines"]},
        "checksums": {name: b["sha256"] for name, b in e["binaries"].items()},
        "machine": {k: e[k] for k in ("cpu", "kernel", "cpus_online", "smt", "turbo_off", "power_profile")},
    }


def check_comparable(bundles):
    seen = comparable(bundles[0])
    for bundle in bundles[1:]:
        other = comparable(bundle)
        for part in ("scenario", "machine"):
            if seen[part] != other[part]:
                different = [k for k in seen[part] if seen[part][k] != other[part].get(k)]
                raise BadBundle(f"{bundle['path']} can't be added to {bundles[0]['path']}: "
                                f"its {part} differs in {', '.join(different)}")
        for part in ("engines", "checksums"):       # each may have some that the other hasn't
            for name, value in other[part].items():
                if seen[part].setdefault(name, value) != value:
                    raise BadBundle(f"{bundle['path']} can't be added to {bundles[0]['path']}: {name} differs ({part})")


def analyze(paths):
    bundles = [read_bundle(pathlib.Path(p)) for p in paths]
    check_comparable(bundles)
    scenario = bundles[0]["scenario"]
    class_names = [c["name"] for c in scenario["classes"]]
    runs, engine_configs = [], {}
    for bundle in bundles:
        engine_configs.update({e["name"]: e for e in bundle["scenario"]["engines"]})
        for planned in bundle["runs"]:
            directory = bundle["path"] / "runs" / planned["id"]
            runs.append({**analyze_run(scenario, planned, directory, bundle["environment"]["clock_ticks_per_second"]),
                         "bundle": bundle["path"].name})
    engines = {}
    for name, config in engine_configs.items():
        mine = [r for r in runs if r["engine"] == name]
        ladder = [analyze_rate(rate, [r for r in mine if r["rate"] == rate], class_names)
                  for rate in sorted({r["rate"] for r in mine})]
        engines[name] = {"config": {k: v for k, v in config.items() if k != "rates"}, "ladder": ladder,
                         "capacity": capacity(ladder)}
    for r in runs:
        r.pop("histograms", None)
    return {
        "schema_version": 1,
        "target": {"good_fraction": TARGET_GOOD, "max_error_fraction": MAX_ERRORS, "deadline_us": scenario["deadline_us"]},
        "scenario": {k: v for k, v in scenario.items() if k not in ("rates", "engines", "repeats")},
        "environment": bundles[0]["environment"],
        "warnings": sorted({w for b in bundles for w in b["environment"]["warnings"]}),
        "bundles": [b["path"].name for b in bundles],
        "engines": engines, "runs": runs,
    }


def write(result, out):
    out.mkdir(parents=True, exist_ok=True)
    (out / "analysis.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    (out / "report.md").write_text(report.markdown(result), encoding="utf-8")
    for theme in report.THEMES:
        (out / f"capacity-{theme}.svg").write_text(report.chart(result, theme), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Analyses what run.py wrote.")
    parser.add_argument("bundles", nargs="+")
    parser.add_argument("--out", help="where to write (default: the first directory)")
    args = parser.parse_args()
    try:
        result = analyze(args.bundles)
    except BadBundle as error:
        print(f"analyze.py: {error}", file=sys.stderr)
        return 2
    out = pathlib.Path(args.out or args.bundles[0])
    write(result, out)
    print(report.capacity_table(result))
    print(f"\n{out / 'report.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
