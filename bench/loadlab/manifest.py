"""Reads and checks a scenario file: what to run, against what, and how often.

Everything is checked before anything starts, and a field nobody knows is an
error: a misspelt option that was quietly ignored would be found, if ever,
after an hour of measuring the wrong thing.
"""

import json
import random
import re

from benchlib import cpu_list

SCHEMA_VERSION = 1
NAME = re.compile(r"[A-Za-z0-9_-]{1,32}")
REQUIRED = object()

# Options the runner sets itself: a second value would contradict the record
RESERVED_FLAGS = {"--port", "--bind", "--dir", "--threads", "--io-threads", "--maxkeys", "--routing-seed",
                  "--appendonly", "--appendfilename", "--save", "--logfile", "--daemonize", "--requirepass",
                  "--requirepass-file"}


class ManifestError(Exception):
    pass


# --- what a value may be: each returns why it can't be, or None

def integer(low, high):
    def check(value):
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            return f"must be a whole number from {low} to {high}"
    return check


def number(low, high):
    def check(value):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            return f"must be a number from {low} to {high}"
    return check


def text(pattern, description):
    def check(value):
        if not isinstance(value, str) or not re.fullmatch(pattern, value):
            return f"must be {description}"
    return check


def choice(*allowed):
    def check(value):
        if value not in allowed:
            return "must be one of " + ", ".join(map(str, allowed))
    return check


def boolean(value):
    if not isinstance(value, bool):
        return "must be true or false"


def list_of(check_item, at_least=1):
    def check(value):
        if not isinstance(value, list) or len(value) < at_least:
            return f"must be a list with at least {at_least} item{'s' if at_least != 1 else ''}"
        for item in value:
            problem = check_item(item)
            if problem:
                return f"has an item that {problem}: {item!r}"
    return check


def anything(value):
    return None


a_name = text(NAME.pattern, "1 to 32 letters, digits, '-' or '_'")
cpus = text(r"\d{1,4}(-\d{1,4})?(,\d{1,4}(-\d{1,4})?)*", 'a list of CPUs such as "0-3" or "8,10"')
rates = list_of(integer(1, 100_000_000))

SCENARIO = {
    "schema_version": (choice(SCHEMA_VERSION), REQUIRED),
    "name": (a_name, REQUIRED),
    "question": (text(r"(?s).+", "a sentence"), REQUIRED),
    "seed": (integer(0, 2**63 - 1), REQUIRED),
    "order_seed": (integer(0, 2**64), None),    # of the runs' order alone (default: the seed)
    "deadline_us": (integer(1, 60_000_000), REQUIRED),
    "warmup_s": (integer(0, 3600), 5),
    "duration_s": (integer(1, 3600), REQUIRED),
    "drain_s": (integer(1, 600), 10),
    "repeats": (integer(1, 100), REQUIRED),
    "rates": (rates, REQUIRED),
    "classes": (list_of(anything), REQUIRED),
    "engines": (list_of(anything), REQUIRED),
}
CLASS = {
    "name": (a_name, REQUIRED),
    "share": (number(0.000001, 1), None),       # of the offered rate...
    "rate": (integer(1, 100_000_000), None),    # ...or requests per second, whatever is offered
    "connections": (integer(1, 100_000), REQUIRED),
    "threads": (integer(1, 256), REQUIRED),
    "keys": (integer(1, 2**32 - 1), REQUIRED),
    "value_size": (integer(1, 512 * 1024 * 1024), REQUIRED),
    "set_ratio": (number(0, 1), REQUIRED),
    "arrivals": (choice("constant", "poisson"), "poisson"),
    "zipf_s": (number(0, 10), None),            # none: every key equally likely
    "tag": (a_name, None),
    "shift_at_s": (integer(1, 3600), None),
    "shift_by": (integer(1, 2**32 - 1), None),
    "judged": (boolean, True),                  # false: it is only there to disturb the others
}
ENGINE = {
    "name": (a_name, REQUIRED),
    "kind": (choice("kosh", "redis"), REQUIRED),
    "server_cpus": (cpus, REQUIRED),
    "generator_cpus": (cpus, REQUIRED),
    "instances": (integer(1, 64), 1),
    "rates": (rates, None),                     # instead of the scenario's
    "flags": (list_of(text(r"\S(.*\S)?", "an option or its value"), at_least=0), []),
    "threads": (integer(1, 256), 1),            # Kosh only, like the next two
    "maxkeys": (integer(1, 2**62), 2_000_000),
    "routing_seed": (text(r"[0-9a-fA-F]{32}", "32 hexadecimal digits"), None),
    "io_threads": (integer(1, 128), None),      # Redis only
}
KOSH_ONLY, REDIS_ONLY = {"threads", "maxkeys", "routing_seed"}, {"io_threads"}


