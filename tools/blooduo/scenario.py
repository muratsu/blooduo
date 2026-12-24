"""Isolated scenario playback and first-divergence reporting."""

import time
from pathlib import Path

from client import Client, Error, atomic, digest, launch
from commands import failure_evidence, compare, execute
from scenario_validation import read_scenario


def fingerprint(o):
    # Exclude volatile process references and frame presentation counts.
    controls = [
        {k: v for k, v in n.items() if k != "ref"} for n in o["nodes"] if n["visible"]
    ]
    return digest([o["screen"], o["tick"], o["player"], o["entities"], controls])


def state_stamp(o, version=2):
    if version == 1:
        return {"state": fingerprint(o), "tick": o["tick"]}
    # Component digests localize divergence without copying game data into a tape.
    groups = {
        "clock": ("tick", "now_ms", "fps"),
        "view": ("screen", "width", "height", "map", "login_step"),
        "player": ("player",),
        "input": (
            "keys_down",
            "pointer_x",
            "pointer_y",
            "left_down",
            "right_down",
            "target_cursor",
            "dragging",
            "held_item",
            "drop_target",
        ),
        "network": ("pending", "received", "last_packet", "packets_in", "packets_out"),
    }
    parts = {name: digest({k: o[k] for k in fields}) for name, fields in groups.items()}
    parts["world"] = digest(sorted(o["entities"], key=lambda e: e["serial"]))
    parts["ui"] = digest(
        [
            {k: v for k, v in n.items() if k not in ("ref", "source", "actions")}
            for n in o["nodes"]
            if n["visible"]
        ]
    )
    return {"tick": o["tick"], "state": digest(parts), "components": parts}


def timing(previous, tick):
    order = (
        previous["order"] + 1 if previous and previous.get("start_tick") == tick else 0
    )
    return {"start_tick": tick, "order": order}


def verify(index, expected, actual):
    for key in ("start_tick", "order", "tick", "state"):
        if key in expected and expected[key] != actual[key]:
            components = expected.get("components", {})
            raise Error(
                "DIVERGED",
                index=index,
                tick=actual.get("tick", actual.get("start_tick")),
                field=key,
                expected=expected[key],
                actual=actual[key],
                changed=[
                    name
                    for name, value in components.items()
                    if name in actual.get("components", {})
                    and actual["components"][name] != value
                ],
            )


def replay_step(client, version, index, previous, step, params):
    before = client.request(tree=False)
    start = timing(previous, before["tick"])
    verify(index, {k: step[k] for k in start if k in step}, start)
    method = step["method"]
    # Original recordings advanced by nominal frame rate, before rounding
    # was aligned with the session's whole-millisecond clock.
    if (
        version == 1
        and method == "advance"
        and "state" in step
        and "start_tick" not in step
    ):
        result = execute(
            client, "step", {"count": (params["ms"] * before["fps"] + 999) // 1000}
        )
    else:
        result = execute(client, method, params)
    record = {
        "index": index,
        "method": method,
        **start,
        **state_stamp(client.request(entities=True), version),
    }
    if method == "activate":
        record["input_mode"] = result["input_mode"]
    return result, record


def run(file, **overrides):
    spec = read_scenario(file)
    options = {k: spec[k] for k in ("width", "height", "data_dir") if k in spec}
    info = launch({**options, **overrides})
    with Client(info["session"]) as c:
        directory = c.path
        report = {
            "scenario": file.name,
            "passed": False,
            "directory": str(directory),
            "steps": [],
        }
        start = time.monotonic()
        try:
            execute(c, "fixture", {"name": spec.get("fixture", "login")})
            legacy = "final" in spec or any("state" in step for step in spec["steps"])
            version = spec.get("fingerprint_version", 1 if legacy else 2)
            report["fingerprint_version"] = version
            previous = None
            for i, step in enumerate(spec["steps"]):
                method = step["method"]
                p = dict(step.get("params", {}))
                report["current_step"] = i
                if method in ("screenshot", "observe"):
                    p["output"] = str(directory / f"step-{i}.png")
                result, record = replay_step(c, version, i, previous, step, p)
                previous = record
                report["steps"].append(record)
                if "baseline" in step:
                    diff = compare(
                        Path(file).parent / step["baseline"],
                        result["image"],
                        directory / f"diff-{i}.png",
                        masks=step.get("masks", []),
                        threshold=step.get("threshold", 0),
                        allow_pixels=step.get("allow_pixels", 0),
                    )
                    record.update(diff)
                    if not diff["passed"]:
                        raise Error("VISUAL_DIFFERENCE", **diff)
                verify(i, step, record)
            if "final" in spec:
                final = c.request(entities=True)
                actual = state_stamp(final, version)["state"]
                if actual != spec["final"]:
                    raise Error(
                        "FINAL_STATE_MISMATCH",
                        expected=spec["final"],
                        actual=actual,
                        tick=final["tick"],
                    )
            report.pop("current_step", None)
            report["passed"] = True
        except Exception as exc:
            report["error"] = (
                exc.data if isinstance(exc, Error) else {"code": type(exc).__name__}
            )
            try:
                report["evidence"] = failure_evidence(c)
            except Exception as capture_error:
                report["capture_error"] = type(capture_error).__name__
            raise Error("SCENARIO_FAILED", **report) from exc
        finally:
            report["elapsed_ms"] = round((time.monotonic() - start) * 1000, 1)
            atomic(directory / "report.json", report)
            c.request("stop", tree=False)
        return report
