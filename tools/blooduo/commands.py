"""CLI, scenario and agent commands share these handlers."""

import hashlib
import math
import os
import re
import time
from pathlib import Path
from collections import Counter

from client import Error, atomic, digest, load, select
from fixtures import fixture, gump

POINTER = [
    "click",
    "rightclick",
    "dblclick",
    "hover",
    "focus",
    "fill",
    "clear",
    "check",
    "uncheck",
    "scroll",
    "mousedown",
    "mouseup",
    "activate",
]
KEYS = {
    "f1": 0x4000003A,
    "f2": 0x4000003B,
    "enter": 13,
    "return": 13,
    "tab": 9,
    "escape": 27,
    "space": 32,
    "backspace": 8,
    "delete": 127,
    "home": 0x4000004A,
    "end": 0x4000004D,
    "right": 0x4000004F,
    "left": 0x40000050,
    "arrowright": 0x4000004F,
    "arrowleft": 0x40000050,
    "arrowdown": 0x40000051,
    "arrowup": 0x40000052,
}
MODS = {"ctrl": 64, "alt": 256, "shift": 1, "cmd": 1024}
ACTIONS = POINTER + [
    "type",
    "keydown",
    "keyup",
    "press",
    "drag",
    "move",
    "reset",
    "release",
    "resize",
    "set",
    "pause",
    "resume",
    "step",
    "advance",
    "stop",
]
READS = [
    "status",
    "fingerprint",
    "snapshot",
    "inspect",
    "why",
    "find",
    "pick",
    "state",
    "inventory",
    "gumps",
    "world",
    "perf",
    "screenshot",
    "observe",
    "audit",
    "diff",
    "wait",
    "expect",
    "events",
    "logs",
    "pixel",
]
COMMANDS = (
    READS
    + ACTIONS
    + [
        "fixture",
        "preview",
        "batch",
        "capabilities",
        "credentials",
        "settle",
        "benchmark",
    ]
)


def small(obs):
    return {
        key: obs[key]
        for key in (
            "screen",
            "frame",
            "tick",
            "offline",
            "paused",
            "read_only",
            "connected",
            "width",
            "height",
            "packets_in",
            "packets_out",
            "last_packet",
            "keys_down",
            "left_down",
            "right_down",
        )
    }


def remember_ui(client, obs):
    # Keep only fingerprints of node metadata. Diff results use current values.
    path = client.path / ("ui-" + obs["revision"] + ".json")
    if path.exists():
        path.touch()
        return
    atomic(path, {n["ref"]: digest(n) for n in obs["nodes"]})
    for old in sorted(
        client.path.glob("ui-*.json"), key=lambda p: p.stat().st_mtime_ns, reverse=True
    )[16:]:
        old.unlink()


def ui_diff(client, obs, revision):
    if not isinstance(revision, str) or not re.fullmatch("[0-9a-f]{16}", revision):
        raise Error("INVALID_REVISION")
    path = client.path / ("ui-" + revision + ".json")
    if not path.exists():
        raise Error("EXPIRED_REVISION", hint="Take a new snapshot")
    old = load(path)
    current = {n["ref"]: n for n in obs["nodes"]}
    remember_ui(client, obs)
    return {
        "from": revision,
        "revision": obs["revision"],
        "added": [n for ref, n in current.items() if ref not in old],
        "changed": [
            n for ref, n in current.items() if ref in old and digest(n) != old[ref]
        ],
        "removed": sorted(old.keys() - current.keys()),
    }


def snapshot(obs, full=False, actionable=False):
    if actionable and full:
        raise Error("CONFLICTING_OPTIONS")
    if full:
        return obs
    keys = ["ref", "key", "role", "name", "value", "checked", "focused", "actionable"]
    keys.extend(["target_page", "current", "option_index"])
    if actionable:
        keys.extend(["owner", "actions", "px", "py"])
    rows = [
        {
            k: n[k]
            for k in keys
            if k in n
            and (
                n[k]
                or k in ("actionable", "owner", "px", "py", "current", "option_index")
                or k == "checked"
                and n["role"] in ("checkbox", "radio")
            )
        }
        for n in obs["nodes"]
        if n["visible"]
        and (
            bool(n["actions"])
            if actionable
            else n["key"] or n["role"] not in ("image", "group")
        )
    ]
    return {**small(obs), "revision": obs["revision"], "nodes": rows}


def property_at(obj, path):
    for key in path.split("."):
        if not isinstance(obj, dict) or key not in obj:
            raise Error("UNAVAILABLE_PROPERTY", path=path)
        obj = obj[key]
    return obj


PRESENCE = ["exists", "visible", "actionable", "hidden", "removed", "mismatch"]


