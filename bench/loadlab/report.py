"""Turns an analysis into a page a person can check: the answer first, then
everything it rests on, rejected runs included."""

import html
import math

SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"
# The colours of docs/assets/make_figures.py, checked for colour-blind readers.
# An engine keeps its colour by its place in the scenario.
THEMES = {
    "light": {"ink": "#1f2328", "muted": "#59636e", "axis": "#d1d9e0", "grid": "#e8ebef", "surface": "#ffffff",
              "series": ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4"]},
    "dark": {"ink": "#f0f6fc", "muted": "#9198a1", "axis": "#3d444d", "grid": "#262c34", "surface": "#0d1117",
             "series": ["#3987e5", "#d95926", "#199e70", "#c98500", "#d55181"]},
}


def duration(ns):
    if ns is None:
        return "N/A"
    for limit, scale, unit in ((1e3, 1, "ns"), (1e6, 1e3, "µs"), (1e9, 1e6, "ms")):
        if ns < limit:
            return f"{ns / scale:.3g} {unit}"
    return f"{ns / 1e9:.3g} s"


def percent(fraction):
    """Never rounded up to a round 100%: 99.996% isn't all of them"""
    if fraction is None:
        return "N/A"
    if fraction == 1:
        return "100%"
    return f"{math.floor(fraction * 10000) / 100:.2f}%"


def number(value):
    return "–" if value is None else f"{value:,}"


def cell(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


def table(header, rows, align=""):
    """`align`: one letter for each column, r for right"""
    line = ["---:" if a == "r" else "---" for a in align.ljust(len(header), "l")]
    return "\n".join("| " + " | ".join(map(cell, row)) + " |" for row in [header, line, *rows])


def bounds(c):
    if c["lower"] is not None and c["upper"] is not None:
        return f"{c['lower']:,}", f"{c['upper']:,}"
    if c["lower"] is not None:
        return f"{c['lower']:,}", "not reached"
    if c["upper"] is not None:
        return "not reached", f"{c['upper']:,}"
    return "unknown", "unknown"


def capacity_table(a):
    rows = [(name, *bounds(e["capacity"]), "; ".join(e["capacity"]["notes"]) or "–") for name, e in a["engines"].items()]
    return table(["Engine", "Every run passed at (req/s)", "Fails at (req/s)", "Notes"], rows, "lrrl")


def spread(pair, show):
    if pair is None:
        return "N/A"
    low, high = map(show, pair)
    return low if low == high else f"{low} – {high}"


def ladder_table(a, engine):
    several = len(a["scenario"]["classes"]) > 1
    header = ["Offered req/s", "Runs", "Pass / fail / inconclusive", "Good requests", "Busiest thread", "Limited by"]
    names = [c["name"] for c in a["scenario"]["classes"]]
    header += [f"{name + ' ' if several else ''}{p}" for name in names for p in ("p50", "p99")]
    rows = []
    for step in engine["ladder"]:
        v = step["verdicts"]
        row = [number(step["rate"]), step["repeats"], f"{v['PASS']} / {v['FAIL']} / {v['INCONCLUSIVE']}",
               spread(step["good_fraction"], percent),
               "N/A" if step["busiest_thread"] is None else f"{step['busiest_thread']:.0%}",
               "; ".join(step["limits"]) or "–"]
        for name in names:
            for p in ("p50", "p99"):
                q = step["classes"][name][p]
                text = duration(q["value_ns"])
                if q["value_ns"] is not None and duration(q["low_ns"]) != duration(q["high_ns"]):
                    text += f" ({duration(q['low_ns'])} – {duration(q['high_ns'])})"
                row.append(text)
        rows.append(row)
    return table(header, rows, "rrlrrl" + "r" * 2 * len(names))


def shares_table(a):
    rows = []
    for name, e in a["engines"].items():
        for step in e["ladder"]:
            shares = [r["owner_shares"] for r in a["runs"]
                      if r["engine"] == name and r["rate"] == step["rate"] and r.get("owner_shares")]
            if shares and len(shares[0]) > 1:
                mean = [sum(s[i] for s in shares) / len(shares) for i in range(len(shares[0]))]
                rows.append((name, number(step["rate"]), " · ".join(f"{m:.1%}" for m in mean)))
    return table(["Engine", "Offered req/s", "Share of the commands, by the thread or process that owns the key"],
                 rows, "lrl") if rows else None


def runs_table(a):
    rows = []
    for r in a["runs"]:
        late = [c["generator_late_p99_ns"] for c in r["classes"].values() if c["generator_late_p99_ns"] is not None]
        rows.append((r["id"] if len(a["bundles"]) == 1 else f"{r['bundle']}/{r['id']}", r["verdict"],
                     percent(r.get("good_fraction")), duration(max(late)) if late else "N/A",
                     number(r.get("server_mhz")), r["reason"] or "–"))
    return table(["Run", "Verdict", "Good requests", "Generator late (p99)", "Server clock, MHz", "Why"], rows, "llrrrl")


def describe_class(c):
    rate = f"{c['rate']:,} req/s whatever is offered" if c["rate"] is not None else f"{c['share']:.0%} of the offered rate"
    keys = f"Zipf {c['zipf_s']}" if c["zipf_s"] is not None else "uniform"
    text = (f"**{c['name']}**: {rate}, {c['arrivals']} arrivals, {c['keys']:,} keys ({keys}), "
            f"{c['value_size']:,}-byte values, {c['set_ratio']:.0%} SET, {c['connections']} connections")
    if c["shift_by"] is not None:
        text += f", the hot keys move at {c['shift_at_s']} s"
    return text + ("" if c["judged"] else "; not judged, it is there to disturb the others")


def describe_engine(name, config):
    count = config["instances"]
    what = ("Kosh" if config["kind"] == "kosh" else "Redis") + (f", {count} processes" if count > 1 else "")
    if config["kind"] == "kosh":
        what += f", {config['threads']} thread" + ("s" if config["threads"] > 1 else "")
    elif config["io_threads"]:
        what += f", io-threads {config['io_threads']}"
    return (f"**{name}**: {what}, on CPUs {config['server_cpus']}; the generator on CPUs {config['generator_cpus']}"
            + (f"; `{' '.join(config['flags'])}`" if config["flags"] else ""))


def markdown(a):
    s, e, target = a["scenario"], a["environment"], a["target"]
    out = [f"# {s['name']}", s["question"]]
    if a["warnings"]:
        out.append("\n".join(f"> **Warning:** {w}." for w in a["warnings"]))
    out += [
        "## Answer",
        f"The target: {target['good_fraction']:.0%} of all scheduled requests answered rightly within "
        f"{duration(target['deadline_us'] * 1000)} of the moment they were due, and at most "
        f"{target['max_error_fraction']:.1%} errors.",
        capacity_table(a),
        "The real limit is between the two rates. An inconclusive run counts for neither.",
        '<picture>\n  <source media="(prefers-color-scheme: dark)" srcset="capacity-dark.svg">\n'
        '  <img alt="Share of good requests at each offered rate, for each engine. The same numbers are in the '
        'tables below." src="capacity-light.svg" width="100%">\n</picture>',
        "## Conditions",
        "\n".join(f"- {line}" for line in (
            f"{e['cpu']}, kernel {e['kernel']}, " + (f"a virtual machine ({e['virtual_machine']})" if e["virtual_machine"]
                                                      else "no virtual machine"),
            f"SMT {e['smt'] or 'unknown'}, turbo " + {"0": "on", "1": "off"}.get(e["turbo_off"], "unknown")
            + f", power profile {e['power_profile'] or 'unknown'}",
            f"commit `{(e['git_commit'] or 'unknown')[:12]}`, {e['compiler']}, {e['build_type']}",
            *(f"{b['version'] or name}" for name, b in e["binaries"].items() if b["version"]),
            f"each run: a new server, every key written first, {s['warmup_s']} s warm-up, {s['duration_s']} s measured",
            *(describe_class(c) for c in s["classes"]),
            *(describe_engine(name, engine["config"]) for name, engine in a["engines"].items()))),
        "## Every rate",
        "Percentiles come from the histograms of all repeats added together; in brackets, the lowest and highest "
        "single run. N/A means that at least one run couldn't state it.",
    ]
    for name, engine in a["engines"].items():
        out += [f"### {name}", ladder_table(a, engine)]
    shares = shares_table(a)
    if shares:
        out += ["## Who owned the traffic", shares]
    out += ["## Every run", runs_table(a), "## Next"]
    todo = [f"- {name}: `--engines {name} --rates {','.join(map(str, engine['capacity']['next_rates']))}`"
            for name, engine in a["engines"].items() if engine["capacity"]["next_rates"]]
    out.append("Rates that would tell more, as options for `run.py`:\n\n" + "\n".join(todo) if todo
               else "The bounds are within 5% of each other: more rates wouldn't tell much more.")
    out += ["## Reproduce",
            "```bash\n" + "\n".join(f"python3 bench/loadlab/run.py {b}/manifest.json --out NEW_DIR" for b in a["bundles"])
            + f"\npython3 bench/loadlab/analyze.py {' '.join(a['bundles'])}\n```",
            "`analysis.json` has the exact command of every server and generator."]
    return "\n\n".join(out) + "\n"


# ---------------------------------------------------------------- the chart

def chart(a, theme):
    """Good requests against the offered rate. Each point is the worst repeat,
    and the bar above it reaches to the best one."""
    t = THEMES[theme]
    engines = [(name, [s for s in e["ladder"] if s["good_fraction"]]) for name, e in a["engines"].items()]
    # A colour is never used twice; the tables have the rest
    left_out, engines = engines[len(t["series"]):], engines[:len(t["series"])]
    rates = sorted({s["rate"] for _, steps in engines for s in steps})
    names = [name for name, _ in engines]
    width, left, right, top, bottom = 880, 64, 852, 116, 372
    body = []

    def text(x, y, value, colour, size=13, anchor="start", weight=400):
        body.append(f'<text x="{x:.1f}" y="{y:.1f}" fill="{colour}" font-size="{size}" text-anchor="{anchor}" '
                    f'font-weight="{weight}" font-family="{SANS}">{html.escape(str(value))}</text>')

    text(24, 32, "Good requests as the load rises", t["ink"], 18, weight=600)
    text(24, 54, f"Share answered rightly within {duration(a['target']['deadline_us'] * 1000)} of being due; "
                 "the worst repeat at each rate", t["muted"])
    x_legend = 24
    for i, name in enumerate(names):
        colour = t["series"][i]
        body.append(f'<circle cx="{x_legend + 5}" cy="82" r="5" fill="{colour}"/>')
        text(x_legend + 17, 86.5, name, t["ink"])
        x_legend += 17 + len(name) * 7.5 + 24

    if left_out:
        text(x_legend, 86.5, f"not drawn: {', '.join(name for name, _ in left_out)}", t["muted"])

    low, high = (math.log(rates[0]), math.log(rates[-1])) if rates else (0, 1)

    def x(rate):
        return (left + right) / 2 if high == low else left + 24 + (math.log(rate) - low) / (high - low) * (right - left - 48)

    def y(fraction):
        return bottom - fraction * (bottom - top)
    for tick in (0, 0.25, 0.5, 0.75, 1):
        body.append(f'<line x1="{left}" y1="{y(tick):.1f}" x2="{right}" y2="{y(tick):.1f}" '
                    f'stroke="{t["axis"] if tick == 0 else t["grid"]}"/>')
        text(left - 10, y(tick) + 4.5, f"{tick:.0%}", t["muted"], 12, "end")
    goal = y(a["target"]["good_fraction"])
    body.append(f'<line x1="{left}" y1="{goal:.1f}" x2="{right}" y2="{goal:.1f}" stroke="{t["muted"]}" stroke-dasharray="5 4"/>')
    text(left + 4, goal + 16, f"target {a['target']['good_fraction']:.0%}", t["muted"], 12)
    last = -math.inf
    for rate in rates:
        if x(rate) - last >= 58:        # labels that would touch are left out; the tables have every rate
            text(x(rate), bottom + 21, f"{rate / 1000:g}k", t["muted"], 12, "middle")
            last = x(rate)
    text((left + right) / 2, bottom + 45, "Offered requests per second (log scale)", t["muted"], 12, "middle")

    for i, (name, steps) in enumerate(engines):
        colour = t["series"][i]
        points = " ".join(f"{x(s['rate']):.1f},{y(s['good_fraction'][0]):.1f}" for s in steps)
        if len(steps) > 1:
            body.append(f'<polyline points="{points}" fill="none" stroke="{colour}" stroke-width="2" stroke-linejoin="round"/>')
        for s in steps:
            worst, best = s["good_fraction"]
            if y(worst) - y(best) >= 1:
                body.append(f'<line x1="{x(s["rate"]):.1f}" y1="{y(worst):.1f}" x2="{x(s["rate"]):.1f}" y2="{y(best):.1f}" '
                            f'stroke="{colour}" stroke-width="2" opacity="0.45"/>')
            body.append(f'<circle cx="{x(s["rate"]):.1f}" cy="{y(worst):.1f}" r="4.5" fill="{colour}" stroke="{t["surface"]}" '
                        f'stroke-width="2"><title>{html.escape(name)}, {s["rate"]:,} req/s: '
                        f'{percent(worst)}</title></circle>')
    height = 432
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
            f'role="img"><title>Good requests as the load rises: {html.escape(", ".join(names))}</title>'
            f'<rect width="{width}" height="{height}" fill="{t["surface"]}"/>' + "".join(body) + "</svg>\n")