def fields(value, table, where):
    """`value` with every default filled in, or a ManifestError"""
    if not isinstance(value, dict):
        raise ManifestError(f"{where} must be an object")
    for name in value:
        if name not in table:
            raise ManifestError(f"{where}: there is no field '{name}' (known: {', '.join(table)})")
    result = {}
    for name, (check, default) in table.items():
        if name not in value:
            if default is REQUIRED:
                raise ManifestError(f"{where}: '{name}' is missing")
            result[name] = default
            continue
        problem = check(value[name])
        if problem:
            raise ManifestError(f"{where}: '{name}' {problem}, not {value[name]!r}")
        result[name] = value[name]
    return result


def unique(items, what):
    for i, item in enumerate(items):
        if any(other["name"] == item["name"] for other in items[:i]):
            raise ManifestError(f"two {what} are named '{item['name']}'")


def check_class(c, scenario):
    where = f"class '{c['name']}'"
    if (c["share"] is None) == (c["rate"] is None):
        raise ManifestError(f"{where} needs either 'share' or 'rate'")
    if c["threads"] > c["connections"]:
        raise ManifestError(f"{where}: each generator thread needs a connection")
    if (c["shift_at_s"] is None) != (c["shift_by"] is None):
        raise ManifestError(f"{where}: 'shift_at_s' and 'shift_by' go together")
    if c["shift_by"] is not None:
        if c["zipf_s"] is None or c["shift_by"] >= c["keys"] or c["shift_at_s"] >= scenario["duration_s"]:
            raise ManifestError(f"{where}: a shift needs 'zipf_s', fewer places than keys, and a time within the run")


def check_engine(raw, e, scenario):
    where = f"engine '{e['name']}'"
    for name in raw:
        if name in (REDIS_ONLY if e["kind"] == "kosh" else KOSH_ONLY):
            raise ManifestError(f"{where}: '{name}' isn't an option of {e['kind']}")
    for flag in e["flags"]:
        if flag.split("=")[0] in RESERVED_FLAGS:
            raise ManifestError(f"{where}: the runner sets {flag} itself")
    server, generator = cpu_list(e["server_cpus"]), cpu_list(e["generator_cpus"])
    if server & generator:
        raise ManifestError(f"{where}: the server and the generator share CPUs {sorted(server & generator)}")
    if e["instances"] > 1 and len(server) != e["instances"]:
        raise ManifestError(f"{where}: {e['instances']} instances need as many server CPUs, one each")
    if e["routing_seed"] and e["threads"] == 1:
        raise ManifestError(f"{where}: 'routing_seed' needs more than one thread")
    threads = sum(c["threads"] for c in scenario["classes"])
    if threads > len(generator):
        raise ManifestError(f"{where}: {threads} generator threads, each spinning on a CPU, need more than "
                            f"{len(generator)} CPUs")
    keys = sum(c["keys"] for c in scenario["classes"])
    # Each thread holds an equal share of --maxkeys, and one may own every key
    if e["kind"] == "kosh" and e["maxkeys"] < keys * e["threads"]:
        raise ManifestError(f"{where}: 'maxkeys' must be at least {keys * e['threads']} so that nothing is evicted, "
                            "even if one thread owns every key")
    for c in scenario["classes"]:
        if e["instances"] > min(c["keys"], c["connections"]):
            raise ManifestError(f"{where}: class '{c['name']}' needs a key and a connection for each instance")
        if e["instances"] > 1 and c["zipf_s"] is not None and c["arrivals"] != "poisson":
            raise ManifestError(f"{where}: Zipf keys over several instances need Poisson arrivals")


