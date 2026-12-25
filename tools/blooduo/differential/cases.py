"""First comparison cases and hand-authored mock observation streams.

Each case materializes a canonical v1 bundle (manifest/timeline/checks/
expected actions) so both the Blood offline driver and the test-only C#
ClassicUO harness consume identical inputs.  Mock streams exist only to prove
the comparator and report pipeline; they never establish client parity.
"""

from __future__ import annotations

import json
from pathlib import Path

from bundle import canonical_json, load_bundle, materialize_bundle

WIDTH = 640
HEIGHT = 480
PROTOCOL = 63
CLIENT_VERSION = "7.0.60.0"
CURSOR_ID = 305419896
ASSETS = "synthetic"

BASE_MANIFEST = {
    "version": 1,
    "source": "synthetic",
    "width": WIDTH,
    "height": HEIGHT,
    "backing_scale": 1,
    "zoom": 1,
    "complete": True,
    "compatibility": {
        "protocol": PROTOCOL,
        "client_version": CLIENT_VERSION,
        "assets": ASSETS,
        "build_revision": "synthetic-case",
        "settings": {
            "fps": 60,
            "width": WIDTH,
            "height": HEIGHT,
            "backend": "software",
            "zoom": 1,
            "scale": 1,
        },
    },
}

PLAYER_START = {"x": 3310, "y": 910, "z": 0, "direction": 2, "hits": 100, "max_hits": 100}
MOBILE_NEAR = {"x": 3312, "y": 910, "z": 0, "graphic": 0x190, "mobile": True}
GOLD = {"x": 3314, "y": 912, "z": 0, "graphic": 0x0EED, "amount": 250, "container": "backpack"}
STATIC_RAISED = {"x": 3315, "y": 908, "z": 7, "graphic": 379, "mobile": False}
GROUND_TILE = {"x": 3312, "y": 909, "z": 0, "graphic": 3, "mobile": False}


def _bootstrap(fixture: str) -> dict:
    return {
        "version": 1,
        "fixture": fixture,
        "width": WIDTH,
        "height": HEIGHT,
        "aliases": {
            "player": 1,
            "mobile-near": 2,
            "static-raised": 3,
            "ground-tile": 5,
            "backpack": 4,
            "gold": 1073741825,
        },
        "view": {"screen": "in-game", "map": 0, "width": WIDTH, "height": HEIGHT},
        "timing": {"fps": 60, "tick_ms": 16},
        "player": {"alias": "player", **PLAYER_START},
        "entities": [
            {"alias": "mobile-near", "x": 3312, "y": 910, "z": 0, "graphic": 0x190, "mobile": True},
            {"alias": "static-raised", "x": 3315, "y": 908, "z": 7, "graphic": 379, "mobile": False},
            {"alias": "ground-tile", "x": 3312, "y": 909, "z": 0, "graphic": 3, "mobile": False},
            {"alias": "gold", "x": 3314, "y": 912, "z": 0, "graphic": 0x0EED, "amount": 250, "container": "backpack"},
        ],
        "ui": [],
    }


def _timeline(hz: int, events_by_tick: dict[int, list[dict]], total_ticks: int) -> list[dict]:
    delta = round(1_000_000 / hz)
    rows: list[dict] = []
    for tick in range(1, total_ticks + 1):
        seq = 0
        rows.append({"tick": tick, "seq": seq, "kind": "advance", "delta_us": delta})
        seq += 1
        for event in events_by_tick.get(tick, []):
            if event["kind"] in ("input", "server_event"):
                rows.append({"tick": tick, "seq": seq, **event})
                seq += 1
        rows.append({"tick": tick, "seq": seq, "kind": "flush"})
        seq += 1
        for cp in events_by_tick.get(tick, []):
            if cp["kind"] == "checkpoint":
                rows.append({"tick": tick, "seq": seq, "kind": "checkpoint", "id": cp["id"]})
                seq += 1
    return rows


