"""Version 1 scenario checks. No client or game assets are needed."""

import json
import math
import re

from client import Error
from commands import KEYS, MODS, validate_condition, validate_comparison
from fixtures import FIXTURES


def integer(low=0, high=2**64 - 1):
    return lambda v: type(v) is int and low <= v <= high


def string(v):
    return isinstance(v, str) and bool(v)


def boolean(v):
    return type(v) is bool


def digest(v):
    return isinstance(v, str) and re.fullmatch("[0-9a-f]{16}", v)


def point(v):
    return isinstance(v, list) and len(v) == 2 and all(integer(0, 4095)(i) for i in v)


def selector(v, *, nested=False):
    if string(v):
        return True
    if not isinstance(v, dict) or not v or "entity" in v:
        return False
    if "ancestor" in v and (nested or not selector(v["ancestor"], nested=True)):
        return False
    # Additional properties match the runtime node schema.
    return all(string(v[k]) for k in ("key", "role", "kind", "ref", "text") if k in v)


def location(v):
    return point(v) or selector(v)


def pointer(v):
    return location(v) or (
        isinstance(v, dict)
        and v.keys() == {"entity"}
        and integer(1, 0xFFFFFFFF)(v["entity"])
    )


def keypress(v):
    if not string(v):
        return False
    *mods, key = v.lower().split("+")
    return all(m in MODS for m in mods) and (
        key in KEYS or len(key) == len(key.upper()) == 1
    )


def fields(obj, rules, required=()):
    if not isinstance(obj, dict):
        raise Error("EXPECTED_OBJECT")
    for name in required:
        if name not in obj:
            raise Error("MISSING_FIELD", field=name)
    for name, value in obj.items():
        if name not in rules:
            raise Error("UNKNOWN_FIELD", field=name)
        if not rules[name](value):
            raise Error("INVALID_FIELD", field=name)


dimension = integer(64, 4096)
fixture = lambda v: v in FIXTURES
text = lambda v: isinstance(v, str) and len(v.encode("utf-8")) <= 4096
space = lambda v: v == "viewport"
button = lambda v: v in ("left", "right")
any_value = lambda v: True
wait_fields = {
    "screen": string,
    "target": selector,
    "event": string,
    "since": integer(),
    "path": string,
    "equals": any_value,
    "gone": boolean,
    "presence": string,
    "is": lambda v: isinstance(v, dict),
    "stable_ticks": integer(1, 6000),
    "timeout": lambda v: type(v) in (int, float) and 0 <= v <= 120,
}
capture_fields = {
    "target": selector,
    "annotate": boolean,
    "cursor": boolean,
    "raw": boolean,
    "layer": lambda v: v in ("full", "world", "ui"),
    "scale": lambda v: type(v) in (int, float) and 0 < v <= 4,
    "if_changed": lambda v: isinstance(v, str) and re.fullmatch("[0-9a-f]{64}", v),
    "region": lambda v: (
        isinstance(v, list)
        and len(v) == 4
        and all(type(i) is int for i in v)
        and min(v[2:]) > 0
    ),
}

# Each entry declares all allowed parameters and the required subset.
RULES = {}


def register(names, required="", **rules):
    for name in names.split():
        RULES[name] = (rules, required.split())


register("status fingerprint gumps perf audit reset pause release capabilities")
register("click rightclick dblclick hover", "target", target=pointer, space=space)
register("mousedown mouseup", "target", target=pointer, button=button, space=space)
register("focus check uncheck activate clear", "target", target=selector, space=space)
register("inspect why find", "target", target=selector)
register("fill", "target text", target=selector, text=text, space=space)
register("type", "text", text=text)
register("set", "target value", target=selector, value=integer(0, 100))
register(
    "scroll",
    "target",
    target=location,
    button=lambda v: v in ("up", "down"),
    count=integer(1, 100),
    space=space,
)
register(
    "drag",
    "target to",
    target=location,
    to=location,
    space=space,
    button=lambda v: v == "left",
)
register("move", "target to", target=selector, to=point, space=space)
register("resize", "width height", width=dimension, height=dimension)
register("press keydown keyup", "key", key=keypress)
register("step", count=integer(1, 6000))
register("advance", "ms", ms=integer())
register("benchmark", count=integer(1, 500), tree=boolean)
register("expect wait", **wait_fields)
register(
    "settle", timeout=wait_fields["timeout"], stable_ticks=wait_fields["stable_ticks"]
)
register("state", path=string)
register("diff", revision=digest)
register("snapshot", full=boolean, actionable=boolean)
register("screenshot", **capture_fields)
register("observe", full=boolean, **capture_fields)
register("pixel pick", "x y", x=integer(0, 4095), y=integer(0, 4095))
register(
    "world",
    container=integer(0, 0xFFFFFFFF),
    graphic=integer(0, 65535),
    kind=lambda v: v in ("mobile", "item"),
    range=integer(),
    offset=integer(),
    limit=integer(1, 512),
)
register("inventory", container=integer(1, 0xFFFFFFFE))
register("events", since=integer(), generation=integer(), last=integer(1, 512))
register("logs", last=integer(1, 512))
register("fixture", "name", name=fixture)
register(
    "preview",
    "layout",
    layout=lambda v: string(v) and v.isascii(),
    lines=lambda v: isinstance(v, list) and all(isinstance(line, str) for line in v),
)