def check(raw):
    """The scenario with every default filled in, or a ManifestError"""
    s = fields(raw, SCENARIO, "the scenario")
    s["classes"] = [fields(c, CLASS, f"class {i + 1}") for i, c in enumerate(s["classes"])]
    raw_engines = s["engines"]
    s["engines"] = [fields(e, ENGINE, f"engine {i + 1}") for i, e in enumerate(raw_engines)]
    unique(s["classes"], "classes")
    unique(s["engines"], "engines")
    for c in s["classes"]:
        check_class(c, s)
    tags = [c["tag"] for c in s["classes"]]
    if len(set(tags)) != len(tags):
        raise ManifestError("two classes would share their keys: give them different tags")
    if not any(c["judged"] for c in s["classes"]):
        raise ManifestError("at least one class must be judged")
    shares = [c["share"] for c in s["classes"] if c["share"] is not None]
    if not shares or abs(sum(shares) - 1) > 1e-9:
        raise ManifestError("the classes' shares of the offered rate must add up to 1")
    for given, e in zip(raw_engines, s["engines"]):
        check_engine(given, e, s)
        if e["rates"] is None:
            e["rates"] = s["rates"]
        if len(set(e["rates"])) != len(e["rates"]):
            raise ManifestError(f"engine '{e['name']}': the same rate twice; use 'repeats'")
    return s


def recheck(checked):
    """Checks a scenario that has its defaults filled in: one changed since, or
    one from a bundle. It says None where a file would leave the field out, and
    names the options of the other kind of engine."""
    def as_written(item, foreign=()):
        return {k: v for k, v in item.items() if v is not None and k not in foreign}
    return check({**as_written(checked), "classes": [as_written(c) for c in checked["classes"]],
                  "engines": [as_written(e, REDIS_ONLY if e["kind"] == "kosh" else KOSH_ONLY)
                              for e in checked["engines"]]})


def load(path):
    """A scenario file, or the manifest.json of a bundle, to run it again"""
    def no_duplicates(pairs):
        names = [name for name, _ in pairs]
        for name in names:
            if names.count(name) > 1:
                raise ManifestError(f"{path}: '{name}' is given twice")
        return dict(pairs)
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f, object_pairs_hook=no_duplicates)
        if isinstance(raw, dict) and set(raw) == {"schema_version", "scenario", "runs"}:
            return recheck(raw["scenario"])
        return check(raw)
    except OSError as error:
        raise ManifestError(f"can't read {path}: {error.strerror}") from error
    except ValueError as error:
        raise ManifestError(f"{path} isn't JSON: {error}") from error


def class_rate(c, offered):
    return c["rate"] if c["rate"] is not None else max(1, round(offered * c["share"]))


def plan(scenario):
    """Every run, in order. Each repeat runs every engine at every rate once,
    in its own shuffled order, so that a machine that gets slower with time
    (heat, a background job) slows no engine or rate more than another. The
    order depends only on the seed."""
    order = random.Random(scenario["seed"] if scenario["order_seed"] is None else scenario["order_seed"])
    runs = []
    for repeat in range(1, scenario["repeats"] + 1):
        block = [(e["name"], rate) for e in scenario["engines"] for rate in e["rates"]]
        order.shuffle(block)
        for engine, rate in block:
            runs.append({"id": f"{len(runs) + 1:03}-{engine}-{rate}-r{repeat}", "engine": engine,
                         "rate": rate, "repeat": repeat})
    return runs


def seconds(scenario):
    """About how long the whole plan takes, without prefill and slow drains"""
    return len(plan(scenario)) * (scenario["warmup_s"] + scenario["duration_s"] + 2)