def _check(cp, name, path, expected):
    return {"version": 1, "checkpoint": cp, "check": name, "path": path, "expected": expected}


def _action_count(cp, name, action, expected):
    return {
        "version": 1,
        "checkpoint": cp,
        "check": name,
        "op": "action_count",
        "action": action,
        "expected": expected,
    }


def _manifest(case_id, fixture="world", hz=60):
    manifest = json.loads(json.dumps(BASE_MANIFEST))
    manifest["case_id"] = case_id
    manifest["fixture"] = fixture
    manifest["compatibility"]["settings"]["fps"] = hz
    if hz != 60:
        manifest["compatibility"]["settings"]["fps"] = hz
    return manifest


def drag_threshold_case(case_id="drag-threshold", hz=60):
    if hz == 60 and case_id == "drag-threshold":
        events = {
            1: [
                {"kind": "input", "op": "pointer_down", "button": "left", "x": 320, "y": 202},
                {"kind": "checkpoint", "id": "pressed"},
            ],
            2: [
                {"kind": "input", "op": "pointer_move", "x": 322, "y": 202},
                {"kind": "checkpoint", "id": "below_threshold"},
            ],
            3: [
                {"kind": "input", "op": "pointer_move", "x": 485, "y": 220},
                {"kind": "checkpoint", "id": "above_threshold"},
            ],
            4: [
                {"kind": "input", "op": "pointer_up", "button": "left", "x": 485, "y": 220},
                {"kind": "checkpoint", "id": "released"},
            ],
        }
        total = 4
    else:
        # Equal simulated duration ~100 ms across cadences: 3 ticks at 30 Hz,
        # 6 at 60 Hz, 12 at 120 Hz.
        total = {30: 3, 60: 6, 120: 12}[hz]
        down_tick = 1
        below_tick = max(1, total // 3)
        above_tick = max(below_tick + 1, (2 * total) // 3)
        up_tick = total
        events = {down_tick: [{"kind": "input", "op": "pointer_down", "button": "left", "x": 320, "y": 202}]}
        events.setdefault(below_tick, []).extend(
            [
                {"kind": "input", "op": "pointer_move", "x": 322, "y": 202},
                {"kind": "checkpoint", "id": "below_threshold"},
            ]
        )
        events.setdefault(above_tick, []).extend(
            [
                {"kind": "input", "op": "pointer_move", "x": 485, "y": 220},
                {"kind": "checkpoint", "id": "above_threshold"},
            ]
        )
        events.setdefault(up_tick, []).extend(
            [
                {"kind": "input", "op": "pointer_up", "button": "left", "x": 485, "y": 220},
                {"kind": "checkpoint", "id": "released"},
            ]
        )
        events.setdefault(1, []).insert(0, {"kind": "checkpoint", "id": "pressed"})
    checks = [
        {"version": 1, "checkpoint": "start", "check": "pick_player", "op": "pick", "x": 320, "y": 202, "expected": "player"},
        _check("pressed", "bar_not_open_before_threshold", "ui.health_bar_count", 0),
        _check("below_threshold", "bar_not_open_below_threshold", "ui.health_bar_count", 0),
        _check("below_threshold", "no_pickup_below_threshold", "input.held_item", None),
        _check("above_threshold", "bar_open_above_threshold", "ui.health_bar_count", 1),
        _check("above_threshold", "no_duplicate_bars", "ui.health_bar_count", 1),
        _check("above_threshold", "no_pickup_above_threshold", "input.held_item", None),
        _check("released", "bar_open_after_release", "ui.health_bar_count", 1),
        _check("released", "no_duplicate_bars_after_release", "ui.health_bar_count", 1),
        _check("released", "no_held_item", "input.held_item", None),
        _action_count("released", "no_pickup_requests", "pick_up", 0),
    ]
    actions = []
    return {
        "manifest": _manifest(case_id, hz=hz),
        "timeline": _timeline(hz, events, total),
        "checks": checks,
        "actions": actions,
        "fixture_notes": {"drag_threshold_px": 3, "player_pick": [320, 202], "bar_offset_x": 165},
    }


def target_bar_world_case(case_id="target-bar-world", hz=60):
    events = {
        1: [
            {"kind": "server_event", "event": "target_request", "state": 0, "cursor_id": CURSOR_ID, "target_type": 0},
            {"kind": "checkpoint", "id": "targeting"},
        ],
        2: [
            {"kind": "input", "op": "pointer_down", "button": "left", "x": 320, "y": 202},
            {"kind": "input", "op": "pointer_up", "button": "left", "x": 320, "y": 202},
            {"kind": "checkpoint", "id": "bar_selected"},
        ],
        3: [
            {"kind": "server_event", "event": "target_request", "state": 0, "cursor_id": CURSOR_ID + 1, "target_type": 0},
            {"kind": "checkpoint", "id": "retargeting"},
        ],
        4: [
            {"kind": "input", "op": "pointer_down", "button": "left", "x": 330, "y": 205},
            {"kind": "input", "op": "pointer_up", "button": "left", "x": 330, "y": 205},
            {"kind": "checkpoint", "id": "world_selected"},
        ],
    }
    checks = [
        {"version": 1, "checkpoint": "start", "check": "pick_player", "op": "pick", "x": 320, "y": 202, "expected": "player"},
        _check("targeting", "targeting_active", "input.targeting", True),
        _check("targeting", "target_cursor_set", "input.target_cursor", CURSOR_ID),
        _check("bar_selected", "bar_selection_clears_cursor", "input.targeting", False),
        _check("bar_selected", "bar_selection_entity", "input.selected_target", "player"),
        _action_count("bar_selected", "one_reply_for_bar_request", "target_object", 1),
        _check("retargeting", "second_request_active", "input.targeting", True),
        _check("world_selected", "world_selection_clears_cursor", "input.targeting", False),
        _check("world_selected", "world_selection_entity", "input.selected_target", "player"),
        _action_count("world_selected", "one_reply_per_accepted_request", "target_object", 2),
    ]
    actions = [
        {
            "checkpoint": "bar_selected",
            "action": "target_object",
            "cursor_id": CURSOR_ID,
            "target_type": 0,
            "entity": "player",
            "x": 3310,
            "y": 910,
            "z": 0,
            "graphic": 0,
        },
        {
            "checkpoint": "world_selected",
            "action": "target_object",
            "cursor_id": CURSOR_ID + 1,
            "target_type": 0,
            "entity": "player",
            "x": 3310,
            "y": 910,
            "z": 0,
            "graphic": 0,
        },
    ]
    return {
        "manifest": _manifest(case_id, hz=hz),
        "timeline": _timeline(hz, events, 4),
        "checks": checks,
        "actions": actions,
        "fixture_notes": {"bar_click": [320, 202], "world_click": [330, 205]},
    }


def target_overlap_case(case_id="target-overlap", hz=60):
    events = {
        1: [
            {"kind": "server_event", "event": "target_request", "state": 0, "cursor_id": CURSOR_ID, "target_type": 0},
            {"kind": "checkpoint", "id": "targeting"},
        ],
        2: [
            {"kind": "input", "op": "pointer_move", "x": 342, "y": 198},
            {"kind": "checkpoint", "id": "hover"},
        ],
        3: [
            {"kind": "input", "op": "pointer_down", "button": "left", "x": 342, "y": 198},
            {"kind": "input", "op": "pointer_up", "button": "left", "x": 342, "y": 198},
            {"kind": "checkpoint", "id": "selected"},
        ],
    }
    checks = [
        {"version": 1, "checkpoint": "start", "check": "pick_player", "op": "pick", "x": 320, "y": 202, "expected": "player"},
        _check("start", "initial_hover_none", "input.hover", None),
        _check("hover", "hover_winner_static", "input.hover.alias", "static-raised"),
        _check("hover", "hover_graphic", "input.hover.graphic", 379),
        _check("hover", "hover_elevation", "input.hover.z", 7),
        _check("selected", "selected_entity", "input.selected_target", "static-raised"),
        _action_count("selected", "one_target_reply", "target_object", 1),
    ]
    actions = [
        {
            "checkpoint": "selected",
            "action": "target_object",
            "cursor_id": CURSOR_ID,
            "target_type": 0,
            "entity": "static-raised",
            "x": 3315,
            "y": 908,
            "z": 7,
            "graphic": 379,
        }
    ]
    return {
        "manifest": _manifest(case_id, hz=hz),
        "timeline": _timeline(hz, events, 3),
        "checks": checks,
        "actions": actions,
        "fixture_notes": {"overlap_pointer": [342, 198], "layers": ["ground","mobile-near","static-raised"]},
    }


def cancel_then_click_case(case_id="cancel-then-click", hz=60):
    events = {
        1: [
            {"kind": "server_event", "event": "target_request", "state": 0, "cursor_id": CURSOR_ID, "target_type": 0},
            {"kind": "checkpoint", "id": "targeting"},
        ],
        2: [
            {"kind": "input", "op": "pointer_down", "button": "right", "x": 320, "y": 400},
            {"kind": "input", "op": "pointer_up", "button": "right", "x": 320, "y": 400},
            {"kind": "checkpoint", "id": "cancelled"},
        ],
        3: [
            {"kind": "input", "op": "pointer_down", "button": "left", "x": 360, "y": 260},
            {"kind": "input", "op": "pointer_up", "button": "left", "x": 360, "y": 260},
            {"kind": "checkpoint", "id": "normal_click"},
        ],
    }
    checks = [
        {"version": 1, "checkpoint": "start", "check": "pick_player", "op": "pick", "x": 320, "y": 202, "expected": "player"},
        _check("targeting", "targeting_active", "input.targeting", True),
        _check("cancelled", "cancel_clears_cursor", "input.targeting", False),
        _check("cancelled", "cancel_clears_selected", "input.selected_target", None),
        _action_count("cancelled", "one_cancel_reply", "target_cancel", 1),
        _check("normal_click", "no_stale_target_cursor", "input.targeting", False),
        _action_count("normal_click", "no_stale_target_reply", "target_object", 0),
        _action_count("normal_click", "normal_click_action", "single_click", 1),
    ]
    actions = [
        {
            "checkpoint": "cancelled",
            "action": "target_cancel",
            "mode": 0,
            "cursor_id": CURSOR_ID,
            "target_type": 0,
        },
        {
            "checkpoint": "normal_click",
            "action": "single_click",
            "entity": "player",
        },
    ]
    return {
        "manifest": _manifest(case_id, hz=hz),
        "timeline": _timeline(hz, events, 3),
        "checks": checks,
        "actions": actions,
        "fixture_notes": {"cancel_right_click": [320, 400], "normal_left_click": [360, 260]},
    }


def drag_gold_reject_case(case_id="drag-gold-reject", hz=60):
    events = {
        1: [
            {"kind": "input", "op": "pointer_down", "button": "left", "x": 420, "y": 300},
            {"kind": "checkpoint", "id": "grabbed"},
        ],
        2: [
            {"kind": "input", "op": "pointer_move", "x": 560, "y": 320},
            {"kind": "checkpoint", "id": "dragging"},
        ],
        3: [
            {"kind": "input", "op": "pointer_move", "x": 300, "y": 210},
            {"kind": "input", "op": "pointer_up", "button": "left", "x": 300, "y": 210},
            {"kind": "checkpoint", "id": "drop_rejected"},
        ],
    }
    checks = [
        {"version": 1, "checkpoint": "start", "check": "pick_player", "op": "pick", "x": 320, "y": 202, "expected": "player"},
        _check("start", "gold_present", "ui.containers.backpack.gold", 250),
        _check("grabbed", "gold_no_pickup_before_threshold", "input.held_item", None),
        _check("dragging", "held_gold_graphic", "input.held_item.graphic", 0x0EED),
        _check("dragging", "held_gold_amount", "input.held_item.amount", 250),
        _check("drop_rejected", "drop_released_hold", "input.held_item", None),
        _check("drop_rejected", "container_restored", "ui.containers.backpack.gold", 250),
        _check("drop_rejected", "container_restored_items", "ui.containers.backpack.item_count", 1),
        _action_count("drop_rejected", "pickup_sent_once", "pick_up", 1),
        _action_count("drop_rejected", "drop_sent_once", "drop", 1),
    ]
    actions = [
        {
            "checkpoint": "dragging",
            "action": "pick_up",
            "entity": "gold",
            "amount": 250,
        },
        {
            "checkpoint": "drop_rejected",
            "action": "drop",
            "entity": "gold",
            "x": 300,
            "y": 210,
            "z": 0,
            "slot": 0,
            "container": "backpack",
        },
    ]
    return {
        "manifest": _manifest(case_id, fixture="container", hz=hz),
        "timeline": _timeline(hz, events, 3),
        "checks": checks,
        "actions": actions,
        "fixture_notes": {
            "gold_pick": [420, 300],
            "reject_drop_pixels": [300, 210],
            "reject_rule": "synthetic server rejects drop at (300,210); client restores backpack stack",
        },
    }


def walk_turn_correction_case(case_id="walk-turn-correction", hz=60):
    events = {
        1: [
            {"kind": "input", "op": "pointer_down", "button": "left", "x": 380, "y": 240},
            {"kind": "input", "op": "pointer_up", "button": "left", "x": 380, "y": 240},
            {"kind": "checkpoint", "id": "step_requested"},
        ],
        2: [
            {"kind": "input", "op": "pointer_down", "button": "left", "x": 380, "y": 210},
            {"kind": "input", "op": "pointer_up", "button": "left", "x": 380, "y": 210},
            {"kind": "checkpoint", "id": "turned"},
        ],
        3: [
            {"kind": "server_event", "event": "movement", "entity": "player", "x": 3312, "y": 910, "z": 0, "direction": 2},
            {"kind": "checkpoint", "id": "corrected"},
        ],
        4: [
            {"kind": "checkpoint", "id": "recovered"},
        ],
    }
    checks = [
        {"version": 1, "checkpoint": "start", "check": "pick_player", "op": "pick", "x": 320, "y": 202, "expected": "player"},
        _check("step_requested", "predicted_x", "player.x", 3311),
        _check("step_requested", "predicted_y", "player.y", 910),
        _check("step_requested", "facing", "player.direction", 2),
        _action_count("step_requested", "one_walk_request", "walk", 1),
        _check("corrected", "final_x", "player.x", 3312),
        _check("corrected", "final_y", "player.y", 910),
        _check("corrected", "final_facing", "player.direction", 2),
        _check("recovered", "recovered_walk_ready", "input.targeting", False),
    ]
    actions = [
        {
            "checkpoint": "step_requested",
            "action": "walk",
            "direction": 2,
            "sequence": 0,
            "fast_walk": 0,
        }
    ]
    return {
        "manifest": _manifest(case_id, hz=hz),
        "timeline": _timeline(hz, events, 4),
        "checks": checks,
        "actions": actions,
        "fixture_notes": {"step_click": [380, 240], "turn_click": [380, 210], "correction_event_tick": 3},
    }


CASE_BUILDERS = {
    "drag-threshold": lambda: drag_threshold_case("drag-threshold", 60),
    "target-bar-world": lambda: target_bar_world_case("target-bar-world", 60),
    "target-overlap": lambda: target_overlap_case("target-overlap", 60),
    "cancel-then-click": lambda: cancel_then_click_case("cancel-then-click", 60),
    "drag-gold-reject": lambda: drag_gold_reject_case("drag-gold-reject", 60),
    "walk-turn-correction": lambda: walk_turn_correction_case("walk-turn-correction", 60),
    "drag-threshold-30": lambda: drag_threshold_case("drag-threshold-30", 30),
    "drag-threshold-60": lambda: drag_threshold_case("drag-threshold-60", 60),
    "drag-threshold-120": lambda: drag_threshold_case("drag-threshold-120", 120),
}


def materialize_cases(root) -> dict[str, Path]:
    root = Path(root)
    out: dict[str, Path] = {}
    for case_id, builder in CASE_BUILDERS.items():
        spec = builder()
        directory = root / case_id
        materialize_bundle(
            directory,
            manifest=spec["manifest"],
            timeline=spec["timeline"],
            checks=spec["checks"],
            actions=spec["actions"],
            # Bootstrap declares non-player aliases only where expected actions
            # require them; the canonical offline Blood world fixture currently
            # exposes only the player, so drag/target/cancel cases stay bootstrap-free.
            bootstrap=spec.get("bootstrap")
            or (_bootstrap(spec["manifest"]["fixture"]) if spec["manifest"]["case_id"] in ("target-overlap", "drag-gold-reject") else None),
        )
        (directory / "case-notes.json").write_text(
            json.dumps(spec["fixture_notes"], sort_keys=True, indent=2) + "\n", encoding="utf-8"
        )
        load_bundle(directory, require_complete=True)
        out[case_id] = directory
    return out


# ── Hand-authored mock observation streams ─────────────────────────────────


def _meta(case_id, *, role="blood", revision="mock-blood-rev", digest="mock-digest"):
    return {
        "case_id": case_id,
        "assets": ASSETS,
        "protocol": PROTOCOL,
        "viewport": {"width": WIDTH, "height": HEIGHT},
        "scale": 1,
        "zoom": 1,
        "animation_phase": 0,
        "initial_scene": {"fixture": "world", "player": PLAYER_START, "nearby": ["mobile-near"]},
        "initial_pick": "player",
        "source_revision": revision,
        "fixture_digest": digest,
        "setup": "ok",
        "aliases": {"player": 0x1, "mobile-near": 0x2, "gold": 0x40000001, "static-raised": 0x3, "backpack": 0x4},
    }


def _start_state():
    return {
        "version": 1,
        "tick": 0,
        "screen": "in-game",
        "view": {"width": WIDTH, "height": HEIGHT, "map": 0, "pointer_x": 0, "pointer_y": 0},
        "player": {"alias": "player", **PLAYER_START},
        "entities": [
            {"alias": "mobile-near", **MOBILE_NEAR},
            {"alias": "static-raised", **STATIC_RAISED},
            {"alias": "ground-tile", **GROUND_TILE},
        ],
        "input": {
            "pointer_x": 0,
            "pointer_y": 0,
            "pointer_down": False,
            "left_down": False,
            "right_down": False,
            "keys_down": 0,
            "dragging": False,
            "target_cursor": None,
            "targeting": False,
            "selected_target": None,
            "last_target": None,
            "held_item": None,
            "drop_target": None,
            "hover": None,
        },
        "ui": {"health_bar_count": 0, "player_bar_count": 0, "player_bar": None, "containers": {}},
    }


def _with(state, **updates):
    out = json.loads(json.dumps(state))
    for path, value in updates.items():
        parts = path.split("__")
        current = out
        for part in parts[:-1]:
            current = current.setdefault(part, {})
        current[parts[-1]] = value
    return out


def _stream(client, case_id, checkpoints, digest="mock-digest"):
    return {
        "client": client,
        "label": "mock",
        "metadata": _meta(case_id, role=client, digest=digest, revision=f"mock-{client}-rev"),
        "checkpoints": json.loads(json.dumps(checkpoints)),
    }


def mock_streams(case_id: str, *, fixture_digest: str = "mock-digest") -> dict[str, dict]:
    """Two hand-authored mock streams for a case (matching by default)."""
    base = _start_state()
    if case_id.startswith("drag-threshold"):
        pressed = _with(base, input__pointer_down=True, input__left_down=True, view__pointer_x=320, view__pointer_y=202)
        below = _with(pressed, input__pointer_x=322, view__pointer_x=322)
        above = _with(
            pressed,
            input__dragging=True,
            input__pointer_x=485,
            input__pointer_y=220,
            view__pointer_x=485,
            view__pointer_y=220,
            ui__player_bar_count=1,
            ui__health_bar_count=1,
            ui__player_bar={"owner": "player", "offset_x": 165, "offset_y": 18},
        )
        released = _with(above, input__pointer_down=False, input__left_down=False, input__dragging=False)
        cps = [
            {"checkpoint": "start", "state": base, "actions": []},
            {"checkpoint": "pressed", "state": pressed, "actions": []},
            {"checkpoint": "below_threshold", "state": below, "actions": []},
            {"checkpoint": "above_threshold", "state": above, "actions": []},
            {"checkpoint": "released", "state": released, "actions": []},
        ]
        return {
            "blood": _stream("blood", case_id, cps, fixture_digest),
            "classicuo": _stream("classicuo", case_id, cps, fixture_digest),
        }
    if case_id == "target-bar-world":
        targeting = _with(base, input__targeting=True, input__target_cursor=CURSOR_ID)
        a1 = {"action": "target_object", "cursor_id": CURSOR_ID, "target_type": 0, "entity": "player", "x": 3310, "y": 910, "z": 0, "graphic": 0}
        a2 = {**a1, "cursor_id": CURSOR_ID + 1}
        bar = _with(targeting, input__targeting=False, input__target_cursor=None, input__selected_target="player")
        re = _with(bar, input__targeting=True, input__target_cursor=CURSOR_ID + 1, input__selected_target="player")
        world = _with(re, input__targeting=False, input__target_cursor=None, input__selected_target="player")
        cps = [
            {"checkpoint": "start", "state": base, "actions": []},
            {"checkpoint": "targeting", "state": targeting, "actions": []},
            {"checkpoint": "bar_selected", "state": bar, "actions": [a1]},
            {"checkpoint": "retargeting", "state": re, "actions": [a1]},
            {"checkpoint": "world_selected", "state": world, "actions": [a1, a2]},
        ]
        return {
            "blood": _stream("blood", case_id, cps, fixture_digest),
            "classicuo": _stream("classicuo", case_id, cps, fixture_digest),
        }
    if case_id == "target-overlap":
        targeting = _with(base, input__targeting=True, input__target_cursor=CURSOR_ID)
        hover = _with(targeting, input__hover={"alias": "static-raised", "graphic": 379, "z": 7, "tile": [3315, 908]})
        selected = _with(hover, input__targeting=False, input__target_cursor=None, input__selected_target="static-raised")
        action = {"action": "target_object", "cursor_id": CURSOR_ID, "target_type": 0, "entity": "static-raised", "x": 3315, "y": 908, "z": 7, "graphic": 379}
        cps = [
            {"checkpoint": "start", "state": base, "actions": []},
            {"checkpoint": "targeting", "state": targeting, "actions": []},
            {"checkpoint": "hover", "state": hover, "actions": []},
            {"checkpoint": "selected", "state": selected, "actions": [action]},
        ]
        return {
            "blood": _stream("blood", case_id, cps, fixture_digest),
            "classicuo": _stream("classicuo", case_id, cps, fixture_digest),
        }
    if case_id == "cancel-then-click":
        targeting = _with(base, input__targeting=True, input__target_cursor=CURSOR_ID)
        cancel_act = {"action": "target_cancel", "mode": 0, "cursor_id": CURSOR_ID, "target_type": 0}
        click_act = {"action": "single_click", "entity": "mobile-near"}
        cancelled = _with(targeting, input__targeting=False, input__target_cursor=None, input__selected_target=None)
        normal = _with(cancelled, input__pointer_down=False, input__left_down=False, input__selected_target="player")
        cps = [
            {"checkpoint": "start", "state": base, "actions": []},
            {"checkpoint": "targeting", "state": targeting, "actions": []},
            {"checkpoint": "cancelled", "state": cancelled, "actions": [cancel_act]},
            {"checkpoint": "normal_click", "state": normal, "actions": [cancel_act, click_act]},
        ]
        return {
            "blood": _stream("blood", case_id, cps, fixture_digest),
            "classicuo": _stream("classicuo", case_id, cps, fixture_digest),
        }
    if case_id == "drag-gold-reject":
        base = _with(base, ui__containers={"backpack": {"gold": 250, "item_count": 1}})
        grabbed = _with(base, input__pointer_down=True, input__left_down=True, view__pointer_x=420, view__pointer_y=300)
        dragging = _with(
            grabbed,
            input__dragging=True,
            input__pointer_x=560,
            input__pointer_y=320,
            view__pointer_x=560,
            view__pointer_y=320,
            input__held_item={"alias": "gold", "graphic": 0x0EED, "amount": 250, "container": "backpack"},
            ui__containers={"backpack": {"gold": 0, "item_count": 0}},
        )
        pick_act = {"action": "pick_up", "entity": "gold", "amount": 250}
        drop_act = {"action": "drop", "entity": "gold", "x": 300, "y": 210, "z": 0, "slot": 0, "container": "backpack"}
        rejected = _with(
            dragging,
            input__pointer_down=False,
            input__left_down=False,
            input__dragging=False,
            input__held_item=None,
            ui__containers={"backpack": {"gold": 250, "item_count": 1}},
        )
        cps = [
            {"checkpoint": "start", "state": base, "actions": []},
            {"checkpoint": "grabbed", "state": grabbed, "actions": []},
            {"checkpoint": "dragging", "state": dragging, "actions": [pick_act]},
            {"checkpoint": "drop_rejected", "state": rejected, "actions": [pick_act, drop_act]},
        ]
        return {
            "blood": _stream("blood", case_id, cps, fixture_digest),
            "classicuo": _stream("classicuo", case_id, cps, fixture_digest),
        }
    if case_id == "walk-turn-correction":
        step_state = _with(base, player__x=3311, input__pointer_down=False, input__left_down=False)
        walk_act = {"action": "walk", "direction": 2, "sequence": 0, "fast_walk": 0}
        turn_state = _with(step_state, player__x=3312)
        corrected = _with(turn_state, player__x=3312, player__y=910, player__direction=2, tick=3)
        recovered = _with(corrected, tick=4)
        cps = [
            {"checkpoint": "start", "state": base, "actions": []},
            {"checkpoint": "step_requested", "state": step_state, "actions": [walk_act]},
            {"checkpoint": "turned", "state": turn_state, "actions": [walk_act]},
            {"checkpoint": "corrected", "state": corrected, "actions": [walk_act]},
            {"checkpoint": "recovered", "state": recovered, "actions": [walk_act]},
        ]
        return {
            "blood": _stream("blood", case_id, cps, fixture_digest),
            "classicuo": _stream("classicuo", case_id, cps, fixture_digest),
        }
    raise KeyError(case_id)


def write_mock_examples(root, cases_root) -> dict[str, Path]:
    root = Path(root)
    out = {}
    for case_id in CASE_BUILDERS:
        bundle = load_bundle(Path(cases_root) / case_id, require_complete=True)
        streams = mock_streams(case_id, fixture_digest=bundle["fixture_digest"])
        for side, doc in streams.items():
            target = root / case_id / side
            target.mkdir(parents=True, exist_ok=True)
            (target / "stream.json").write_text(
                json.dumps(doc, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            out[f"{case_id}/{side}"] = target / "stream.json"
    return out