def validate_condition(params):
    if not isinstance(params, dict) or not params.keys() & {
        "screen",
        "target",
        "path",
        "event",
    }:
        raise Error("EMPTY_CONDITION")
    target = params.get("target")
    mode = params.get("presence", "visible")
    fields = params.get("is", {})
    timeout = params.get("timeout", 5)
    stable = params.get("stable_ticks", 1)
    if (
        mode not in PRESENCE
        or not isinstance(fields, dict)
        or type(timeout) not in (int, float)
        or not 0 <= timeout <= 120
        or type(stable) is not int
        or not 1 <= stable <= 6000
        or ("path" in params) != ("equals" in params)
        or any(
            not isinstance(params[k], str) or not params[k]
            for k in ("screen", "path", "event")
            if k in params
        )
        or ("target" in params and (not isinstance(target, (str, dict)) or not target))
        or (target is None and (fields or "presence" in params or params.get("gone")))
        or (params.get("gone") and ("presence" in params or fields))
        or (mode == "removed" and fields)
        or (
            mode == "mismatch"
            and (
                not fields or not isinstance(target, str) or not target.startswith("@")
            )
        )
    ):
        raise Error("INVALID_CONDITION")


def typed_equal(actual, expected):
    # Python otherwise treats True as 1, including in nested lists.
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(
            typed_equal(actual[k], v) for k, v in expected.items()
        )
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            typed_equal(a, b) for a, b in zip(actual, expected)
        )
    return actual == expected


def match(obs, params):
    if "event" in params and not any(
        e["kind"] == params["event"] for e in obs["events"]
    ):
        return False
    if "screen" in params and obs["screen"] != params["screen"]:
        return False
    if "path" in params:
        try:
            if not typed_equal(property_at(obs, params["path"]), params["equals"]):
                return False
        except Error:
            return False
    if "target" not in params:
        return True
    nodes = select(obs, params["target"], True, include_hidden=True)
    if params.get("gone"):
        return not any(n["visible"] for n in nodes)
    mode = params.get("presence", "visible")
    if mode == "removed":
        return not nodes
    fields = params.get("is", {})
    for n in nodes:
        if mode == "visible" and not n["visible"]:
            continue
        if mode == "hidden" and n["visible"]:
            continue
        if mode == "actionable" and not n["actionable"]:
            continue
        if not fields.keys() <= n.keys():
            continue
        equal = all(typed_equal(n[k], v) for k, v in fields.items())
        if equal != (mode == "mismatch"):
            return True
    return False


def condition_failure(obs, params, consecutive, settle):
    """Explain the last sample without issuing another input or observation."""
    expected = {
        k: params[k]
        for k in (
            "screen",
            "path",
            "equals",
            "event",
            "since",
            "target",
            "is",
            "presence",
            "gone",
        )
        if k in params
    }
    expected["stable_ticks"] = params.get("stable_ticks", 1)
    last = {**small(obs), "stable_ticks": consecutive}
    if settle:
        expected["unchanged_revision"] = True
        last["revision"] = obs["revision"]
    if "event" in params:
        last["cursor"] = obs["event_count"]
        last["recent_events"] = [row["kind"] for row in obs["events"][-8:]]
    if "target" in params:
        nodes = select(obs, params["target"], True, include_hidden=True)
        if not params.get("gone"):
            expected.setdefault("presence", "visible")
        last["matches"] = len(nodes)
        last["candidates"] = [
            {**node, "blockers": layout(obs, node)["blockers"]} for node in nodes[:4]
        ]
        last["presence"] = (
            "absent"
            if not nodes
            else "visible"
            if any(n["visible"] for n in nodes)
            else "hidden"
        )
        if not nodes and isinstance(params["target"], str):
            import difflib

            last["similar_keys"] = difflib.get_close_matches(
                params["target"], [n["key"] for n in obs["nodes"] if n["key"]]
            )
    if "path" in params:
        try:
            last["value"] = property_at(obs, params["path"])
        except Error:
            last["unavailable"] = True
    # Expected login text is caller-supplied and may contain credentials.
    if (
        obs["screen"] == "login"
        or params.get("screen") == "login"
        or any(
            n["key"] in ("login.username", "login.password")
            for n in last.get("candidates", [])
        )
    ):
        for field in ("is", "target"):
            if isinstance(expected.get(field), dict):
                expected[field] = {
                    k: ("[redacted]" if k in ("value", "text", "name") else v)
                    for k, v in expected[field].items()
                }
        if "equals" in expected and not isinstance(
            expected["equals"], (bool, int, float, type(None))
        ):
            expected["equals"] = "[redacted]"
    return {"expected": expected, "last": last}


def wait(c, params, once=False, settle=False):
    if not settle:
        validate_condition(params)
    required = params.get("stable_ticks", 1)
    if once and required != 1:
        raise Error("INVALID_CONDITION")
    until = time.monotonic() + min(120, float(params.get("timeout", 5)))
    obs = previous = last_tick = None
    consecutive = 0
    for index in range(6000):
        obs = c.request(
            "observe"
            if obs is None or not obs["paused"] or obs["read_only"]
            else "step",
            tree=settle or "target" in params,
            events="event" in params,
            since=params.get("since", 0),
        )
        ready = obs["revision"] == previous if settle else match(obs, params)
        if not ready:
            consecutive = 0
        elif obs["tick"] != last_tick:
            consecutive += 1
        if ready and consecutive >= required:
            return {**small(obs), "attempts": index + 1, "stable_ticks": consecutive}
        last_tick = obs["tick"]
        previous = obs["revision"]
        if once or time.monotonic() >= until or index == 5999:
            raise Error(
                "ASSERTION" if once else "STEP_LIMIT" if index == 5999 else "TIMEOUT",
                attempts=index + 1,
                **condition_failure(obs, params, consecutive, settle),
            )


