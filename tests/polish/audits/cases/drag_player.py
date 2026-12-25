"""Case 1: drag the player to open a health bar (shared example replay)."""

from __future__ import annotations

import json
from pathlib import Path

from adapter import ScenarioContext, load_jsonl, validate_bundle_dir
from cases.common import CaseSpec, chk, pick_world, present_start

HERE = Path(__file__).resolve().parent
SHARED = HERE.parent / "shared-example"


def setup(ctx: ScenarioContext) -> None:
    obs = ctx.client.request()
    player = obs.get("player")
    if not player or not player.get("serial"):
        from adapter import Blocked

        raise Blocked("PRECONDITION_PLAYER_MISSING")
    ctx.state["player_serial"] = player["serial"]
    # Derive an opaque player pixel from live geometry around the centered
    # mobile art (the shared example's literal start must hit that subject).
    from commands import execute

    screen = execute(ctx.client, "world", {"kind": "mobile"})
    if isinstance(screen, dict):
        screen = screen.get("entities", [])
    player_screen = next((e.get("screen") for e in screen if e.get("serial") == player["serial"]), None)
    if player_screen:
        ctx.state["player_screen"] = player_screen
    candidates = [(320, 202), (320, 220), (320, 230)]
    derived = None
    for point in candidates:
        world = pick_world(ctx, point[0], point[1])
        if world and world.get("serial") == player["serial"]:
            derived = point
            break
    if derived is None:
        from adapter import Blocked

        raise Blocked("PRECONDITION_PLAYER_PIXEL_MISSING", candidates=candidates)
    ctx.state["derived_player_point"] = list(derived)
    press, end = (320, 202), (485, 220)
    ctx.state["press"] = list(press)
    ctx.state["end"] = list(end)
    expected_rect = [end[0] - 60, end[1] - 18, 145, 52]
    ctx.state["expected_bar_rect"] = expected_rect
    ctx.probe_points = [
        tuple(press),
        tuple(end),
        (derived[0], derived[1]),
        (expected_rect[0] + expected_rect[2] // 2, expected_rect[1] + expected_rect[3] // 2),
        (expected_rect[0], expected_rect[1]),
    ]
    present_start(ctx, probe_points=ctx.probe_points)


def _shared_timeline() -> list[dict]:
    # Validate the unmodified shared example with local + canonical adapters.
    validate_bundle_dir(SHARED)
    rows = load_jsonl(SHARED / "timeline.jsonl")
    out = []
    for row in rows:
        out.append(dict(row))
        if row["tick"] == 2 and row["kind"] == "flush":
            seq = max(r["seq"] for r in out) + 1
            out.append({"tick": 2, "seq": seq, "kind": "checkpoint", "id": "dragging"})
    tick = 3
    seq = 0

    def add(kind, **fields):
        nonlocal seq
        row = {"tick": tick, "seq": seq, "kind": kind, **fields}
        seq += 1
        out.append(row)
        return row

    def new_tick(event=None, checkpoints=()):
        nonlocal tick, seq
        tick += 1
        seq = 0
        add("advance", delta_us=16000)
        if event is not None:
            out.append({"tick": tick, "seq": seq, "kind": "input", **event})
            seq += 1
        add("flush")
        for cp in checkpoints:
            add("checkpoint", id=cp)

    # Target cursor round-trip on the opened bar.
    tick += 1
    seq = 0
    add("advance", delta_us=16000)
    out.append(
        {
            "tick": tick,
            "seq": seq,
            "kind": "server_event",
            "event": "target_request",
            "cursor_id": 0x12345678,
            "target_type": 0,
        }
    )
    seq += 1
    add("flush")
    new_tick(checkpoints=("targeting",))
    new_tick({"op": "pointer_down", "button": "left", "x": 485, "y": 220})
    new_tick({"op": "pointer_up", "button": "left", "x": 485, "y": 220})
    new_tick(checkpoints=("target_clicked",))
    return out


def build_timeline(ctx: ScenarioContext) -> list[dict]:
    return _shared_timeline()


def checks(ctx: ScenarioContext) -> list[dict]:
    expected_rect = ctx.state["expected_bar_rect"]
    return [
        chk("start", "assets_present", "assets_present", impact="high", description="local assets and three capture layers available"),
        chk("start", "layer_capture", "layer_capture"),
        chk(
            "start",
            "start_pixel_hits_player",
            "precondition_player_pick",
            {"x": 320, "y": 202},
            impact="high",
            description="confirm the starting pixel picks the player before dragging",
        ),
        chk(
            "start",
            "derived_player_pixel",
            "precondition_player_pick",
            {"x": ctx.state["derived_player_point"][0], "y": ctx.state["derived_player_point"][1]},
            required=False,
            description="derived live-geometry subject pixel also picks the player",
        ),
        chk(
            "dragging",
            "bar_drag_preview",
            "bar_drag_preview",
            {"pointer": [485, 220]},
            impact="high",
            description="transient bar preview exists at tick 2 while dragging",
        ),
        chk(
            "released",
            "bar_released_state",
            "bar_released_state",
            {"press": [320, 202], "end": [485, 220], "expected_rect": expected_rect},
            impact="high",
            description="one player health bar at expected drag offset, inside viewport, no pickup request",
        ),
        chk(
            "released",
            "bar_released_visible",
            "bar_released_visible",
            impact="high",
            description="bar visibly appears in composite and UI layers at released offset",
        ),
        chk(
            "released",
            "bar_visible_baseline",
            "baseline_crop",
            {
                "layer": "full",
                "crop": expected_rect,
                "baseline_id": "released_bar",
                "subject_rect": [0, 0, expected_rect[2], expected_rect[3]],
                "threshold": 0,
                "allow_pixels": 0,
                "masks": [],
            },
            required=False,
            description="reviewed local exact baseline for released bar crop",
        ),
        chk(
            "targeting",
            "bar_targeting_state",
            "bar_targeting_state",
            {"cursor_id": 0x12345678},
            impact="medium",
        ),
        chk(
            "target_clicked",
            "bar_target_clicked",
            "bar_target_clicked",
            impact="high",
            description="click on bar accepts target selection and clears targeting",
        ),
        chk(
            "target_clicked",
            "cursor_appearance_unverified",
            "cursor_appearance_unverified",
            required=False,
            impact="low",
            description="cursor appearance cannot be verified from renderer captures",
        ),
    ]


CASE = CaseSpec(
    id="drag-player",
    fixture="world",
    description="Drag the player to open a health bar; verify preview, offset, binding and target click.",
    setup=setup,
    build_timeline=build_timeline,
    checks=checks,
    impact="high",
)
