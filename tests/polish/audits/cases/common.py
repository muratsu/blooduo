"""Shared case-definition helpers for tests/polish/audits."""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[4]
TOOLS = ROOT / "tools/blooduo"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from adapter import ScenarioContext, capture_checkpoint, object_78  # noqa: E402


@dataclass
class CaseSpec:
    id: str
    fixture: str
    description: str
    setup: Callable[[ScenarioContext], None]
    build_timeline: Callable[[ScenarioContext], list[dict]]
    checks: Callable[[ScenarioContext], list[dict]]
    width: int = 640
    height: int = 480
    source: str = "synthetic"
    impact: str = "medium"
    reproducibility: str = "deterministic"


def chk(
    checkpoint: str,
    check_id: str,
    detector: str,
    params: dict | None = None,
    *,
    required: bool = True,
    description: str = "",
    impact: str = "medium",
    reproducibility: str = "deterministic",
) -> dict:
    return {
        "version": 1,
        "checkpoint": checkpoint,
        "check": check_id,
        "detector": detector,
        "params": params or {},
        "required": required,
        "description": description,
        "impact": impact,
        "reproducibility": reproducibility,
    }


class TimelineBuilder:
    """Build canonical ticks: advance, queued input, flush, then checkpoints.

    The private offline adapter enforces exactly one injected event per tick
    because the existing driver advances one session tick per request.
    """

    TICK_US = 16000

    def __init__(self):
        self.rows: list[dict] = []
        self.tick = 0

    def _begin_tick(self, delta_us: int = TICK_US):
        self.tick += 1
        self.rows.append({"tick": self.tick, "seq": 0, "kind": "advance", "delta_us": delta_us})
        return self.tick

    def event(self, row: dict, checkpoints: list[str] | None = None) -> int:
        tick = self._begin_tick()
        seq = 1
        event = {"tick": tick, "seq": seq, **row}
        self.rows.append(event)
        self.rows.append({"tick": tick, "seq": seq + 1, "kind": "flush"})
        for index, cp in enumerate(checkpoints or [], seq + 2):
            self.rows.append({"tick": tick, "seq": index, "kind": "checkpoint", "id": cp})
        return tick

    def advance(self, checkpoints: list[str] | None = None, delta_us: int = TICK_US) -> int:
        tick = self._begin_tick(delta_us)
        self.rows.append({"tick": tick, "seq": 1, "kind": "flush"})
        for index, cp in enumerate(checkpoints or [], 2):
            self.rows.append({"tick": tick, "seq": index, "kind": "checkpoint", "id": cp})
        return tick

    def pointer_move(self, x: int, y: int, checkpoints: list[str] | None = None) -> int:
        return self.event({"kind": "input", "op": "pointer_move", "x": x, "y": y}, checkpoints)

    def pointer_down(self, x: int, y: int, button: str = "left", checkpoints: list[str] | None = None) -> int:
        return self.event(
            {"kind": "input", "op": "pointer_down", "button": button, "x": x, "y": y},
            checkpoints,
        )

    def pointer_up(self, x: int, y: int, button: str = "left", checkpoints: list[str] | None = None) -> int:
        return self.event(
            {"kind": "input", "op": "pointer_up", "button": button, "x": x, "y": y},
            checkpoints,
        )

    def key(self, key: str, checkpoints: list[str] | None = None) -> int:
        return self.event({"kind": "input", "op": "key", "key": key}, checkpoints)

    def type_text(self, text: str, checkpoints: list[str] | None = None) -> int:
        return self.event({"kind": "input", "op": "type", "text": text}, checkpoints)

    def scroll(self, x: int, y: int, button: str = "down", count: int = 1, checkpoints: list[str] | None = None) -> int:
        return self.event(
            {"kind": "input", "op": "scroll", "x": x, "y": y, "button": button, "count": count},
            checkpoints,
        )

    def resize(self, width: int, height: int, checkpoints: list[str] | None = None) -> int:
        return self.event({"kind": "input", "op": "resize", "width": width, "height": height}, checkpoints)

    def release(self, checkpoints: list[str] | None = None) -> int:
        return self.event({"kind": "input", "op": "release"}, checkpoints)

    def health(self, entity: str, max_hits: int, hits: int, checkpoints: list[str] | None = None) -> int:
        return self.event(
            {"kind": "server_event", "event": "health", "entity": entity, "max_hits": max_hits, "hits": hits},
            checkpoints,
        )

    def target_request(self, cursor_id: int, target_type: int = 0, state: int = 0, checkpoints: list[str] | None = None) -> int:
        return self.event(
            {
                "kind": "server_event",
                "event": "target_request",
                "cursor_id": cursor_id,
                "target_type": target_type,
                "state": state,
            },
            checkpoints,
        )

    def deny_move(self, code: int = 1, entity: str | None = None, checkpoints: list[str] | None = None) -> int:
        row = {"kind": "server_event", "event": "deny_move", "code": code}
        if entity is not None:
            row["entity"] = entity
        return self.event(row, checkpoints)

    def rows_out(self) -> list[dict]:
        return list(self.rows)