def pointer(c, op, p):
    target = p["target"]
    button = p.get("button", "down" if op == "scroll" else "left")
    if button not in (("up", "down") if op == "scroll" else ("left", "right")):
        raise Error("INVALID_BUTTON")
    if p.get("space", "viewport") != "viewport":
        raise Error("INVALID_COORDINATE_SPACE")
    req = {"button": button, "count": p.get("count", 1)}
    if isinstance(target, dict) and "entity" in target:
        if op not in (
            "click",
            "dblclick",
            "rightclick",
            "hover",
            "mousedown",
            "mouseup",
        ):
            raise Error("INVALID_ENTITY_ACTION")
        entity = next(
            (e for e in execute(c, "world", {}) if e["serial"] == target["entity"]),
            None,
        )
        if not entity or not entity["serial"] or not entity.get("screen"):
            raise Error("NOT_VISIBLE")
        x, y = entity["screen"]
        req.update(
            entity=entity["serial"],
            x=x,
            y=y - (38 if entity["mobile"] else 16),
            screen="in-game",
        )
    elif isinstance(target, list):
        if len(target) != 2 or not all(
            type(v) is int and -(2**31) <= v < 2**31 for v in target
        ):
            raise Error("INVALID_COORDINATES")
        if op in ("fill", "clear", "activate", "check", "uncheck", "focus"):
            raise Error("NEED_ELEMENT")
        req["x"], req["y"] = target
    else:
        obs = c.request()
        n = select(obs, target)
        req.update(
            target=n["id"],
            screen=obs["screen"],
            generation=obs["generation"],
            view_epoch=obs["view_epoch"],
            content_version=n["content_version"],
        )
        if op != "activate" and not n["actionable"]:
            raise Error(
                "NOT_ACTIONABLE",
                target=n["ref"],
                reason=n["reason"],
                blockers=layout(obs, n)["blockers"],
            )
        if op in ("check", "uncheck"):
            if n["role"] not in ("checkbox", "radio"):
                raise Error("NOT_CHECKABLE")
            if n["checked"] == (op == "check"):
                return small(obs)
        if op == "focus" and n["role"] not in ("password", "textbox"):
            raise Error("NOT_EDITABLE")
        if op in ("fill", "clear"):
            if n["role"] not in ("password", "textbox"):
                raise Error("NOT_EDITABLE")
            req["text"] = "" if op == "clear" else p["text"]
    action = {
        "check": "click",
        "uncheck": "click",
        "clear": "fill",
        "focus": "click",
    }.get(op, op)
    out = c.request(action, **req)
    if op in ("check", "uncheck") and select(out, target)["checked"] != (op == "check"):
        raise Error("VALUE_UNCHANGED")
    result = small(out)
    if op == "activate":
        result["input_mode"] = "direct"
    if op in ("focus", "fill", "clear"):
        if out["keyboard_owner"] != n["ref"]:
            raise Error("FOCUS_FAILED", owner=out["keyboard_owner"], applied=True)
        result["keyboard_owner"] = out["keyboard_owner"]
        if op == "clear":
            field = select(out, n["ref"])
            if not n["key"].startswith("login.") and field.get("value") != "":
                raise Error("CLEAR_FAILED", applied=True)
            result["cleared"] = True
    if op == "hover":
        result.update(hover_owner=out["hover_owner"], tooltip=out["tooltip"])
    return result


def validate_point(obs, xy):
    if not isinstance(xy, list) or len(xy) != 2 or any(type(v) is not int for v in xy):
        raise Error("INVALID_COORDINATES")
    if not (0 <= xy[0] < obs["width"] and 0 <= xy[1] < obs["height"]):
        raise Error("OUT_OF_BOUNDS")
    return xy