ROOT = {
    "version": integer(1, 1),
    "fingerprint_version": integer(1, 2),
    "fixture": fixture,
    "steps": lambda v: isinstance(v, list) and len(v) <= 1000,
    "width": dimension,
    "height": dimension,
    "data_dir": string,
    "final": digest,
    "packages": lambda v: isinstance(v, list) and all(map(string, v)),
}
STEP = {
    "method": string,
    "params": lambda v: isinstance(v, dict),
    "state": digest,
    "tick": integer(),
    "start_tick": integer(),
    "order": integer(),
    "input_mode": lambda v: v == "direct",
    "components": lambda v: isinstance(v, dict) and all(map(digest, v.values())),
    "baseline": string,
    "masks": any_value,
    "threshold": any_value,
    "allow_pixels": any_value,
}


def validate_step(step, root):
    fields(step, STEP, ("method",))
    method = step["method"]
    params = step.get("params", {})
    if method not in RULES or "output" in params:
        raise Error("UNSUPPORTED_SCENARIO_STEP", method=method)
    rules, required = RULES[method]
    fields(params, rules, required)
    if method in ("wait", "expect"):
        validate_condition(params)
        if method == "expect" and params.get("stable_ticks", 1) != 1:
            raise Error("INVALID_CONDITION")
    if method == "snapshot" and params.get("full") and params.get("actionable"):
        raise Error("CONFLICTING_OPTIONS")
    if method == "preview":
        lines = params.get("lines", [])
        # Packet header, identifiers, position and two length fields use 23 bytes.
        if (
            len(params["layout"])
            + sum(2 + len(line.encode("utf-16be")) for line in lines)
            > 65535 - 23
        ):
            raise Error("INVALID_PACKET")
    if "input_mode" in step and method != "activate":
        raise Error("INVALID_FIELD", field="input_mode")
    if "baseline" not in step:
        if {"masks", "threshold", "allow_pixels"} & step.keys():
            raise Error("MISSING_BASELINE")
        return
    if method not in ("screenshot", "observe"):
        raise Error("EXPECTED_SCREENSHOT")
    if params.get("raw") or "if_changed" in params:
        raise Error("INVALID_BASELINE")
    validate_comparison(
        step.get("masks", []), step.get("threshold", 0), step.get("allow_pixels", 0)
    )
    if "\x00" in step["baseline"] or not (root / step["baseline"]).is_file():
        raise Error("MISSING_BASELINE")


def unique_object(items):
    result = {}
    for k, v in items:
        if k in result:
            raise Error("DUPLICATE_FIELD", field=k)
        result[k] = v
    return result


def finite_number(value):
    number = float(value)
    if not math.isfinite(number):
        raise Error("INVALID_NUMBER")
    return number


def read_scenario(file):
    try:
        spec = json.loads(
            file.read_text(encoding="utf-8"),
            object_pairs_hook=unique_object,
            parse_float=finite_number,
            parse_constant=finite_number,
        )
        # Reject unpaired surrogate escapes before passing text to the mailbox.
        json.dumps(spec, ensure_ascii=False).encode("utf-8")
    except json.JSONDecodeError as exc:
        raise Error("INVALID_JSON", line=exc.lineno, column=exc.colno) from exc
    except (ValueError, RecursionError, OSError) as exc:
        raise Error("INVALID_SCENARIO", reason=type(exc).__name__) from exc
    fields(spec, ROOT, ("version", "steps"))
    for index, step in enumerate(spec["steps"]):
        try:
            validate_step(step, file.parent)
        except Error as exc:
            exc.data["index"] = index
            raise
    return spec
