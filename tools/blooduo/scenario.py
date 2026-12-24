"""Isolated scenario playback and first-divergence reporting."""

import time
from pathlib import Path

from client import Client, Error, atomic, digest, launch, load
from commands import COMMANDS, capture, compare, execute


def fingerprint(o):
    # Exclude volatile process references and frame presentation counts.
    controls = [
        {k: v for k, v in n.items() if k != "ref"} for n in o["nodes"] if n["visible"]
    ]
    return digest([o["screen"], o["tick"], o["player"], o["entities"], controls])


def run(file, **overrides):
    spec = load(file)
    if (
        spec.get("version") != 1
        or not isinstance(spec.get("steps"), list)
        or len(spec["steps"]) > 1000
    ):
        raise Error("INVALID_SCENARIO")
    for index, step in enumerate(spec["steps"]):
        if (
            not isinstance(step, dict)
            or step.get("method") not in COMMANDS
            or not isinstance(step.get("params", {}), dict)
        ):
            raise Error("INVALID_STEP", index=index)
        if step["method"] in (
            "credentials",
            "stop",
            "batch",
            "resume",
        ) or "output" in step.get("params", {}):
            raise Error("UNSUPPORTED_SCENARIO_STEP", index=index)
        if "baseline" in step and step["method"] not in ("screenshot", "observe"):
            raise Error("EXPECTED_SCREENSHOT", index=index)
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
            for i, step in enumerate(spec["steps"]):
                method = step["method"]
                p = dict(step.get("params", {}))
                report["current_step"] = i
                if method in ("screenshot", "observe"):
                    p["output"] = str(directory / f"step-{i}.png")
                result = execute(c, method, p)
                o = c.request(entities=True)
                record = {
                    "index": i,
                    "method": method,
                    "tick": o["tick"],
                    "state": fingerprint(o),
                }
                if method == "activate":
                    record["input_mode"] = result["input_mode"]
                report["steps"].append(record)
                if "baseline" in step:
                    diff = compare(
                        Path(file).parent / step["baseline"],
                        result["image"],
                        directory / f"diff-{i}.png",
                    )
                    record.update(diff)
                    if diff["changed"] > step.get("allow_pixels", 0):
                        raise Error("VISUAL_DIFFERENCE", **diff)
                if "state" in step and step["state"] != record["state"]:
                    raise Error(
                        "DIVERGED",
                        expected=step["state"],
                        actual=record["state"],
                        tick=o["tick"],
                    )
            if (
                "final" in spec
                and fingerprint(c.request(entities=True)) != spec["final"]
            ):
                raise Error("FINAL_STATE_MISMATCH")
            report.pop("current_step", None)
            report["passed"] = True
        except Exception as exc:
            report["error"] = (
                exc.data if isinstance(exc, Error) else {"code": type(exc).__name__}
            )
            try:
                evidence = capture(
                    c,
                    {
                        "observe": True,
                        "full": True,
                        "output": str(directory / "failure.png"),
                    },
                )
                evidence["events"] = execute(c, "events", {"last": 64})
                evidence["requests"] = execute(c, "logs", {"last": 32})
                atomic(directory / "failure.json", evidence)
            except Exception as capture_error:
                report["capture_error"] = type(capture_error).__name__
            raise Error("SCENARIO_FAILED", **report) from exc
        finally:
            report["elapsed_ms"] = round((time.monotonic() - start) * 1000, 1)
            atomic(directory / "report.json", report)
            c.request("stop", tree=False)
        return report