def drag(c, p, move_window=False):
    before = c.request()
    if before["left_down"] or before["right_down"] or before["held_item"]:
        raise Error("INPUT_BUSY", applied=False)
    if p.get("button", "left") != "left" or p.get("space", "viewport") != "viewport":
        raise Error("INVALID_DRAG", applied=False)
    source, destination = p["target"], p["to"]
    item = window = None
    if move_window:
        window = select(before, source)
        if window["role"] != "window" or not window["movable"]:
            raise Error("NOT_MOVABLE")
        handles = [
            n
            for n in before["nodes"]
            if n["owner"] == window["id"]
            and "drag" in n["actions"]
            and n["role"] in ("image", "window")
        ]
        if not handles:
            raise Error("NO_DRAG_HANDLE")
        handle = max(handles, key=lambda n: n["w"] * n["h"])
        source = handle["ref"]
        x, y = validate_point(before, destination)
        destination = [handle["px"] + x - window["x"], handle["py"] + y - window["y"]]
    if isinstance(destination, list):
        end = validate_point(before, destination)
    else:
        node = select(before, destination)
        if not node["actionable"]:
            raise Error("NOT_ACTIONABLE", target=node["ref"], reason=node["reason"])
        end = [node["px"], node["py"]]
    if isinstance(source, list):
        start = validate_point(before, source)
    else:
        node = select(before, source)
        if not node["actionable"]:
            raise Error("NOT_ACTIONABLE", target=node["ref"], reason=node["reason"])
        if "drag" not in node["actions"]:
            raise Error("NOT_DRAGGABLE", target=node["ref"], applied=False)
        source = node["ref"]
        start = [node["px"], node["py"]]
        if node["role"] == "item":
            item = node["local"]
    distance = max(abs(start[i] - end[i]) for i in (0, 1))
    if not distance or (item and distance <= 5):
        raise Error("DRAG_TOO_SHORT", applied=False)
    pointer(c, "mousedown", {"target": source})
    try:
        pointer(c, "hover", {"target": destination})
        mid = c.request(tree=False)
        if item and (not mid["held_item"] or mid["held_item"]["serial"] != item):
            raise Error("PICKUP_FAILED", applied=True)
        if mid["held_item"] and mid["drop_target"] is None:
            raise Error("INVALID_DROP", held_item=mid["held_item"], applied=True)
        if window and mid["dragging"] != window["id"]:
            raise Error("MOVE_FAILED", applied=True)
    except Exception:
        # Do not send an up over a different control after a failed move.
        c.request("release", tree=False)
        raise
    try:
        pointer(c, "mouseup", {"target": destination})
    except Error as exc:
        if exc.data["code"] in (
            "NOT_FOUND",
            "NOT_ACTIONABLE",
            "AMBIGUOUS",
            "STALE_REF",
            "BLOCKED",
        ):
            c.request("release", tree=False)
        raise
    after = c.request(tree=bool(window))
    if after["held_item"]:
        raise Error("DROP_FAILED", held_item=after["held_item"], applied=True)
    result = {
        **small(after),
        "from": start,
        "to": end,
        "held_item": mid["held_item"],
        "drop_target": mid["drop_target"],
    }
    if window:
        moved = select(after, window["ref"])
        if [moved["x"], moved["y"]] != p["to"]:
            raise Error("MOVE_FAILED", actual=[moved["x"], moved["y"]], applied=True)
        result["window"] = {k: moved[k] for k in ("key", "ref", "x", "y", "w", "h")}
    return result


def capture(c, p, *, diagnostics=False):
    from PIL import ImageDraw

    layer = p.get("layer", "full")
    if layer not in ("full", "ui", "world"):
        raise Error("INVALID_LAYER")
    o = (
        c.request(layer=layer, entities=True, events=True, fresh=True)
        if diagnostics
        else c.request(layer=layer)
    )
    image = o.pop("_image")
    if p.get("cursor"):
        draw = ImageDraw.Draw(image)
        x, y = o["pointer_x"], o["pointer_y"]
        color = "#ff6961" if o["target_cursor"] is not None else "#00f8cd"
        draw.line((x - 7, y, x + 7, y), fill=color, width=2)
        draw.line((x, y - 7, x, y + 7), fill=color, width=2)
        if o["pointer_down"]:
            draw.ellipse((x - 10, y - 10, x + 10, y + 10), outline=color, width=2)
    if p.get("annotate"):
        draw = ImageDraw.Draw(image)
        for n in o["nodes"]:
            if not n["actionable"] or n["role"] == "image":
                continue
            x, y, right, bottom = n["clip"]
            draw.rectangle((x, y, right - 1, bottom - 1), outline="#15e3cb")
            draw.text(
                (x, max(0, y - 12)),
                f"e{n['id']}",
                fill="white",
                stroke_width=2,
                stroke_fill="black",
            )
    origin = (0, 0)
    viewport = image.size
    box = p.get("region")
    if "target" in p:
        n = select(o, p["target"])
        left, top, right, bottom = n["clip"]
        box = [left, top, right - left, bottom - top]
    if box is not None:
        if (
            not isinstance(box, (tuple, list))
            or len(box) != 4
            or any(type(v) is not int for v in box)
        ):
            raise Error("INVALID_CROP")
        x, y, w, h = box
        origin = (max(0, x), max(0, y))
        if (
            w <= 0
            or h <= 0
            or x >= image.width
            or y >= image.height
            or x + w <= 0
            or y + h <= 0
        ):
            raise Error("INVALID_CROP")
        image = image.crop(
            (max(0, x), max(0, y), min(image.width, x + w), min(image.height, y + h))
        )
    source_size = image.size
    scale = p.get("scale", 1)
    if not 0 < scale <= 4:
        raise Error("INVALID_SCALE")
    if scale != 1:
        size = tuple(max(1, round(v * scale)) for v in image.size)
        if size[0] * size[1] > 4096 * 4096:
            raise Error("PIXEL_LIMIT")
        image = image.resize(size)
    path = Path(
        p.get("output") or c.path / ("capture.rgba" if p.get("raw") else "capture.png")
    )
    pixels = image.tobytes()
    checksum = hashlib.sha256(pixels).hexdigest()
    info = {
        "size": image.size,
        "viewport": viewport,
        "origin": origin,
        "scale": (image.width / source_size[0], image.height / source_size[1]),
        "backend": o["backend"],
        "layer": layer,
        "sha256": checksum,
        "format": "RGBA8" if p.get("raw") else "PNG",
        "unchanged": p.get("if_changed") == checksum,
    }
    if p.get("raw"):
        info["stride"] = image.width * 4
    if not info["unchanged"]:
        if p.get("raw"):
            path.write_bytes(pixels)
        else:
            image.save(path, format="PNG", compress_level=1)
        info["image"] = str(path.absolute())
    if p.get("observe"):
        remember_ui(c, o)
    return (
        {**snapshot(o, p.get("full", False)), **info}
        if p.get("observe")
        else {**small(o), **info}
    )


