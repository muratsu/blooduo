"""Replayable checkpoints for explicit offline command recordings."""

import re

from client import Error, atomic, load, select

RECORDABLE = set(
    ["click", "rightclick", "dblclick", "hover", "focus", "check", "uncheck", "scroll", "mousedown", "mouseup", "activate", "press", "keydown", "keyup", "drag", "move", "set", "step", "advance"]
)


def stamp(client):
    from scenario import fingerprint

    return fingerprint(client.request(entities=True))


def checkpoint(client, method, p):
    from commands import execute

    if not client.info["offline"] or client.info["read_only"] or client.info["window"]:
        raise Error("NEED_WRITABLE_HEADLESS_FIXTURE")
    current = client.path / "tape.json"
    if method == "record":
        name = p.get("fixture", "login")
        client.request("reset")
        result = execute(client, "fixture", {"name": name})
        tape = {
            "version": 1,
            "fixture": name,
            "steps": [],
            "width": result["width"],
            "height": result["height"],
        }
        atomic(current, tape)
        return result
    key = p["name"]
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", key):
        raise Error("INVALID_CHECKPOINT")
    path = client.path / ("checkpoint-" + key + ".json")
    if method == "checkpoint":
        if not current.exists():
            raise Error("START_RECORDING_FIRST")
        if not path.exists() and len(list(client.path.glob("checkpoint-*.json"))) >= 32:
            raise Error("CHECKPOINT_LIMIT")
        tape = load(current)
        tape["final"] = stamp(client)
        atomic(path, tape)
        return {
            "steps": len(tape["steps"]),
            "scenario": str(path),
            "state": tape["final"],
        }
    tape = load(path)
    current.unlink(missing_ok=True)
    client.request("reset")
    execute(client, "fixture", {"name": tape["fixture"]})
    for i, step in enumerate(tape["steps"]):
        execute(client, step["method"], step["params"])
        actual = stamp(client)
        if actual != step["state"]:
            raise Error("DIVERGED", index=i, expected=step["state"], actual=actual)
    if stamp(client) != tape["final"]:
        raise Error("DIVERGED", index=len(tape["steps"]))
    atomic(current, tape)
    return execute(client, "snapshot", {})


def dispatch(client, method, p):
    from commands import execute

    if method in ("record", "checkpoint", "restore"):
        return checkpoint(client, method, p)
    current = client.path / "tape.json"
    if not current.exists() or method in (
        "stop",
        "status",
        "snapshot",
        "inspect",
        "why",
        "screenshot",
        "observe",
        "state",
        "events",
    ):
        return execute(client, method, p)
    if method == "reset":
        current.unlink()
        return execute(client, method, p)
    if method not in RECORDABLE:
        raise Error(
            "NOT_RECORDABLE",
            hint="Use reset to exit recording. Text and credentials are excluded.",
        )
    tape = load(current)
    if len(tape["steps"]) >= 1000:
        raise Error("RECORDING_LIMIT")
    clean = {
        k: v
        for k, v in p.items()
        if k in ("target", "to", "count", "button", "key", "value", "ms")
    }
    for field in ("target", "to"):
        if str(clean.get(field, "")).startswith("@"):
            n = select(client.request(), clean[field])
            if not n["key"]:
                raise Error("NEED_STABLE_SELECTOR")
            clean[field] = n["key"]
    if (
        method in ("press", "keydown", "keyup")
        and client.request(tree=False)["screen"] == "login"
    ):
        raise Error("SECRET_INPUT_EXCLUDED")
    result = execute(client, method, clean)
    step = {"method": method, "params": clean, "state": stamp(client)}
    if method == "activate":
        step["input_mode"] = result["input_mode"]
    tape["steps"].append(step)
    atomic(current, tape)
    return result
