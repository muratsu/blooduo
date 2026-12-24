"""Persistent JSONL and MCP stdio adapters. Also used by the private Unix socket."""

import base64
import json
import sys
import time
from pathlib import Path

from client import Client, Error, atomic
from commands import ACTIONS, READS, PRESENCE, batch_steps, execute, validate_condition

# Restrict agent requests to the attached instance. Paths and credentials
# are supplied by the user at launch, never by a tool argument.
METHODS = READS + ACTIONS + ["fixture", "settle", "capabilities", "batch", "benchmark"]
PROPERTIES = {
    "target": {
        "description": "Current ref, key, selector object or [x,y]",
        "oneOf": [
            {"type": "string"},
            {"type": "object"},
            {
                "type": "array",
                "items": {"type": "integer"},
                "minItems": 2,
                "maxItems": 2,
            },
        ],
    },
    "to": {"description": "Drag destination selector or [x,y]"},
    "ms": {"type": "integer", "minimum": 1},
    "width": {"type": "integer", "minimum": 64, "maximum": 4096},
    "height": {"type": "integer", "minimum": 64, "maximum": 4096},
    "value": {"type": "integer"},
    "cursor": {"type": "boolean"},
    "since": {"type": "integer", "minimum": 0},
    "event": {"type": "string"},
    "key": {"type": "string"},
    "button": {"enum": ["left", "right", "up", "down"]},
    "space": {"enum": ["viewport"]},
    "text": {"type": "string"},
    "screen": {"type": "string"},
    "path": {"type": "string"},
    "equals": {},
    "timeout": {"type": "number", "minimum": 0, "maximum": 120},
    "container": {"type": "integer", "minimum": 0},
    "kind": {"enum": ["item", "mobile"]},
    "graphic": {"type": "integer", "minimum": 0},
    "range": {"type": "integer", "minimum": 0},
    "offset": {"type": "integer", "minimum": 0},
    "limit": {"type": "integer", "minimum": 1, "maximum": 512},
    "count": {"type": "integer", "minimum": 1, "maximum": 6000},
    "layer": {"enum": ["full", "world", "ui"]},
    "scale": {"type": "number", "exclusiveMinimum": 0, "maximum": 4},
    "region": {
        "type": "array",
        "items": {"type": "integer"},
        "minItems": 4,
        "maxItems": 4,
    },
    "if_changed": {"type": "string"},
    "annotate": {"type": "boolean"},
    "full": {"type": "boolean"},
    "actionable": {"type": "boolean"},
    "revision": {"type": "string"},
    "generation": {"type": "integer", "minimum": 0},
    "gone": {"type": "boolean"},
    "presence": {"enum": PRESENCE},
    "is": {"type": "object"},
    "stable_ticks": {"type": "integer", "minimum": 1, "maximum": 6000},
    "name": {"type": "string"},
    "x": {"type": "integer"},
    "y": {"type": "integer"},
    "steps": {"type": "array", "maxItems": 100, "items": {"type": "object"}},
    "after": {
        "type": "object",
        "description": "Optional wait condition and observe flag",
    },
}
TOOLS = {
    "game_observe": (
        "snapshot",
        "Read the current UI. Set image=true for a matching frame.",
    ),
    "game_inspect": (
        "inspect",
        "Inspect one target including bounds, hit result and actions.",
    ),
    "game_screenshot": ("screenshot", "Capture a PNG of the viewport or one target."),
    "game_state": ("state", "Query a state path such as player.x or journal."),
    "game_wait": ("wait", "Wait for a screen, target or state path and equals."),
    "game_action": (
        None,
        "Run an attached game command. Use capabilities to discover commands.",
    ),
}


def allowed(method, p, depth=0):
    if (
        depth > 1
        or method not in METHODS
        or not isinstance(p, dict)
        or "output" in p
        or "raw" in p
    ):
        raise Error("UNSUPPORTED_REQUEST")
    if method in ("wait", "expect"):
        validate_condition(p)
    if method == "batch":
        if depth:
            raise Error("INVALID_BATCH")
        for step in batch_steps(p):
            allowed(step["method"], step.get("params", {}), depth + 1)
    if "after" in p:
        after = p["after"]
        if (
            not isinstance(after, dict)
            or after.keys() - {"wait", "image"}
            or not isinstance(after.get("image", False), bool)
            or method == "stop"
        ):
            raise Error("INVALID_AFTER")
        if "wait" in after:
            try:
                validate_condition(after["wait"])
            except Error as exc:
                raise Error("INVALID_AFTER") from exc