def failure_evidence(c):
    # One fresh observation keeps pixels, tree, world and the event cursor together.
    data = capture(
        c,
        {"observe": True, "full": True, "output": c.path / "failure.png"},
        diagnostics=True,
    )
    events = data["events"][-64:]
    data["events"] = {
        "v": 1,
        "generation": data["generation"],
        "cursor": data["event_count"],
        "dropped": max(0, data["event_count"] - 512),
        "events": events,
    }
    data["requests"] = execute(c, "logs", {"last": 32})
    path = c.path / "failure.json"
    atomic(path, data)
    return str(path)


def validate_comparison(masks, threshold, allow_pixels):
    if type(threshold) is not int or not 0 <= threshold <= 255:
        raise Error("INVALID_THRESHOLD")
    if type(allow_pixels) is not int or allow_pixels < 0:
        raise Error("INVALID_PIXEL_BUDGET")
    if not isinstance(masks, (list, tuple)) or len(masks) > 256:
        raise Error("INVALID_MASK")
    for rect in masks:
        if (
            not isinstance(rect, (list, tuple))
            or len(rect) != 4
            or any(type(i) is not int for i in rect)
            or min(rect[:2]) < 0
            or min(rect[2:]) <= 0
        ):
            raise Error("INVALID_MASK")


def compare(first, second, destination, *, masks=(), threshold=0, allow_pixels=0):
    from PIL import Image, ImageChops, ImageDraw

    validate_comparison(masks, threshold, allow_pixels)
    if Path(destination).resolve() in (Path(first).resolve(), Path(second).resolve()):
        raise Error("WOULD_OVERWRITE_INPUT")

    with Image.open(first) as a, Image.open(second) as b:
        if a.size != b.size:
            raise Error("DIMENSION_MISMATCH", sizes=[a.size, b.size])
        bands = ImageChops.difference(a.convert("RGBA"), b.convert("RGBA")).split()
        diff = ImageChops.lighter(
            ImageChops.lighter(*bands[:2]), ImageChops.lighter(*bands[2:])
        )
        if masks:
            ignored = Image.new("1", a.size)
            draw = ImageDraw.Draw(ignored)
            for x, y, w, h in masks:
                if x + w > a.width or y + h > a.height:
                    raise Error("MASK_OUT_OF_BOUNDS", rect=[x, y, w, h], size=a.size)
                draw.rectangle((x, y, x + w - 1, y + h - 1), fill=1)
            if ignored.getextrema() == (1, 1):
                raise Error("EMPTY_COMPARISON")
            diff.paste(0, mask=ignored)
        if threshold:
            diff = diff.point(lambda value: value if value > threshold else 0)
        changed = diff.width * diff.height - diff.histogram()[0]
        diff.save(destination)
        return {
            "passed": changed <= allow_pixels,
            "threshold": threshold,
            "allow_pixels": allow_pixels,
            "changed": changed,
            "bounds": diff.getbbox(),
            "maximum": diff.getextrema()[1],
            "difference": str(destination),
        }


def batch_steps(p):
    steps = p.get("steps")
    if (
        not isinstance(steps, list)
        or not 1 <= len(steps) <= 100
        or any(
            not isinstance(s, dict)
            or s.get("method") not in COMMANDS
            or s["method"] == "batch"
            or not isinstance(s.get("params", {}), dict)
            or "after" in s.get("params", {})
            for s in steps
        )
    ):
        raise Error("INVALID_BATCH")
    return steps