def present_start(ctx: ScenarioContext, probe_points: list[tuple[int, int]] | None = None, meta: dict | None = None) -> None:
    """Present a settled frame at relative tick zero and capture start evidence."""
    ctx.probe_points = list(probe_points or [])
    cp = capture_checkpoint(ctx, "start", meta=meta or {})
    ctx.start_tick = cp.tick
    ctx.start_event_count = cp.observation.get("events_cursor", _obs_event_count(cp))
    ctx.assets = bool(cp.observation["observation"].get("assets"))
    ctx.state["start_tick"] = cp.tick
    ctx.state["start_events_cursor"] = ctx.start_event_count


def _obs_event_count(cp) -> int:
    return cp.observation.get("observation", {}).get("event_count", 0)


def execute_op(ctx: ScenarioContext, op: str, params: dict | None = None, note: str | None = None):
    from commands import execute

    result = execute(ctx.client, op, params or {})
    ctx.record_setup(op, result, note)
    return result


def pick_world(ctx: ScenarioContext, x: int, y: int) -> dict | None:
    from commands import execute

    return execute(ctx.client, "pick", {"x": x, "y": y}).get("world")


def node_by_key(obs: dict, key: str) -> dict | None:
    for node in obs.get("nodes", []):
        if node.get("key") == key:
            return node
    return None


def nodes_by_role(obs: dict, role: str, visible_only: bool = True) -> list[dict]:
    return [
        n
        for n in obs.get("nodes", [])
        if n.get("role") == role and (n.get("visible") or not visible_only)
    ]


def open_player_bar(ctx: ScenarioContext, start: tuple[int, int], end: tuple[int, int]) -> dict:
    """Open the player health bar via normal pointer down/move/up routing."""
    execute_op(ctx, "mousedown", {"target": list(start), "button": "left"})
    execute_op(ctx, "hover", {"target": list(end)})
    execute_op(ctx, "mouseup", {"target": list(end), "button": "left"})
    execute_op(ctx, "step", {"count": 1})
    obs = ctx.client.request()
    bars = [
        n
        for n in obs.get("nodes", [])
        if n.get("role") == "window" and n.get("gump_type") == "HealthBar" and n.get("visible")
    ]
    if len(bars) != 1:
        from adapter import Blocked

        raise Blocked("PRECONDITION_HEALTH_BAR", bars=len(bars))
    bar = bars[0]
    ctx.state["health_bar_rect"] = [bar["x"], bar["y"], bar["w"], bar["h"]]
    return bar


def fixture_packet(layout: str, lines: list[str], x: int, y: int, sender: int, serial: int) -> bytes:
    from fixtures import gump

    return gump(layout, lines, x=x, y=y, sender=sender, serial=serial)


def feed(ctx: ScenarioContext, packet: bytes, note: str | None = None):
    result = ctx.client.request("feed", packet=list(packet))
    ctx.record_setup("feed", result, note)
    return result


def step(ctx: ScenarioContext, count: int = 1):
    return execute_op(ctx, "step", {"count": count})