def call(session, method, params):
    from tape import dispatch

    try:
        allowed(method, params)
        client = Client(session)
    except Error as error:
        error.data.update(phase="validate", applied=False)
        raise
    with client:
        phase = "observe" if method in READS else "execute"
        applied = False
        try:
            result = dispatch(client, method, params)
            if method == "capabilities":
                result["methods"] = METHODS
                result["offline_only"] = [
                    m for m in result["offline_only"] if m in METHODS
                ]
            if "after" in params:
                applied = (
                    method in ACTIONS
                    or method == "fixture"
                    or (
                        method == "batch"
                        and any(
                            step["method"] in ACTIONS + ["fixture"]
                            for step in params["steps"]
                        )
                    )
                )
                after = params["after"]
                if "wait" in after:
                    phase = "wait"
                    execute(client, "wait", after["wait"])
                phase = "observe"
                result = execute(
                    client, "observe" if after.get("image") else "snapshot", {}
                )
            return result
        except Exception as exc:
            err = (
                exc
                if isinstance(exc, Error)
                else Error("REQUEST_FAILED", kind=type(exc).__name__)
            )
            if phase == "execute" and err.data["code"] in {
                "NOT_FOUND",
                "STALE_REF",
                "AMBIGUOUS",
                "NOT_ACTIONABLE",
                "BLOCKED",
            }:
                phase = "resolve"
            elif phase == "execute" and method in ACTIONS + ["batch", "fixture"]:
                applied = "unknown"
            err.data.setdefault("phase", phase)
            if phase == "wait" or applied is True:
                err.data["applied"] = applied
            else:
                err.data.setdefault("applied", applied)
            if err.data["code"] in {
                "NOT_ACTIONABLE",
                "BLOCKED",
                "ASSERTION",
                "TIMEOUT",
                "NOT_FOUND",
                "STALE_REF",
            }:
                try:
                    evidence = execute(
                        client,
                        "observe",
                        {"full": True, "output": str(client.path / "failure.png")},
                    )
                    evidence["events"] = execute(client, "events", {"last": 32})
                    atomic(client.path / "failure.json", evidence)
                    err.data["evidence"] = str(client.path / "failure.json")
                except Exception as unavailable:
                    err.data["capture_error"] = type(unavailable).__name__
            raise err


def rpc(session, req):
    method = req["method"]
    if method == "initialize":
        return {
            "protocolVersion": "2025-06-18",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "blooduo", "version": "1.0"},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        tools = []
        for name, (operation, description) in TOOLS.items():
            fields = dict(PROPERTIES, image={"type": "boolean"})
            if operation is None:
                fields["method"] = {"enum": METHODS}
            tools.append(
                {
                    "name": name,
                    "description": description,
                    "inputSchema": {
                        "type": "object",
                        "properties": fields,
                        "required": [] if operation else ["method"],
                    },
                }
            )
        return {"tools": tools}
    if method != "tools/call":
        raise Error("UNKNOWN_METHOD")
    params = req["params"]
    op = TOOLS[params["name"]][0]
    args = params.get("arguments", {})
    if op is None:
        op = args["method"]
    elif op == "snapshot" and args.get("image"):
        op = "observe"
    result = call(session, op, args)
    content = [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]
    # Only open paths returned by the capture handler, never arbitrary game text.
    if (
        (op in ("observe", "screenshot") or args.get("after", {}).get("image"))
        and isinstance(result, dict)
        and "image" in result
    ):
        content.append(
            {
                "type": "image",
                "mimeType": "image/png",
                "data": base64.b64encode(Path(result["image"]).read_bytes()).decode(),
            }
        )
    return {"content": content}


def follow_events(session, req, send):
    """A bounded stream releases the client lock between polls."""
    params = req["params"]
    timeout = params.get("timeout", 5)
    since = params.get("since", 0)
    if (
        type(since) is not int
        or since < 0
        or not isinstance(timeout, (int, float))
        or not 0 <= timeout <= 120
    ):
        raise Error("INVALID_REQUEST")
    end = time.monotonic() + timeout
    generation = params.get("generation")
    while True:
        query = {"since": since}
        if generation is not None:
            query["generation"] = generation
        result = call(session, "events", query)
        generation = result["generation"]
        for event in result["events"]:
            send({"v": 1, "id": req["id"], "generation": generation, "event": event})
        since = result["cursor"]
        if result["events"] or time.monotonic() >= end:
            return {**result, "events": []}
        time.sleep(0.05)


def serve(session, mcp, stream=None, output=None):
    stream = stream or sys.stdin.buffer
    output = output or sys.stdout.buffer

    def send(data):
        output.write((json.dumps(data, ensure_ascii=True) + "\n").encode())
        output.flush()

    while line := stream.readline(300001):
        reply = {"jsonrpc": "2.0"} if mcp else {"v": 1}
        reply["id"] = None
        try:
            if len(line) > 300000:
                while line and not line.endswith(b"\n"):
                    line = stream.readline(300001)
                raise Error("REQUEST_TOO_LARGE")
            req = json.loads(line)
            if not isinstance(req, dict):
                raise Error("INVALID_REQUEST")
            reply["id"] = req.get("id")
            # Initialization and tool discovery work before a game is launched.
            if session is None and (not mcp or req.get("method") == "tools/call"):
                session = Client().id
            if mcp:
                if "id" not in req:
                    continue
                reply["result"] = rpc(session, req)
            else:
                if req.get("v", 1) != 1 or "id" not in req:
                    raise Error("INVALID_REQUEST")
                if (
                    req["method"] == "events"
                    and req.get("params", {}).get("follow") is True
                ):
                    reply["result"] = follow_events(session, req, send)
                else:
                    reply["result"] = call(
                        session, req["method"], req.get("params", {})
                    )
                reply["ok"] = True
        except Exception as exc:
            data = (
                exc.data
                if isinstance(exc, Error)
                else {"code": "INVALID_REQUEST", "kind": type(exc).__name__}
            )
            if mcp:
                reply["error"] = {"code": -32602, "message": data["code"], "data": data}
            else:
                data.setdefault("phase", "validate")
                data.setdefault("applied", False)
                reply.update(ok=False, error=data)
        send(reply)