def layout(obs, node):
    """Explain the native hit-test result without performing another read."""
    nodes = {n["id"]: n for n in obs["nodes"]}
    path = [node]
    while path[-1]["parent"] in nodes:
        path.append(nodes[path[-1]["parent"]])
    path.reverse()
    viewport = [0, 0, obs["width"], obs["height"]]
    canvas = path[0]
    login = obs["screen"] != "in-game"
    scale = [canvas["w"] / 640, canvas["h"] / 480] if login else [1, 1]
    origin = [canvas["x"], canvas["y"]] if login else [0, 0]
    chain = []
    blockers = []
    rect = [node["x"], node["y"], node["x"] + node["w"], node["y"] + node["h"]]

    def intersect(bounds, owner):
        nonlocal rect
        clipped = [
            max(rect[0], bounds[0]),
            max(rect[1], bounds[1]),
            min(rect[2], bounds[2]),
            min(rect[3], bounds[3]),
        ]
        if clipped[0] >= clipped[2] or clipped[1] >= clipped[3]:
            clipped = [0, 0, 0, 0]
        if clipped != rect:
            chain.append({"by": owner, "before": rect, "after": clipped})
            rect = clipped

    intersect(viewport, "viewport")
    ancestry = []
    for index, n in enumerate(path):
        if index or login:
            intersect([n["x"], n["y"], n["x"] + n["w"], n["y"] + n["h"]], n["ref"])
        ancestry.append(
            {
                "ref": n["ref"],
                "key": n["key"],
                "layer": n["layer"],
                "order": n["order"],
                "page": n["page"],
                "active_page": n["active"],
                "local": [n["local_x"], n["local_y"], n["local_w"], n["local_h"]],
                "offset": [n["offset_x"], n["offset_y"]],
                "screen": [n["x"], n["y"], n["w"], n["h"]],
            }
        )
        for reason, blocked in (
            ("hidden", not n["own_visible"]),
            ("disabled", not n["own_enabled"]),
            ("transparent", n["alpha"] <= 0),
            (
                "inactive_page",
                index > 1 and n["page"] not in (0, path[index - 1]["active"]),
            ),
        ):
            if blocked:
                blockers.append({"kind": reason, "ref": n["ref"]})
    if not node["mouse"]:
        blockers.append({"kind": "no_mouse"})
    if obs["read_only"]:
        blockers.append({"kind": "read_only"})
    if not any(node["clip"]):
        blockers.append(
            {"kind": "clipped", "by": chain[-1]["by"] if chain else node["ref"]}
        )
    if len(path) > 1 and not path[1]["modal"]:
        for n in nodes.values():
            if n["parent"] == canvas["id"] and n["modal"]:
                blockers.append({"kind": "modal", "ref": n["ref"]})
    hit = nodes.get(node["hit"])
    if not node["actionable"] and hit and hit != node:
        kind = "sibling" if hit["parent"] == node["parent"] else "overlap"
        blockers.append({"kind": kind, "ref": hit["ref"], "key": hit["key"]})
    if not node["actionable"] and not blockers:
        blockers.append({"kind": "no_sample_hit"})
    return {
        "origin": origin,
        "scale": scale,
        "ancestry": ancestry,
        "clip_chain": chain,
        "blockers": blockers,
        "point": [node["px"], node["py"]] if node["actionable"] else None,
        "hit_ref": hit["ref"] if hit else None,
    }


# Minimum input surface for a reachable control of each interactive role.
ROLE_ACTIONS = {
    "button": {"click"},
    "link": {"click"},
    "row": {"click"},
    "tab": {"click"},
    "option": {"click"},
    "checkbox": {"check", "uncheck"},
    "radio": {"check"},
    "combobox": {"click"},
    "list": {"scroll"},
    "scrollbar": {"scroll", "drag"},
    "slider": {"set"},
    "item": {"drag"},
    "textbox": {"focus", "fill", "clear"},
    "password": {"focus", "fill", "clear"},
}


def audit(obs):
    keys = Counter(n["key"] for n in obs["nodes"] if n["actionable"])
    for n in obs["nodes"]:
        issues = []
        if n["local_w"] <= 0 or n["local_h"] <= 0:
            issues.append("empty bounds")
        if n["alpha"] <= 0:
            issues.append("transparent")
        if (
            n["x"] >= obs["width"]
            or n["y"] >= obs["height"]
            or n["x"] + n["w"] <= 0
            or n["y"] + n["h"] <= 0
        ):
            issues.append("off screen")
        if n["actionable"]:
            if not n["key"]:
                issues.append("missing key")
            elif keys[n["key"]] > 1:
                issues.append("duplicate key")
        if n["role"] == "unknown":
            issues.append("unmapped kind")
        required = ROLE_ACTIONS.get(n["role"], set())
        extra = {}
        if n["visible"] and (n["mouse"] or required):
            if not n["name"].strip() or n.get("name_fallback"):
                issues.append("missing name")
            if not obs["read_only"] and n["enabled"]:
                if not n["actionable"]:
                    issues.append(n["reason"])
                    extra["blockers"] = layout(obs, n)["blockers"]
                else:
                    missing = sorted(required.difference(n["actions"]))
                    if missing:
                        issues.append("unsupported actions")
                        extra["missing_actions"] = missing
        for issue in issues:
            yield {
                "ref": n["ref"],
                "key": n["key"],
                "name": n["name"],
                "source": n["source"],
                "kind": n["kind"],
                "role": n["role"],
                "issue": issue,
                **extra,
            }


