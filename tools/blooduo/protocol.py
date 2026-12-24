"""Persistent JSONL and MCP stdio adapters. No network listener."""

import base64
import json
import sys
from pathlib import Path

from client import Client, Error, atomic
from commands import ACTIONS, READS, execute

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
    "text": {"type": "string"},
    "screen": {"type": "string"},
    "path": {"type": "string"},
    "equals": {},
    "timeout": {"type": "number", "minimum": 0, "maximum": 120},
    "count": {"type": "integer", "minimum": 1, "maximum": 6000},
    "layer": {"enum": ["full", "world", "ui"]},
    "annotate": {"type": "boolean"},
    "full": {"type": "boolean"},
    "gone": {"type": "boolean"},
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
    if method == "batch":
        if depth or len(p["steps"]) > 100:
            raise Error("INVALID_BATCH")
        for step in p["steps"]:
            allowed(step["method"], step.get("params", {}), depth + 1)


def call(session, method, params):
    allowed(method, params)
    from tape import dispatch

    with Client(session) as client:
        try:
            result = dispatch(client, method, params)
        except Error as err:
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
            raise
        if "after" in params:
            after = params["after"]
            if "wait" in after:
                execute(client, "wait", after["wait"])
            result = execute(
                client, "observe" if after.get("image") else "snapshot", {}
            )
        return result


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


def serve(session, mcp):
    stream = sys.stdin.buffer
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
            if mcp:
                if "id" not in req:
                    continue
                reply["result"] = rpc(session, req)
            else:
                if req.get("v", 1) != 1 or "id" not in req:
                    raise Error("INVALID_REQUEST")
                reply["result"] = call(session, req["method"], req.get("params", {}))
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
                reply.update(ok=False, error=data)
        print(json.dumps(reply, ensure_ascii=False), flush=True)