def execute(c, op, p):
    if op not in COMMANDS:
        raise Error("UNKNOWN_METHOD", methods=COMMANDS)
    if op == "capabilities":
        return {
            "version": 1,
            "methods": COMMANDS,
            "backend": c.request(tree=False)["backend"],
            "mode": "window" if c.info["window"] else "headless",
            "connection": "offline" if c.info["offline"] else "live",
            "protocols": {"jsonl": 1, "mcp": "2025-06-18"},
            "request_bytes": 300000,
            "event_limit": 512,
            "wait_seconds": 120,
            "viewport_range": [64, 4096],
            "capture_pixel_limit": 4096 * 4096,
            "in_flight": 1,
            "session": c.info,
            "step_limit": 6000,
            "batch_limit": 100,
            "layers": ["full", "ui", "world"],
            "offline_only": [
                "fixture",
                "reset",
                "resize",
                "preview",
                "step",
                "pause",
                "resume",
                "advance",
            ],
        }
    if op == "batch":
        steps = batch_steps(p)
        results = []
        for step in steps:
            try:
                results.append(execute(c, step["method"], step.get("params", {})))
            except (Error, KeyError, TypeError, ValueError, IndexError, OSError) as e:
                cause = (
                    e.data
                    if isinstance(e, Error)
                    else {"code": "STEP_ERROR", "kind": type(e).__name__}
                )
                raise Error(
                    "STEP_FAILED", index=len(results), completed=results, cause=cause
                ) from e
        return results
    if op == "fixture":
        return snapshot(fixture(c, p["name"]))
    if op == "preview":
        if not c.info["offline"]:
            raise Error("OFFLINE_ONLY")
        return snapshot(
            c.request("feed", packet=list(gump(p["layout"], p.get("lines", []))))
        )
    if op == "credentials":
        # The caller's environment supplies the values. Never echo them.
        user, password = os.environ["BLOODUO_USERNAME"], os.environ["BLOODUO_PASSWORD"]
        pointer(c, "fill", {"target": "login.username", "text": user})
        return pointer(c, "fill", {"target": "login.password", "text": password})
    if op in POINTER:
        return pointer(c, op, p)
    if op == "resize":
        return small(c.request("resize", x=p["width"], y=p["height"]))
    if op == "set":
        obs = c.request()
        n = select(obs, p["target"])
        value = p["value"]
        if (
            n["role"] != "slider"
            or not n["actionable"]
            or type(value) is not int
            or not n["min_value"] <= value <= n["max_value"]
        ):
            raise Error("INVALID_SLIDER", applied=False)
        out = c.request(
            "set",
            target=n["id"],
            screen=obs["screen"],
            generation=obs["generation"],
            view_epoch=obs["view_epoch"],
            content_version=n["content_version"],
            value=value,
        )
        actual = select(out, n["ref"])
        return {**actual, "requested_value": value, "applied_value": actual["scroll"]}
    if op in ("drag", "move"):
        return drag(c, p, move_window=op == "move")
    if op in ("keydown", "keyup", "press"):
        mods = 0
        *prefix, key = p["key"].lower().split("+")
        for modifier in prefix:
            mods |= MODS[modifier]
        return small(
            c.request(
                op, key=ord(key.upper()) if len(key) == 1 else KEYS[key], mods=mods
            )
        )
    if op == "type":
        return small(c.request(op, text=p["text"]))
    if op == "fingerprint":
        from scenario import state_stamp

        return state_stamp(c.request(entities=True))
    if op == "advance":
        ms = p["ms"]
        if type(ms) is not int or ms < 0:
            raise Error("INVALID_DURATION", applied=False)
        before = c.request(tree=False)
        if not before["offline"]:
            raise Error("OFFLINE_ONLY", applied=False)
        fps = before["fps"]
        # ses_tick adds the integer part of the per-frame duration to now_ms.
        tick_ms = 1000 // max(fps, 1)
        if not tick_ms:
            raise Error("CLOCK_STALLED", applied=False)
        ticks = (ms + tick_ms - 1) // tick_ms
        if ticks > 6000:
            raise Error("STEP_LIMIT", applied=False)
        after = c.request("step", count=ticks, tree=False) if ticks else before
        return {
            **small(after),
            "requested_ms": ms,
            "fps": fps,
            "tick_ms": tick_ms,
            "ticks": ticks,
            "elapsed_ms": after["now_ms"] - before["now_ms"],
        }
    if op in ("pause", "resume", "stop", "step", "reset", "release"):
        return small(c.request(op, count=p.get("count", 1), tree=False))
    if op in ("expect", "wait", "settle"):
        return wait(c, p, once=op == "expect", settle=op == "settle")
    if op in ("screenshot", "observe"):
        return capture(c, {**p, "observe": op == "observe"})
    if op == "pixel":
        obs = c.request("pick", layer="full", x=p["x"], y=p["y"])
        image = obs.pop("_image")
        if not (0 <= p["x"] < image.width and 0 <= p["y"] < image.height):
            raise Error("OUT_OF_BOUNDS")
        return {
            "rgba": image.getpixel((p["x"], p["y"])),
            "hit": obs["hit"],
            "world": obs["pick"],
            "frame": obs["frame"],
        }
    if op == "events":
        since = p.get("since", 0)
        obs = c.request(events=True, tree=False, since=since)
        if (
            p.get("generation", obs["generation"]) != obs["generation"]
            or since > obs["event_count"]
        ):
            raise Error("STALE_CURSOR", generation=obs["generation"])
        events = obs["events"]
        return {
            "v": 1,
            "generation": obs["generation"],
            "cursor": obs["event_count"],
            "dropped": max(0, obs["event_count"] - 512 - since),
            "events": events[-min(512, max(1, p.get("last", 512))) :],
        }
    if op == "logs":
        return load(c.path / "events.json")[-min(512, max(1, p.get("last", 20))) :]
    if op == "benchmark":
        times = []
        for _ in range(min(500, max(1, p.get("count", 30)))):
            start = time.monotonic()
            c.request(tree=p.get("tree", True), fresh=True)
            times.append(round((time.monotonic() - start) * 1000, 3))
        times.sort()
        return {
            "samples": len(times),
            "median_ms": times[len(times) // 2],
            "p95_ms": times[math.ceil(len(times) * 0.95) - 1],
            "max_ms": times[-1],
        }
    if op == "pick":
        o = c.request("pick", x=p["x"], y=p["y"])
        return {
            "ui": next((n for n in o["nodes"] if n["id"] == o["hit"]), None),
            "world": o["pick"],
        }
    o = c.request(
        tree=op not in ("state", "status", "perf", "inventory", "world"),
        entities=op in ("inventory", "world", "diff"),
        properties=op == "inventory",
    )
    if op == "snapshot":
        remember_ui(c, o)
        return snapshot(o, p.get("full", False), p.get("actionable", False))
    if op == "status":
        return small(o)
    if op == "state":
        return property_at(o, p["path"]) if p.get("path") else o
    if op == "perf":
        return {
            k: o[k]
            for k in (
                "draws",
                "sprites",
                "fallbacks",
                "clipped",
                "glyphs",
                "texture_hits",
                "texture_misses",
                "cache_entries",
                "cache_hits",
                "cache_misses",
                "art_decoded",
                "textures_created",
                "atlas_pages",
                "assets",
                "fps",
                "land",
                "statics",
                "mobiles",
                "culled",
                "elapsed_ns",
                "sounds",
                "music",
                "voices",
            )
        }
    if op == "gumps":
        keys = (
            "key",
            "ref",
            "gump_type",
            "serial",
            "local",
            "server",
            "active",
            "x",
            "y",
            "w",
            "h",
            "layer",
            "order",
            "modal",
            "movable",
        )
        return [
            {k: n[k] for k in keys}
            for n in o["nodes"]
            if n["role"] == "window" and n["visible"]
        ]
    if op == "world":
        for k in ("range", "offset", "limit", "graphic", "container"):
            if k in p and (type(p[k]) is not int or p[k] < 0):
                raise Error("INVALID_FILTER", field=k)
        if (
            p.get("kind") not in (None, "mobile", "item")
            or not 1 <= p.get("limit", 1) <= 512
        ):
            raise Error("INVALID_FILTER")
        rows = []
        for e in o["entities"]:
            placed = e["mobile"] or e["container"] in (0, 0xFFFFFFFF)
            if "kind" in p and e["mobile"] != (p["kind"] == "mobile"):
                continue
            if any(k in p and e[k] != p[k] for k in ("container", "graphic")):
                continue
            if "range" in p and (not placed or e["distance"] > p["range"]):
                continue
            if not placed:
                e["distance"] = None
            elif o["player"]:
                player = o["player"]
                dx, dy = e["x"] - player["x"], e["y"] - player["y"]
                e["screen"] = [
                    o["width"] // 2 + 22 * (dx - dy),
                    o["height"] // 2 + 22 * (dx + dy) - 4 * (e["z"] - player["z"]),
                ]
            rows.append(e)
        rows.sort(key=lambda e: e["serial"])
        if "offset" not in p and "limit" not in p:
            return rows
        start = p.get("offset", 0)
        end = start + p.get("limit", 100)
        return {
            "entities": rows[start:end],
            "total": len(rows),
            "next": end if end < len(rows) else None,
        }
    if op == "inventory":
        parent = p.get("container", o["player"]["serial"] if o["player"] else None)
        if parent is None:
            return []
        if type(parent) is not int or not 0 < parent < 0xFFFFFFFF:
            raise Error("INVALID_CONTAINER")
        children = {}
        for e in o["entities"]:
            if not e["mobile"]:
                children.setdefault(e["container"], []).append(e)
        result = []
        stack = [(parent, result)]
        seen = {parent}
        while stack:
            serial, output = stack.pop()
            for entry in children.get(serial, []):
                if entry["serial"] in seen:
                    continue
                seen.add(entry["serial"])
                node = dict(entry, distance=None, children=[])
                output.append(node)
                stack.append((entry["serial"], node["children"]))
        return result
    if op == "audit":
        return list(audit(o))
    if op == "diff":
        if "revision" in p:
            return ui_diff(c, o, p["revision"])
        path = c.path / "previous.json"
        old = load(path) if path.exists() else {}
        current = {n["ref"]: n for n in o["nodes"] if n["visible"]}
        current.update(screen=o["screen"], player=o["player"], entities=o["entities"])
        atomic(path, current)
        return {
            "changed": {
                k: v for k, v in current.items() if k not in old or old[k] != v
            },
            "removed": sorted(old.keys() - current.keys()),
        }
    if op == "find":
        return select(o, p["target"], True)
    node = select(o, p["target"], include_hidden=True)
    specs = {
        "drag": {
            "to": {
                "required": True,
                "description": "Viewport point or reachable control",
            }
        },
        "fill": {"text": {"type": "string", "required": True, "max_bytes": 4096}},
        "set": {
            "value": {"type": "integer", "required": True, "minimum": 0, "maximum": 100}
        },
        "scroll": {
            "button": {"enum": ["up", "down"], "default": "down"},
            "count": {"type": "integer", "minimum": 1, "maximum": 100, "default": 1},
        },
        "mousedown": {"button": {"enum": ["left", "right"], "default": "left"}},
        "mouseup": {"button": {"enum": ["left", "right"], "default": "left"}},
    }
    return {
        **node,
        "layout": layout(o, node),
        "parameters": {action: specs.get(action, {}) for action in node["actions"]},
    }
