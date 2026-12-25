"""Detector implementations bound to checkpoints and audit cases."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

from adapter import Blocked, CheckpointData, ScenarioContext
from detectors import (
    CHAT_MIN_CARET_PIXELS,
    CHAT_MIN_GLYPHS,
    HEALTH_FILL_INSET,
    HEALTH_TRACK_GRAPHIC,
    ITEM_PREVIEW_MIN_PIXELS,
    badge_rect,
    check_probe_expectations,
    compare_exact,
    contains_rect,
    crop_rect,
    detect_chat_caret,
    detect_chat_cleared,
    detect_chat_glyphs,
    detect_health_fill,
    detect_item_preview,
    detect_target_crosshair,
    health_evidence_images,
    load_rgba,
    measure_chat_region,
    measure_held_item,
    measure_health_fill,
    measure_target_crosshair,
    Outcome,
)


def _write_crop(run_dir: Path, cp_name: str, check_id: str, name: str, image: Image.Image) -> str:
    rel = f"checks/{cp_name}/{check_id}/{name}.png"
    path = run_dir / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, compress_level=1)
    return rel


def _diff_image(a: Image.Image, b: Image.Image, threshold: int = 0) -> Image.Image:
    diff = ImageChops.difference(a.convert("RGBA"), b.convert("RGBA")).convert("RGB")
    if threshold:
        diff = diff.point(lambda v: 255 if v > threshold else 0)
    highlight = Image.new("RGBA", a.size, (16, 16, 16, 255))
    highlight.paste(diff.convert("RGBA"), mask=diff.convert("L"))
    return highlight


def _obs(cp: CheckpointData) -> dict:
    return cp.observation["observation"]


def _nodes(cp: CheckpointData) -> list[dict]:
    return _obs(cp).get("nodes", [])


def _node_by_key(cp: CheckpointData, key: str) -> dict | None:
    for node in _nodes(cp):
        if node.get("key") == key:
            return node
    return None


def _node_by_ref(cp: CheckpointData, ref: str | None) -> dict | None:
    if not ref:
        return None
    for node in _nodes(cp):
        if node.get("ref") == ref:
            return node
    return None


def _node_by_id(cp: CheckpointData, node_id) -> dict | None:
    for node in _nodes(cp):
        if node.get("id") == node_id:
            return node
    return None


def _ancestor_keys(cp: CheckpointData, node: dict | None) -> list[str]:
    keys = []
    nodes = {n["id"]: n for n in _nodes(cp)}
    current = node
    while current:
        if current.get("key"):
            keys.append(current["key"])
        current = nodes.get(current.get("parent"))
    return keys


def _windows(cp: CheckpointData, gump_type: str | None = None) -> list[dict]:
    result = []
    for node in _nodes(cp):
        if node.get("role") != "window" or not node.get("visible"):
            continue
        if gump_type is not None and node.get("gump_type") != gump_type:
            continue
        result.append(node)
    return result


def _events_after(cp: CheckpointData, seq_exclusive: int) -> list[dict]:
    return [e for e in cp.events if e.get("seq", 0) > seq_exclusive]


def _start_seq(ctx: ScenarioContext) -> int:
    return ctx.start_event_count


def _marker(ctx: ScenarioContext, params: dict) -> int:
    name = params.get("marker_checkpoint")
    if name:
        cp = ctx.checkpoints.get(name)
        if cp is not None:
            return cp.events_cursor
    value = params.get("marker_cursor")
    return value if value is not None else _start_seq(ctx)


def _outgoing(events: list[dict], value: int | None = None) -> list[dict]:
    return [
        e
        for e in events
        if e.get("kind") == "outgoing" and (value is None or e.get("value") == value)
    ]


def _probe(cp: CheckpointData, x: int, y: int) -> dict | None:
    for probe in cp.picks:
        if probe.get("x") == x and probe.get("y") == y:
            return probe
    return None


def _rect(node: dict) -> list[int]:
    return [node["x"], node["y"], node["w"], node["h"]]


def _inside(rect, width: int, height: int) -> bool:
    x, y, w, h = rect
    return x >= 0 and y >= 0 and x + w <= width and y + h <= height


def _probe_evidence(run_dir: Path, cp: CheckpointData, check_id: str, points, expectations=None) -> list[str]:
    rels = []
    image = cp.images["full"].copy()
    draw = ImageDraw.Draw(image)
    by_point = {(p["x"], p["y"]): p for p in cp.picks}
    exp_by_point = {(e["x"], e["y"]): e for e in (expectations or [])}
    for x, y in points:
        probe = by_point.get((x, y), {})
        expected = exp_by_point.get((x, y), {})
        color = "#45e07c"
        if expected:
            if expected.get("ui_none") and probe.get("ui_key"):
                color = "#ff5a5a"
            elif "world_serial" in expected and probe.get("world_serial") != expected["world_serial"]:
                color = "#ff5a5a"
            elif "ui_key_prefix" in expected and not (probe.get("ui_key") or "").startswith(expected["ui_key_prefix"]):
                color = "#ff5a5a"
        draw.rectangle((x - 4, y - 4, x + 4, y + 4), outline=color, width=2)
    rel = f"checks/{cp.name}/{check_id}/probes.png"
    path = run_dir / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, compress_level=1)
    rels.append(rel)
    return rels


def _write_json_evidence(run_dir: Path, cp_name: str, check_id: str, name: str, data) -> str:
    rel = f"checks/{cp_name}/{check_id}/{name}.json"
    path = run_dir / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return rel


# ── Preconditions ───────────────────────────────────────────────────────────


def precondition_player_pick(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    x, y = check["params"]["x"], check["params"]["y"]
    player = _obs(cp).get("player")
    probe = _probe(cp, x, y)
    expected = {
        "player_present": True,
        "player_serial": ctx.state.get("player_serial"),
        "pick_point": [x, y],
        "world_serial_at_point": ctx.state.get("player_serial"),
    }
    actual = {
        "player_serial": player.get("serial") if player else None,
        "probe": probe,
        "player_screen": ctx.state.get("player_screen"),
    }
    passed = (
        bool(player)
        and player.get("serial") == ctx.state.get("player_serial")
        and probe is not None
        and probe.get("world_serial") == ctx.state.get("player_serial")
    )
    if not passed:
        return Outcome("blocked", expected, actual, reason="precondition_start_pixel_not_player", detail="starting pixel does not hit the player")
    return Outcome("pass", expected, actual)


def precondition_health_bar_present(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    bars = _windows(cp, "HealthBar")
    expected = {"health_bar_count": 1, "bar_rect": ctx.state.get("health_bar_rect"), "player_serial": ctx.state.get("player_serial")}
    actual = {
        "health_bar_count": len(bars),
        "bar_rects": [_rect(bar) for bar in bars],
        "player_serial": _obs(cp).get("player", {}).get("serial") if _obs(cp).get("player") else None,
    }
    passed = len(bars) == 1 and _rect(bars[0]) == ctx.state.get("health_bar_rect")
    if not passed:
        return Outcome("blocked", expected, actual, reason="precondition_health_bar_missing", detail="health bar subject missing or moved before health sweep")
    return Outcome("pass", expected, actual)


def precondition_target_fixture(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    expected = {
        "entities": {k: v for k, v in ctx.state.get("aliases", {}).items()},
        "gump_rect": ctx.state.get("gump_rect"),
        "start_pixel": check["params"].get("start_pixel"),
        "start_recipient": check["params"].get("start_recipient"),
    }
    entities = {e["serial"]: e for e in _obs(cp).get("entities", [])}
    aliases = ctx.state.get("aliases", {})
    missing = [name for name, serial in aliases.items() if serial not in entities]
    start_pixel = check["params"].get("start_pixel")
    probe = _probe(cp, start_pixel[0], start_pixel[1]) if start_pixel else None
    gump = _node_by_key(cp, "gump.7.34")
    actual = {
        "entities_present": {name: serial in entities for name, serial in aliases.items()},
        "missing": missing,
        "start_probe": probe,
        "gump_rect": _rect(gump) if gump else None,
        "pick_coverage": len(cp.picks),
    }
    problems = []
    if missing:
        problems.append("missing_entities")
    if gump is None or _rect(gump) != ctx.state.get("gump_rect"):
        problems.append("gump_missing_or_moved")
    if start_pixel is not None:
        if probe is None:
            problems.append("start_probe_missing")
        else:
            expected_rec = check["params"].get("start_recipient", {})
            if "ui_key_prefix" in expected_rec and not (probe.get("ui_key") or "").startswith(expected_rec["ui_key_prefix"]):
                problems.append("start_pixel_not_gump")
            if "world_serial" in expected_rec and probe.get("world_serial") != expected_rec["world_serial"]:
                problems.append("start_pixel_wrong_world")
    if problems:
        return Outcome("blocked", expected, {**actual, "problems": problems}, reason="precondition_target_fixture", detail=",".join(problems))
    return Outcome("pass", expected, actual)


def precondition_gold_item(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    expected = ctx.state.get("gold_precondition", {})
    nodes = {n.get("key"): n for n in _nodes(cp)}
    item_key = expected.get("item_key")
    item = nodes.get(item_key)
    inventory = ctx.client  # inventory read below
    from commands import execute

    inv = execute(ctx.client, "inventory", {"container": expected.get("container")}) if expected else []
    gold_children = [c for c in inv if c.get("serial") == expected.get("item_serial")]
    actual = {
        "item_node": {k: item.get(k) for k in ("key", "role", "x", "y", "w", "h", "px", "py", "actionable")} if item else None,
        "inventory_child": gold_children[0] if gold_children else None,
    }
    problems = []
    if item is None or not item.get("actionable"):
        problems.append("item_not_actionable")
    if not gold_children:
        problems.append("held_item_missing_from_inventory")
    else:
        if gold_children[0].get("amount") != expected.get("amount"):
            problems.append("amount_mismatch")
        if gold_children[0].get("container") != expected.get("container"):
            problems.append("parent_mismatch")
    if problems:
        return Outcome("blocked", expected, {**actual, "problems": problems}, reason="precondition_gold_item", detail=",".join(problems))
    return Outcome("pass", expected, actual)


def precondition_chat_ready(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    obs = _obs(cp)
    player = obs.get("player") or {}
    expected = {
        "screen": "in-game",
        "keyboard_owner": None,
        "player_start": ctx.state.get("player_start"),
        "chat_textbox_visible": False,
    }
    textboxes = [n for n in _nodes(cp) if n.get("role") == "textbox"]
    actual = {
        "screen": obs.get("screen"),
        "keyboard_owner": obs.get("keyboard_owner"),
        "player": {"x": player.get("x"), "y": player.get("y")},
        "visible_textboxes": [n.get("key") or n.get("ref") for n in textboxes if n.get("visible")],
    }
    passed = (
        obs.get("screen") == "in-game"
        and obs.get("keyboard_owner") is None
        and obs.get("assets") is True
    )
    if not passed:
        return Outcome("blocked", expected, actual, reason="precondition_chat_ready", detail="in-game world/chat precondition failed")
    return Outcome("pass", expected, actual)


def precondition_stacked_windows(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    a = _node_by_key(cp, "gump.7.34")
    b = _node_by_key(cp, "gump.8.35")
    expected = {"windows": ["gump.7.34", "gump.8.35"], "order": [1, 2], "b_above_a": True}
    actual = {
        "a": {k: a.get(k) for k in ("key", "x", "y", "w", "h", "order", "visible")} if a else None,
        "b": {k: b.get(k) for k in ("key", "x", "y", "w", "h", "order", "visible")} if b else None,
        "replies": [e for e in _events_after(cp, _start_seq(ctx)) if e.get("kind") == "gump-reply"],
    }
    passed = bool(a and b and a.get("order", 99) < b.get("order", -1))
    if not passed:
        return Outcome("blocked", expected, actual, reason="precondition_stacked_windows", detail="stacked windows missing or order invalid")
    return Outcome("pass", expected, actual)


# ── Drag player / health bar case ───────────────────────────────────────────


def bar_drag_preview(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    params = check["params"]
    obs = _obs(cp)
    bars = _windows(cp, "HealthBar")
    expected = {
        "visible_health_bars": 1,
        "pointer": params.get("pointer"),
        "left_down": True,
        "dragging_not_none": True,
        "pointer_inside_bar": True,
        "preview_visible": True,
    }
    actual = {"visible_health_bars": len(bars), "pointer": [obs.get("pointer_x"), obs.get("pointer_y")], "left_down": obs.get("left_down"), "dragging": obs.get("dragging")}
    problems = []
    if len(bars) != 1:
        problems.append("health_bar_preview_missing")
    else:
        bar = bars[0]
        rect = _rect(bar)
        actual["bar"] = {k: bar.get(k) for k in ("x", "y", "w", "h", "gump_type", "visible")}
        px, py = obs.get("pointer_x"), obs.get("pointer_y")
        if not (rect[0] <= px < rect[0] + rect[2] and rect[1] <= py < rect[1] + rect[3]):
            problems.append("pointer_outside_bar_preview")
        start = ctx.checkpoints.get("start")
        evidence = []
        if start is not None:
            box = (max(0, rect[0] - 8), max(0, rect[1] - 8), min(cp.images["full"].width, rect[0] + rect[2] + 8), min(cp.images["full"].height, rect[1] + rect[3] + 8))
            before = start.images["full"].crop(box).convert("RGBA")
            current = cp.images["full"].crop(box).convert("RGBA")
            diff = ImageChops.difference(before, current)
            changed = 0
            for pixel in diff.getdata():
                if pixel[0] > 0 or pixel[1] > 0 or pixel[2] > 0 or pixel[3] > 0:
                    changed += 1
            actual["preview_changed_pixels_vs_start"] = changed
            expected["min_changed_pixels_vs_start"] = 200
            if changed < 200:
                problems.append("preview_pixels_missing")
            evidence.append(_write_crop(run_dir, cp.name, check["check"], "before", before))
            evidence.append(_write_crop(run_dir, cp.name, check["check"], "actual", current))
            evidence.append(_write_crop(run_dir, cp.name, check["check"], "diff", _diff_image(before, current)))
            ui_crop = cp.images["ui"].crop(box).convert("RGBA")
            evidence.append(_write_crop(run_dir, cp.name, check["check"], "ui_layer", ui_crop))
        else:
            problems.append("start_evidence_missing")
        if obs.get("left_down") is not True:
            problems.append("pointer_not_down")
        if obs.get("dragging") is None:
            problems.append("bar_drag_not_active")
        outcome_evidence = evidence
    if len(bars) != 1:
        outcome_evidence = []
    if obs.get("left_down") is not True and "pointer_not_down" not in problems:
        problems.append("pointer_not_down")
    if obs.get("dragging") is None and "bar_drag_not_active" not in problems:
        problems.append("bar_drag_not_active")
    status = "pass" if not problems else "fail"
    return Outcome(status, expected, {**actual, "problems": problems}, evidence=outcome_evidence, detail=None if status == "pass" else ",".join(problems))


def bar_released_state(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    params = check["params"]
    obs = _obs(cp)
    bars = _windows(cp, "HealthBar")
    start_x, start_y = params["press"]
    end_x, end_y = params["end"]
    expected_rect = params.get("expected_rect") or [end_x - 60, end_y - 18, 145, 52]
    player_serial = ctx.state.get("player_serial")
    new_events = _events_after(cp, _start_seq(ctx))
    pickup = [
        e for e in new_events
        if e.get("kind") == "outgoing" and e.get("value") in (0x07, 0x09)
    ]
    gump_open_player = [
        e for e in new_events
        if e.get("kind") == "gump-open" and e.get("value") == player_serial
    ]
    expected = {
        "health_bar_count": 1,
        "bound_serial_event": player_serial,
        "held_item": None,
        "pickup_requests": 0,
        "bar_rect": expected_rect,
        "rect_tolerance_px": 1,
        "inside_viewport": True,
        "pointer_end_inside_bar": True,
    }
    actual = {
        "health_bar_count": len(bars),
        "gump_open_player_events": gump_open_player,
        "held_item": obs.get("held_item"),
        "pickup_requests": len(pickup),
        "bar_rects": [_rect(bar) for bar in bars],
    }
    problems = []
    if len(bars) != 1:
        problems.append("bar_count")
    else:
        bar = bars[0]
        rect = _rect(bar)
        actual["bar_rect"] = rect
        if len(rect) == 4 and any(abs(rect[i] - expected_rect[i]) > 1 for i in range(4)):
            problems.append("bar_offset")
        if not _inside(rect, obs["width"], obs["height"]):
            problems.append("bar_outside_viewport")
        if not (rect[0] <= end_x < rect[0] + rect[2] and rect[1] <= end_y < rect[1] + rect[3]):
            problems.append("pointer_end_outside_bar")
    if not gump_open_player:
        problems.append("bar_not_bound_to_player")
    if obs.get("held_item") is not None:
        problems.append("unexpected_held_item")
    if pickup:
        problems.append("pickup_request_sent")
    status = "pass" if not problems else "fail"
    return Outcome(status, expected, {**actual, "problems": problems}, detail=None if status == "pass" else ",".join(problems))


def bar_released_visible(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    obs = _obs(cp)
    bars = _windows(cp, "HealthBar")
    expected = {
        "health_bar_count": 1,
        "visible_bar_layer_fraction_min": 0.5,
        "changes_from_start_pixels_min": 200,
    }
    actual = {"health_bar_count": len(bars)}
    problems = []
    evidence = []
    if len(bars) != 1:
        problems.append("bar_count")
    else:
        bar = bars[0]
        rect = _rect(bar)
        actual["bar_rect"] = rect
        box = (max(0, rect[0]), max(0, rect[1]), min(cp.images["ui"].width, rect[0] + rect[2]), min(cp.images["ui"].height, rect[1] + rect[3]))
        ui_crop = cp.images["ui"].crop(box).convert("RGBA")
        full_crop = cp.images["full"].crop(box).convert("RGBA")
        alpha_pixels = sum(1 for p in ui_crop.getdata() if p[3] > 0)
        area = max(1, ui_crop.width * ui_crop.height)
        actual["visible_bar_layer_fraction"] = round(alpha_pixels / area, 4)
        if alpha_pixels / area < 0.5:
            problems.append("bar_not_visible_in_ui_layer")
        start = ctx.checkpoints.get("start")
        if start is not None:
            before = start.images["full"].crop(box).convert("RGBA")
            diff = ImageChops.difference(before, full_crop)
            changed = sum(1 for p in diff.getdata() if p[0] > 0 or p[1] > 0 or p[2] > 0 or p[3] > 0)
            actual["changed_pixels_vs_start"] = changed
            if changed < 200:
                problems.append("bar_changed_pixels_missing")
            evidence.append(_write_crop(run_dir, cp.name, check["check"], "before", before))
            evidence.append(_write_crop(run_dir, cp.name, check["check"], "diff", _diff_image(before, full_crop)))
        else:
            problems.append("start_evidence_missing")
        evidence.append(_write_crop(run_dir, cp.name, check["check"], "actual", full_crop))
        evidence.append(_write_crop(run_dir, cp.name, check["check"], "ui_layer", ui_crop))
        expected_img = Image.new("RGBA", full_crop.size, (20, 20, 20, 255))
        draw = ImageDraw.Draw(expected_img)
        draw.rectangle((0, 0, full_crop.width - 1, full_crop.height - 1), outline=(80, 240, 200, 255), width=2)
        evidence.append(_write_crop(run_dir, cp.name, check["check"], "expected", expected_img))
    status = "pass" if not problems else "fail"
    return Outcome(status, expected, {**actual, "problems": problems}, evidence=evidence, detail=None if status == "pass" else ",".join(problems))


def bar_targeting_state(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    obs = _obs(cp)
    cursor_id = check["params"]["cursor_id"]
    new_events = _events_after(cp, _start_seq(ctx))
    target_events = [e for e in new_events if e.get("kind") == "target" and e.get("value") == cursor_id]
    expected = {"target_cursor": cursor_id, "targeting": True, "target_event_cursor_id": cursor_id}
    actual = {
        "target_cursor": obs.get("target_cursor"),
        "targeting": obs.get("targeting"),
        "target_events": target_events,
        "cursor_events": [e for e in new_events if e.get("kind") == "cursor"][-6:],
    }
    problems = []
    if obs.get("target_cursor") != cursor_id:
        problems.append("target_cursor_not_active")
    if obs.get("targeting") is not True:
        problems.append("not_targeting")
    if not target_events:
        problems.append("target_event_missing")
    status = "pass" if not problems else "fail"
    return Outcome(status, expected, {**actual, "problems": problems}, detail=None if status == "pass" else ",".join(problems))


def bar_target_clicked(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    obs = _obs(cp)
    expected = {
        "target_cursor": None,
        "targeting": False,
        "last_packet": 0x6C,
        "outgoing_target_response": ">=1",
        "health_bar_count": 1,
    }
    targeting_cp = ctx.checkpoints.get("targeting")
    marker = targeting_cp.events_cursor if targeting_cp else _start_seq(ctx)
    outgoing_6c = [e for e in _events_after(cp, marker) if e.get("kind") == "outgoing" and e.get("value") == 0x6C]
    bars = _windows(cp, "HealthBar")
    actual = {
        "target_cursor": obs.get("target_cursor"),
        "targeting": obs.get("targeting"),
        "last_packet": obs.get("last_packet"),
        "outgoing_6c_after_targeting": outgoing_6c,
        "health_bar_count": len(bars),
        "cursor_events_after_targeting": [e for e in _events_after(cp, marker) if e.get("kind") == "cursor"][-6:],
    }
    problems = []
    if obs.get("target_cursor") is not None:
        problems.append("target_cursor_not_cleared")
    if obs.get("targeting") is not False:
        problems.append("targeting_not_cleared")
    if obs.get("last_packet") != 0x6C:
        problems.append("target_packet_not_sent")
    if not outgoing_6c:
        problems.append("outgoing_target_event_missing")
    if len(bars) != 1:
        problems.append("health_bar_missing_after_click")
    status = "pass" if not problems else "fail"
    return Outcome(status, expected, {**actual, "problems": problems}, detail=None if status == "pass" else ",".join(problems))


# ── Health update case ──────────────────────────────────────────────────────


def health_state(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    params = check["params"]
    obs = _obs(cp)
    player = obs.get("player") or {}
    bars = _windows(cp, "HealthBar")
    expected = {
        "hits": params["hits"],
        "max_hits": params["max_hits"],
        "hits_percentage": params["percent"],
        "health_bar_count": 1,
        "bar_rect": ctx.state.get("health_bar_rect"),
    }
    actual = {
        "hits": player.get("hits"),
        "max_hits": player.get("max_hits"),
        "hits_percentage": player.get("hits_percentage"),
        "health_bar_count": len(bars),
        "bar_rects": [_rect(bar) for bar in bars],
    }
    problems = []
    if actual["hits"] != expected["hits"] or actual["max_hits"] != expected["max_hits"]:
        problems.append("hp_state_mismatch")
    if actual["hits_percentage"] != expected["hits_percentage"]:
        problems.append("hp_percentage_mismatch")
    if len(bars) != 1 or _rect(bars[0]) != ctx.state.get("health_bar_rect"):
        problems.append("bar_missing_or_moved")
    status = "pass" if not problems else "fail"
    return Outcome(status, expected, {**actual, "problems": problems}, detail=None if status == "pass" else ",".join(problems))


def _health_track_node(cp: CheckpointData) -> dict | None:
    bars = _windows(cp, "HealthBar")
    if len(bars) != 1:
        return None
    bar_id = bars[0]["id"]
    candidates = [
        n
        for n in _nodes(cp)
        if n.get("parent") == bar_id
        and n.get("kind") == "GumpPicWithWidth"
        and n.get("graphic") == HEALTH_TRACK_GRAPHIC
        and n.get("visible")
    ]
    if not candidates:
        return None
    return sorted(candidates, key=lambda n: (n.get("y", 0), n.get("x", 0)))[0]


def health_fill(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    params = check["params"]
    obs = _obs(cp)
    track = _health_track_node(cp)
    evidence = []
    if track is None:
        return Outcome(
            "fail",
            {"track_node": "visible GumpPicWithWidth graphic 0x0806", "hits": params["hits"], "max_hits": params["max_hits"]},
            {"track_node": None, "problems": ["track_missing"]},
            detail="track_missing",
        )
    track_rect = _rect(track)
    bar = _windows(cp, "HealthBar")[0]
    expected = {
        "hits": params["hits"],
        "max_hits": params["max_hits"],
        "track_rect": track_rect,
        "bar_rect": ctx.state.get("health_bar_rect"),
        "inset_px": HEALTH_FILL_INSET,
        "tolerance_columns": 0,
        "full_ui_layers_agree": True,
    }
    outcome_full = detect_health_fill(cp.images["full"], track_rect, params["max_hits"], params["hits"])
    outcome_ui = detect_health_fill(cp.images["ui"], track_rect, params["max_hits"], params["hits"])
    problems = list(outcome_full.actual.get("problems", []))
    if outcome_full.status != "pass" or outcome_ui.status != "pass" or outcome_full.actual["columns"] != outcome_ui.actual["columns"]:
        if "layers_disagree" not in problems and outcome_full.actual["columns"] != outcome_ui.actual["columns"]:
            problems.append("layers_disagree")
    if _rect(bar) != ctx.state.get("health_bar_rect"):
        problems.append("bar_moved")
    if not _inside(track_rect, obs["width"], obs["height"]):
        problems.append("track_outside_viewport")
    images = health_evidence_images(cp.images["full"], track_rect, params["max_hits"], params["hits"])
    for name, image in images.items():
        evidence.append(_write_crop(run_dir, cp.name, check["check"], name, image))
    # UI-layer track crop for diagnosis.
    ui_crop = crop_rect(cp.images["ui"], track_rect)
    evidence.append(_write_crop(run_dir, cp.name, check["check"], "ui_track", ui_crop))
    actual = {
        "full": outcome_full.actual,
        "ui": outcome_ui.actual,
        "bar_rect": _rect(bar),
        "problems": problems,
    }
    status = "pass" if not problems else "fail"
    return Outcome(status, expected, actual, evidence=evidence, detail=None if status == "pass" else ",".join(problems))


# ── Target mobile behind gump / beside raised object ────────────────────────


def target_probe_matrix(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    expectations = check["params"]["expectations"]
    outcome = check_probe_expectations(cp.picks, expectations)
    evidence = _probe_evidence(run_dir, cp, check["check"], [(e["x"], e["y"]) for e in expectations], expectations)
    evidence.append(_write_json_evidence(run_dir, cp.name, check["check"], "probes", {"expectations": expectations, "probes": cp.picks}))
    return outcome


def target_hover_recipient(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    params = check["params"]
    obs = _obs(cp)
    x, y = params["point"]
    probe = _probe(cp, x, y)
    hover_owner = obs.get("hover_owner")
    owner = _node_by_ref(cp, hover_owner)
    expected = {
        "point": [x, y],
        "hover_ui_prefix": params.get("hover_ui_prefix"),
        "hover_owner_none": params.get("hover_owner_none", False),
        "world_serial": params.get("world_serial"),
        "ui_alpha_max": params.get("ui_alpha_max"),
    }
    actual = {
        "hover_owner": hover_owner,
        "hover_owner_key": owner.get("key") if owner else None,
        "hover_ancestor_keys": _ancestor_keys(cp, owner)[:4],
        "probe": probe,
        "pointer": [obs.get("pointer_x"), obs.get("pointer_y")],
    }
    problems = []
    if "hover_ui_prefix" in params:
        keys = _ancestor_keys(cp, owner)
        if not any(key.startswith(params["hover_ui_prefix"]) for key in keys):
            problems.append("hover_owner_wrong")
    if params.get("hover_owner_none") and hover_owner is not None:
        problems.append("hover_owned_by_ui")
    if probe is None:
        problems.append("probe_missing")
    else:
        if "world_serial" in params and probe.get("world_serial") != params["world_serial"]:
            problems.append("world_recipient_wrong")
        if "ui_alpha_max" in params and (probe.get("ui_alpha") or 0) > params["ui_alpha_max"]:
            problems.append("ui_pixel_not_transparent")
    evidence = _probe_evidence(run_dir, cp, check["check"], [(x, y)], [{"x": x, "y": y, **params}])
    pad = 28
    box = (max(0, x - pad), max(0, y - pad), min(cp.images["full"].width, x + pad + 1), min(cp.images["full"].height, y + pad + 1))
    evidence.append(_write_crop(run_dir, cp.name, check["check"], "full", cp.images["full"].crop(box)))
    evidence.append(_write_crop(run_dir, cp.name, check["check"], "ui_layer", cp.images["ui"].crop(box)))
    evidence.append(_write_crop(run_dir, cp.name, check["check"], "world_layer", cp.images["world"].crop(box)))
    status = "pass" if not problems else "fail"
    return Outcome(status, expected, {**actual, "problems": problems}, evidence=evidence, detail=None if status == "pass" else ",".join(problems))


def target_covered_consumed(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    params = check["params"]
    obs = _obs(cp)
    x, y = params["point"]
    probe = _probe(cp, x, y)
    cursor_id = params["cursor_id"]
    targeting_cp = ctx.checkpoints.get("targeting")
    marker = targeting_cp.events_cursor if targeting_cp else _start_seq(ctx)
    outgoing_6c = [e for e in _events_after(cp, marker) if e.get("kind") == "outgoing" and e.get("value") == 0x6C]
    gump_present = _node_by_key(cp, "gump.7.34") is not None
    expected = {
        "point": [x, y],
        "topmost_recipient": "gump.7.34",
        "targeting": True,
        "target_cursor": cursor_id,
        "outgoing_target_responses": 0,
        "gump_still_present": True,
        "ui_alpha_min": 255,
    }
    actual = {
        "probe": probe,
        "targeting": obs.get("targeting"),
        "target_cursor": obs.get("target_cursor"),
        "outgoing_6c_after_targeting": outgoing_6c,
        "gump_present": gump_present,
    }
    problems = []
    if probe is None or not (probe.get("ui_key") or "").startswith("gump.7.34"):
        problems.append("click_not_consumed_by_gump")
    if probe is not None and (probe.get("ui_alpha") or 0) < 255:
        problems.append("gump_pixel_not_opaque")
    if obs.get("targeting") is not True or obs.get("target_cursor") != cursor_id:
        problems.append("targeting_changed_by_covered_click")
    if outgoing_6c:
        problems.append("covered_click_sent_target_response")
    if not gump_present:
        problems.append("gump_closed_by_covered_click")
    evidence = _probe_evidence(run_dir, cp, check["check"], [(x, y)], [{"x": x, "y": y, "ui_key_prefix": "gump.7.34"}])
    pad = 24
    box = (max(0, x - pad), max(0, y - pad), min(cp.images["full"].width, x + pad + 1), min(cp.images["full"].height, y + pad + 1))
    evidence.append(_write_crop(run_dir, cp.name, check["check"], "actual", cp.images["full"].crop(box)))
    status = "pass" if not problems else "fail"
    return Outcome(status, expected, {**actual, "problems": problems}, evidence=evidence, detail=None if status == "pass" else ",".join(problems))


def target_selected(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    params = check["params"]
    obs = _obs(cp)
    x, y = params["point"]
    probe = _probe(cp, x, y)
    marker = _marker(ctx, params)
    outgoing_6c = [e for e in _events_after(cp, marker) if e.get("kind") == "outgoing" and e.get("value") == 0x6C]
    expected = {
        "point": [x, y],
        "target_cursor": None,
        "targeting": False,
        "last_packet": 0x6C,
        "last_target_serial": params.get("expected_serial"),
        "outgoing_target_responses": ">=1",
        "world_serial_at_click": params.get("expected_world_serial"),
        "ui_at_click": "none",
    }
    actual = {
        "target_cursor": obs.get("target_cursor"),
        "targeting": obs.get("targeting"),
        "last_packet": obs.get("last_packet"),
        "last_target_serial": obs.get("last_target"),
        "outgoing_6c_after_marker": outgoing_6c,
        "probe": probe,
    }
    problems = []
    if obs.get("target_cursor") is not None or obs.get("targeting") is not False:
        problems.append("targeting_not_cleared")
    if obs.get("last_packet") != 0x6C:
        problems.append("target_packet_not_sent")
    if "expected_serial" in params and params["expected_serial"] is not None:
        if obs.get("last_target") != params["expected_serial"]:
            problems.append("wrong_target_serial")
    if not outgoing_6c:
        problems.append("outgoing_target_event_missing")
    if probe is None:
        problems.append("probe_missing")
    else:
        if probe.get("ui_key"):
            problems.append("click_not_routed_to_world")
        if "expected_world_serial" in params and params["expected_world_serial"] is not None:
            if probe.get("world_serial") != params["expected_world_serial"]:
                problems.append("visible_world_recipient_mismatch")
    evidence = _probe_evidence(run_dir, cp, check["check"], [(x, y)])
    pad = 24
    box = (max(0, x - pad), max(0, y - pad), min(cp.images["full"].width, x + pad + 1), min(cp.images["full"].height, y + pad + 1))
    evidence.append(_write_crop(run_dir, cp.name, check["check"], "actual", cp.images["full"].crop(box)))
    evidence.append(_write_crop(run_dir, cp.name, check["check"], "world_layer", cp.images["world"].crop(box)))
    status = "pass" if not problems else "fail"
    return Outcome(status, expected, {**actual, "problems": problems}, evidence=evidence, detail=None if status == "pass" else ",".join(problems))


def target_crosshair(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    params = check["params"]
    obs = _obs(cp)
    pointer = (obs.get("pointer_x"), obs.get("pointer_y"))
    expected_present = params["expected_present"]
    outcome = detect_target_crosshair(cp.images["ui"], pointer, expected_present)
    pad = 24
    x, y = pointer
    box = (max(0, x - pad), max(0, y - pad), min(cp.images["ui"].width, x + pad + 1), min(cp.images["ui"].height, y + pad + 1))
    actual_crop = cp.images["ui"].crop(box).convert("RGBA")
    expected_img = Image.new("RGBA", actual_crop.size, (0, 0, 0, 0))
    if expected_present:
        draw = ImageDraw.Draw(expected_img)
        ox, oy = x - box[0], y - box[1]
        for dx, dy, w, h in [(-16, -1, 7, 2), (10, -1, 7, 2), (-1, -16, 2, 7), (-1, 10, 2, 7)]:
            draw.rectangle((ox + dx, oy + dy, ox + dx + w - 1, oy + dy + h - 1), fill=(156, 233, 255, 255))
    diff = _diff_image(expected_img, actual_crop)
    evidence = [
        _write_crop(run_dir, cp.name, check["check"], "expected", expected_img),
        _write_crop(run_dir, cp.name, check["check"], "actual", actual_crop),
        _write_crop(run_dir, cp.name, check["check"], "diff", diff),
    ]
    return Outcome(outcome.status, outcome.expected, outcome.actual, evidence=evidence, detail=outcome.detail)


def target_targeting_state(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    params = check["params"]
    obs = _obs(cp)
    cursor_id = params.get("cursor_id")
    events = _events_after(cp, _marker(ctx, params))
    target_events = [e for e in events if e.get("kind") == "target"]
    expected = {
        "targeting": True,
        "target_cursor": cursor_id,
        "target_event_cursor_id": cursor_id,
        "pointer": params.get("pointer"),
    }
    actual = {
        "targeting": obs.get("targeting"),
        "target_cursor": obs.get("target_cursor"),
        "pointer": [obs.get("pointer_x"), obs.get("pointer_y")],
        "target_events": target_events[-8:],
    }
    problems = []
    if obs.get("targeting") is not True:
        problems.append("not_targeting")
    if cursor_id is not None and obs.get("target_cursor") != cursor_id:
        problems.append("target_cursor_not_active")
    if cursor_id is not None and not any(e.get("value") == cursor_id for e in target_events):
        problems.append("target_event_missing")
    if "pointer" in params and actual["pointer"] != params["pointer"]:
        problems.append("pointer_mismatch")
    status = "pass" if not problems else "fail"
    return Outcome(status, expected, {**actual, "problems": problems}, detail=None if status == "pass" else ",".join(problems))


def target_cancelled_state(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    params = check["params"]
    obs = _obs(cp)
    reference = ctx.checkpoints.get(params.get("last_target_checkpoint", "target_ground"))
    expected_last = reference.observation["observation"].get("last_target") if reference else params.get("expected_last_target")
    expected = {
        "targeting": False,
        "target_cursor": None,
        "last_target_serial_unchanged": expected_last,
        "pointer": params.get("pointer"),
    }
    actual = {
        "targeting": obs.get("targeting"),
        "target_cursor": obs.get("target_cursor"),
        "last_target": obs.get("last_target"),
        "last_packet": obs.get("last_packet"),
        "pointer": [obs.get("pointer_x"), obs.get("pointer_y")],
    }
    problems = []
    if obs.get("targeting") is not False:
        problems.append("targeting_not_cancelled")
    if obs.get("target_cursor") is not None:
        problems.append("target_cursor_not_cleared")
    if expected_last is not None and obs.get("last_target") != expected_last:
        problems.append("last_target_changed_by_cancel")
    if "pointer" in params and actual["pointer"] != params["pointer"]:
        problems.append("pointer_mismatch")
    status = "pass" if not problems else "fail"
    return Outcome(status, expected, {**actual, "problems": problems}, detail=None if status == "pass" else ",".join(problems))


def target_cursor_selection(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    params = check["params"]
    new_events = _events_after(cp, _marker(ctx, params))
    cursor_events = [e for e in new_events if e.get("kind") == "cursor"]
    expected_values = params.get("expected_cursor_values")
    expected = {
        "cursor_event_kind": "cursor",
        "expected_cursor_values": expected_values,
        "cursor_selection_observed": True,
    }
    actual = {"cursor_events": cursor_events[-12:], "values": [e.get("value") for e in cursor_events]}
    problems = []
    if not cursor_events:
        problems.append("cursor_selection_event_missing")
    if expected_values:
        if not any(e.get("value") in expected_values for e in cursor_events):
            problems.append("expected_cursor_value_missing")
    if params.get("forbid_values"):
        if any(e.get("value") in params["forbid_values"] for e in cursor_events):
            problems.append("forbidden_cursor_value_present")
    status = "pass" if not problems else "fail"
    return Outcome(status, expected, {**actual, "problems": problems}, detail=None if status == "pass" else ",".join(problems))


def cursor_appearance_unverified(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    return Outcome(
        "blocked",
        expected={"cursor_appearance": "cursor-inclusive capture"},
        actual={"available_capture": "renderer frame without AppKit cursor pixels"},
        reason="cursor_appearance_unverified",
        detail=(
            "AppKit cursor pixels are absent from renderer captures and the debug API has no "
            "cursor-inclusive capture surface; cursor selection is checked via events only"
        ),
    )


# ── Gold drag case ──────────────────────────────────────────────────────────


def gold_held_state(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    params = check["params"]
    obs = _obs(cp)
    held = obs.get("held_item")
    drop = obs.get("drop_target")
    expected = params["expected"]
    actual = {
        "held_item": held,
        "drop_target": drop,
        "left_down": obs.get("left_down"),
        "pointer": [obs.get("pointer_x"), obs.get("pointer_y")],
    }
    problems = []
    if expected.get("held") is not None:
        if not held:
            problems.append("held_item_missing")
        else:
            for field in ("serial", "amount", "container", "graphic"):
                if field in expected["held"] and held.get(field) != expected["held"][field]:
                    problems.append(f"held_{field}_mismatch")
    elif held is not None:
        problems.append("held_item_unexpected")
    if "left_down" in expected and obs.get("left_down") != expected["left_down"]:
        problems.append("left_down_mismatch")
    if "drop_target_serial" in expected:
        if expected["drop_target_serial"] is None:
            if drop is not None:
                problems.append("unexpected_drop_target")
        elif not drop or drop.get("serial") != expected["drop_target_serial"]:
            problems.append("drop_target_mismatch")
    if "pointer" in expected and [obs.get("pointer_x"), obs.get("pointer_y")] != expected["pointer"]:
        problems.append("pointer_mismatch")
    status = "pass" if not problems else "fail"
    return Outcome(status, expected, {**actual, "problems": problems}, detail=None if status == "pass" else ",".join(problems))


def _item_preview_evidence(run_dir: Path, cp: CheckpointData, check_id: str, pointer) -> list[str]:
    ui = cp.images["ui"]
    pad = 26
    x, y = pointer
    box = (max(0, x - pad), max(0, y - pad), min(ui.width, x + pad + 1), min(ui.height, y + pad + 1))
    actual = ui.crop(box).convert("RGBA")
    expected = Image.new("RGBA", actual.size, (18, 18, 18, 255))
    draw = ImageDraw.Draw(expected)
    ox, oy = x - box[0], y - box[1]
    bx, by, bw, bh = badge_rect(pointer)
    draw.rectangle((bx - box[0], by - box[1], bx + bw - 1 - box[0], by + bh - 1 - box[1]), outline=(255, 80, 80, 255))
    draw.rectangle((ox - 6, oy - 6, ox + 6, oy + 6), outline=(90, 230, 140, 255))
    diff = _diff_image(expected, actual)
    return [
        _write_crop(run_dir, cp.name, check_id, "expected", expected),
        _write_crop(run_dir, cp.name, check_id, "actual", actual),
        _write_crop(run_dir, cp.name, check_id, "diff", diff),
    ]


def gold_item_preview(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    params = check["params"]
    pointer = tuple(params["pointer"])
    outcome = detect_item_preview(cp.images["ui"], pointer, params.get("min_pixels", ITEM_PREVIEW_MIN_PIXELS))
    evidence = _item_preview_evidence(run_dir, cp, check["check"], pointer)
    if params.get("compare_previous"):
        prev = ctx.checkpoints.get(params["compare_previous"])
        prev_pointer = tuple(params["previous_pointer"])
        if prev is not None:
            prev_m = measure_held_item(prev.images["ui"], prev_pointer)
            cur_m = measure_held_item(cp.images["ui"], pointer)
            expected_delta = [pointer[0] - prev_pointer[0], pointer[1] - prev_pointer[1]]
            actual_delta = None
            if prev_m["centroid"] and cur_m["centroid"]:
                actual_delta = [
                    round(cur_m["centroid"][0] - prev_m["centroid"][0], 2),
                    round(cur_m["centroid"][1] - prev_m["centroid"][1], 2),
                ]
            extra_problems = []
            if actual_delta is None or any(abs(actual_delta[i] - expected_delta[i]) > params.get("delta_tolerance", 2.0) for i in (0, 1)):
                extra_problems.append("item_did_not_follow_pointer")
            if extra_problems:
                outcome.status = "fail"
                outcome.actual = {**outcome.actual, "problems": [*outcome.actual.get("problems", []), *extra_problems], "expected_centroid_delta": expected_delta, "actual_centroid_delta": actual_delta, "centroid_delta_tolerance": params.get("delta_tolerance", 2.0)}
                outcome.detail = ",".join(outcome.actual["problems"])
            else:
                outcome.actual = {**outcome.actual, "expected_centroid_delta": expected_delta, "actual_centroid_delta": actual_delta}
    return Outcome(outcome.status, outcome.expected, outcome.actual, evidence=evidence, detail=outcome.detail)


def gold_no_ghost(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    params = check["params"]
    pointer = tuple(params["pointer"])
    max_alpha_pixels = params.get("max_alpha_pixels", 0)
    ui = cp.images["ui"]
    pad = 26
    x, y = pointer
    box = (max(0, x - pad), max(0, y - pad), min(ui.width, x + pad + 1), min(ui.height, y + pad + 1))
    crop = ui.crop(box).convert("RGBA")
    alpha_pixels = sum(1 for p in crop.getdata() if p[3] > 0)
    expected = {"pointer": list(pointer), "max_alpha_pixels": max_alpha_pixels, "ghost_absent": True}
    actual = {"alpha_pixels": alpha_pixels, "bbox": crop.split()[3].getbbox()}
    problems = []
    if alpha_pixels > max_alpha_pixels:
        problems.append("ghost_pixels_remain")
    evidence = [
        _write_crop(run_dir, cp.name, check["check"], "actual", crop),
    ]
    status = "pass" if not problems else "fail"
    return Outcome(status, expected, {**actual, "problems": problems}, evidence=evidence, detail=None if status == "pass" else ",".join(problems))


def gold_inventory_state(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    params = check["params"]
    from commands import execute

    obs = _obs(cp)
    expected = params["expected"]
    parent = expected.get("parent")
    item_serial = expected.get("item_serial")
    inv = execute(ctx.client, "inventory", {"container": parent}) if parent else []
    found = next((row for row in inv if row.get("serial") == item_serial), None)
    new_events = _events_after(cp, _start_seq(ctx))
    drop_out = _outgoing(new_events, 0x08)
    expected_state = {
        **expected,
        "drop_outgoing_count": params.get("drop_outgoing_count"),
        "held_item": None if expected.get("held_none") else "unchanged",
    }
    actual = {
        "held_item": obs.get("held_item"),
        "inventory_item": found,
        "inventory_children": [row.get("serial") for row in inv],
        "drop_outgoing_count": len(drop_out),
        "container_window_present": _node_by_key(cp, f"container.{parent}") is not None if parent else None,
    }
    problems = []
    if expected.get("held_none") and obs.get("held_item") is not None:
        problems.append("held_item_remains")
    if expected.get("present_in_parent"):
        if not found:
            problems.append("item_not_in_parent")
        else:
            if "amount" in expected and found.get("amount") != expected["amount"]:
                problems.append("amount_mismatch")
            if "container" in expected and found.get("container") != expected["container"]:
                problems.append("parent_mismatch")
    elif expected.get("present_in_parent") is False and found is not None:
        problems.append("item_still_in_parent")
    if params.get("drop_outgoing_count") is not None and len(drop_out) != params["drop_outgoing_count"]:
        problems.append("drop_packet_count_mismatch")
    if "item_node_restored_key" in params:
        node = _node_by_key(cp, params["item_node_restored_key"])
        actual["item_node"] = {k: node.get(k) for k in ("key", "visible", "x", "y", "w", "h")} if node else None
        if node is None or not node.get("visible"):
            problems.append("item_visual_not_restored")
        elif "item_node_rect" in params and _rect(node) != params["item_node_rect"]:
            problems.append("item_visual_moved")
    status = "pass" if not problems else "fail"
    return Outcome(status, expected_state, {**actual, "problems": problems}, detail=None if status == "pass" else ",".join(problems))


# ── Chat case ───────────────────────────────────────────────────────────────


def _chat_textbox(cp: CheckpointData, key: str | None = None) -> dict | None:
    candidates = [n for n in _nodes(cp) if n.get("role") == "textbox"]
    if key:
        for node in candidates:
            if node.get("key") == key:
                return node
    return candidates[0] if candidates else None


def _chat_rect(cp: CheckpointData, ctx: ScenarioContext) -> list[int] | None:
    node = _chat_textbox(cp)
    if node is not None:
        return _rect(node)
    return ctx.state.get("chat_rect")


def chat_focused_state(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    obs = _obs(cp)
    node = _chat_textbox(cp)
    expected = {
        "keyboard_owner": "non-null",
        "textbox_visible": True,
        "textbox_focused": True,
        "textbox_editable": True,
        "inside_viewport": True,
    }
    actual = {
        "keyboard_owner": obs.get("keyboard_owner"),
        "textbox": {k: node.get(k) for k in ("key", "ref", "x", "y", "w", "h", "visible", "focused", "editable", "role", "value")} if node else None,
    }
    problems = []
    if not obs.get("keyboard_owner"):
        problems.append("no_keyboard_focus")
    if node is None or not node.get("visible") or not node.get("focused") or not node.get("editable"):
        problems.append("textbox_not_focused_visible")
    if node is not None:
        if not _inside(_rect(node), obs["width"], obs["height"]):
            problems.append("textbox_outside_viewport")
        if obs.get("keyboard_owner") != node.get("ref"):
            problems.append("keyboard_owner_not_textbox")
    status = "pass" if not problems else "fail"
    return Outcome(status, expected, {**actual, "problems": problems}, detail=None if status == "pass" else ",".join(problems))


def chat_focus_feedback(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    rect = _chat_rect(cp, ctx)
    if not rect:
        return Outcome("fail", {"caret_inside_input": True}, {"problems": ["textbox_rect_missing"]}, detail="textbox_rect_missing")
    ctx.state["chat_rect"] = list(rect)
    focus_outcome = detect_chat_caret(cp.images["ui"], rect)
    measured = measure_chat_region(cp.images["ui"], rect)
    box = (rect[0], rect[1], rect[0] + rect[2], rect[1] + rect[3])
    crop = cp.images["ui"].crop(box).convert("RGBA")
    evidence = [
        _write_crop(run_dir, cp.name, check["check"], "actual", crop),
        _write_json_evidence(run_dir, cp.name, check["check"], "measurements", measured),
    ]
    expected = {"textbox_rect": rect, "caret_pixels": f">={CHAT_MIN_CARET_PIXELS}", "caret_inside_input": True, "focus_background_present": True}
    actual = {**measured, "caret": focus_outcome.actual}
    problems = list(focus_outcome.actual.get("problems", []))
    if measured["alpha_pixels"] == 0:
        problems.append("focus_feedback_missing")
    status = "pass" if not problems else "fail"
    return Outcome(status, expected, {**actual, "problems": problems}, evidence=evidence, detail=None if status == "pass" else ",".join(problems))


def chat_typed_state(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    obs = _obs(cp)
    node = _chat_textbox(cp)
    player = obs.get("player") or {}
    start_player = ctx.state.get("player_start") or {}
    new_events = _events_after(cp, _start_seq(ctx))
    walk = [e for e in new_events if e.get("kind") == "walk-request"]
    expected = {
        "keyboard_owner": "non-null",
        "textbox_focused": True,
        "player_position": start_player,
        "walk_requests": 0,
    }
    actual = {
        "keyboard_owner": obs.get("keyboard_owner"),
        "textbox": {k: node.get(k) for k in ("key", "visible", "focused", "editable")} if node else None,
        "player": {"x": player.get("x"), "y": player.get("y")},
        "walk_requests": walk,
    }
    problems = []
    if not obs.get("keyboard_owner"):
        problems.append("focus_lost_while_typing")
    if node is None or not node.get("focused"):
        problems.append("textbox_not_focused")
    if start_player and (player.get("x"), player.get("y")) != (start_player.get("x"), start_player.get("y")):
        problems.append("player_moved_while_typing")
    if walk:
        problems.append("walk_request_while_typing")
    status = "pass" if not problems else "fail"
    return Outcome(status, expected, {**actual, "problems": problems}, detail=None if status == "pass" else ",".join(problems))


def chat_glyphs(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    rect = _chat_rect(cp, ctx)
    focused = ctx.checkpoints.get("focused")
    if not rect or focused is None:
        return Outcome("fail", {"typed_glyphs": True}, {"problems": ["chat_baseline_missing"]}, detail="chat_baseline_missing")
    outcome = detect_chat_glyphs(cp.images["ui"], focused.images["ui"], rect)
    box = (rect[0], rect[1], rect[0] + rect[2], rect[1] + rect[3])
    typed_crop = cp.images["ui"].crop(box).convert("RGBA")
    baseline_crop = focused.images["ui"].crop(box).convert("RGBA")
    diff = _diff_image(baseline_crop, typed_crop)
    evidence = [
        _write_crop(run_dir, cp.name, check["check"], "expected_empty_input", baseline_crop),
        _write_crop(run_dir, cp.name, check["check"], "actual_typed_input", typed_crop),
        _write_crop(run_dir, cp.name, check["check"], "diff", diff),
        _write_json_evidence(run_dir, cp.name, check["check"], "measurements", outcome.actual),
    ]
    return Outcome(outcome.status, outcome.expected, outcome.actual, evidence=evidence, detail=outcome.detail)


def chat_caret(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    rect = _chat_rect(cp, ctx)
    if not rect:
        return Outcome("fail", {"caret_inside_input": True}, {"problems": ["textbox_rect_missing"]}, detail="textbox_rect_missing")
    outcome = detect_chat_caret(cp.images["ui"], rect)
    focused = ctx.checkpoints.get("focused")
    expected = {**outcome.expected, "caret_moved_with_text": True}
    actual = dict(outcome.actual)
    problems = list(outcome.actual.get("problems", []))
    if focused is not None:
        earlier = measure_chat_region(focused.images["ui"], rect)
        actual["focused_caret_bbox"] = earlier["caret_bbox"]
        if outcome.actual["caret_bbox"] and earlier["caret_bbox"]:
            if outcome.actual["caret_bbox"][0] <= earlier["caret_bbox"][0]:
                problems.append("caret_not_at_text_end")
        else:
            problems.append("caret_bbox_missing")
    box = (rect[0], rect[1], rect[0] + rect[2], rect[1] + rect[3])
    crop = cp.images["ui"].crop(box).convert("RGBA")
    evidence = [_write_crop(run_dir, cp.name, check["check"], "actual", crop)]
    status = "pass" if not problems else "fail"
    return Outcome(status, expected, {**actual, "problems": problems}, evidence=evidence, detail=None if status == "pass" else ",".join(problems))


def chat_submitted_state(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    obs = _obs(cp)
    new_events = _events_after(cp, _start_seq(ctx))
    outgoing = _outgoing(new_events, 0xAD)
    walk = [e for e in new_events if e.get("kind") == "walk-request"]
    player = obs.get("player") or {}
    start_player = ctx.state.get("player_start") or {}
    textboxes = [n for n in _nodes(cp) if n.get("role") == "textbox" and n.get("visible")]
    expected = {
        "outgoing_chat_messages": 1,
        "keyboard_owner": None,
        "visible_textboxes": 0,
        "walk_requests": 0,
        "player_position": start_player,
    }
    actual = {
        "outgoing_0xAD": outgoing,
        "outgoing_0xAD_count": len(outgoing),
        "keyboard_owner": obs.get("keyboard_owner"),
        "visible_textboxes": [n.get("key") or n.get("ref") for n in textboxes],
        "walk_requests": walk,
        "player": {"x": player.get("x"), "y": player.get("y")},
        "last_packet": obs.get("last_packet"),
    }
    problems = []
    if len(outgoing) != 1:
        problems.append("outgoing_message_count")
    if obs.get("keyboard_owner") is not None:
        problems.append("focus_not_cleared")
    if textboxes:
        problems.append("textbox_still_visible")
    if walk:
        problems.append("walk_request_on_submit")
    if start_player and (player.get("x"), player.get("y")) != (start_player.get("x"), start_player.get("y")):
        problems.append("player_moved_on_submit")
    status = "pass" if not problems else "fail"
    return Outcome(status, expected, {**actual, "problems": problems}, detail=None if status == "pass" else ",".join(problems))


def chat_submitted_cleared(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    rect = _chat_rect(cp, ctx)
    if not rect:
        return Outcome("fail", {"cleared": True}, {"problems": ["textbox_rect_missing"]}, detail="textbox_rect_missing")
    outcome = detect_chat_cleared(cp.images["ui"], rect)
    box = (rect[0], rect[1], rect[0] + rect[2], rect[1] + rect[3])
    crop = cp.images["ui"].crop(box).convert("RGBA")
    evidence = [_write_crop(run_dir, cp.name, check["check"], "actual", crop)]
    return Outcome(outcome.status, outcome.expected, outcome.actual, evidence=evidence, detail=outcome.detail)


def chat_text_value_gap(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    return Outcome(
        "blocked",
        expected={"typed_text_observable": True, "text": check["params"].get("text")},
        actual={"textbox_node_value": (_chat_textbox(cp) or {}).get("value")},
        reason="chat_text_value_not_exposed",
        detail=(
            "debug observation does not expose non-login editable label text: DebugNode.name "
            "is empty for Base textbox labels and client.enrich maps value to that empty name; "
            "glyph pixels + outgoing 0xAD count are checked instead"
        ),
    )


# ── Stacked windows / resize case ───────────────────────────────────────────


def resize_viewport(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    params = check["params"]
    obs = _obs(cp)
    expected = {
        "requested": {"width": params["width"], "height": params["height"]},
        "observed": {"width": params["width"], "height": params["height"]},
        "requested_matches_observed": True,
    }
    actual = {
        "width": obs.get("width"),
        "height": obs.get("height"),
        "backend": obs.get("backend"),
        "viewport_flags": ctx.viewport_flags,
    }
    passed = obs.get("width") == params["width"] and obs.get("height") == params["height"]
    if not passed:
        return Outcome("fail", expected, actual, detail="observed viewport differs from requested resize")
    return Outcome("pass", expected, actual)


def _window_by_key(cp: CheckpointData, key: str) -> dict | None:
    return _node_by_key(cp, key)


def resize_survives(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    stacked = ctx.checkpoints.get("stacked")
    obs = _obs(cp)
    a = _window_by_key(cp, "gump.7.34")
    b = _window_by_key(cp, "gump.8.35")
    before_a = _window_by_key(stacked, "gump.7.34") if stacked else None
    before_b = _window_by_key(stacked, "gump.8.35") if stacked else None
    focus = obs.get("keyboard_owner")
    focus_node = _node_by_ref(cp, focus)
    expected = {
        "windows_present": ["gump.7.34", "gump.8.35"],
        "window_order": [before_a.get("order") if before_a else None, before_b.get("order") if before_b else None],
        "focus_owner": ctx.state.get("focus_ref") or ctx.state.get("focus_key"),
        "focus_key": ctx.state.get("focus_key"),
    }
    actual = {
        "windows": {n.get("key"): {k: n.get(k) for k in ("x", "y", "w", "h", "order", "visible")} for n in [a, b] if n},
        "window_order": [a.get("order") if a else None, b.get("order") if b else None],
        "focus_owner": focus,
        "focus_key": focus_node.get("key") if focus_node else None,
    }
    problems = []
    if not a or not b or not a.get("visible") or not b.get("visible"):
        problems.append("window_missing")
    if actual["window_order"] != expected["window_order"]:
        problems.append("window_order_changed")
    if before_a and a and _rect(before_a) != _rect(a):
        problems.append("window_a_moved")
    if before_b and b and _rect(before_b) != _rect(b):
        problems.append("window_b_moved")
    if not focus:
        problems.append("focus_lost")
    elif ctx.state.get("focus_key") and actual["focus_key"] != ctx.state.get("focus_key"):
        problems.append("focus_changed")
    status = "pass" if not problems else "fail"
    return Outcome(status, expected, {**actual, "problems": problems}, detail=None if status == "pass" else ",".join(problems))


def resize_labels(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    obs = _obs(cp)
    windows = {n["id"]: n for n in _nodes(cp) if n.get("role") == "window" and n.get("key", "").startswith("gump.")}
    nodes = {n["id"]: n for n in _nodes(cp)}
    rows = []
    problems = []
    evidence = []
    for node in _nodes(cp):
        if node.get("role") != "label":
            continue
        # Window labels are direct children of the audited server windows.
        # Scrolled HTML content labels are intentionally larger than their
        # clip and live inside a DataBox group; exclude them from this check.
        parent = nodes.get(node.get("parent"))
        owner = parent if parent and parent.get("role") == "window" and parent.get("key", "").startswith("gump.") else None
        if owner is None:
            continue
        rect = _rect(node)
        clip = node.get("clip")
        row = {
            "key": node.get("key"),
            "name": node.get("name"),
            "rect": rect,
            "clip": clip,
            "owner": owner.get("key"),
            "visible": node.get("visible"),
        }
        label_problems = []
        if not node.get("visible") or not node.get("name") or node.get("w", 0) <= 0 or node.get("h", 0) <= 0:
            label_problems.append("label_empty_or_hidden")
        if not _inside(rect, obs["width"], obs["height"]):
            label_problems.append("outside_viewport")
        if not contains_rect(_rect(owner), rect):
            label_problems.append("outside_owner_window")
        if clip:
            left, top, right, bottom = clip
            if left < 0 or top < 0 or right > obs["width"] or bottom > obs["height"] or right <= left or bottom <= top:
                label_problems.append("clip_outside_viewport")
        row["problems"] = label_problems
        rows.append(row)
        if label_problems:
            problems.append({"key": node.get("key"), "problems": label_problems})
    expected = {"labels_visible_in_bounds": True, "viewport": [obs["width"], obs["height"]], "windows": ["gump.7.34", "gump.8.35"]}
    actual = {"labels": rows, "problems": problems}
    if not rows:
        problems.append({"key": None, "problems": ["no_labels_found"]})
    # Capture each owned window's full composite crop as evidence.
    for win in windows.values():
        key = str(win.get("key") or f"window_{win.get('id')}")
        box = (max(0, win["x"]), max(0, win["y"]), min(cp.images["full"].width, win["x"] + win["w"]), min(cp.images["full"].height, win["y"] + win["h"]))
        evidence.append(_write_crop(run_dir, cp.name, check["check"], key.replace(".", "_"), cp.images["full"].crop(box)))
    status = "pass" if not problems else "fail"
    return Outcome(status, expected, actual, evidence=evidence, detail=None if status == "pass" else "label_bounds")


def resize_close_controls(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    rows = []
    problems = []
    evidence = []
    for key in ("gump.7.34.button.0", "gump.8.35.button.0"):
        node = _node_by_key(cp, key)
        if node is None:
            problems.append({"key": key, "problem": "missing"})
            continue
        target = node.get("px"), node.get("py")
        probe = None
        try:
            from commands import execute

            probe = execute(ctx.client, "pick", {"x": target[0], "y": target[1]})
        except Exception:
            pass
        hit_key = (probe or {}).get("ui", {}).get("key") if probe and probe.get("ui") else None
        row = {
            "key": key,
            "rect": _rect(node),
            "clip": node.get("clip"),
            "actionable": node.get("actionable"),
            "hit_point": list(target),
            "hit_key": hit_key,
            "inside_viewport": _inside(_rect(node), _obs(cp)["width"], _obs(cp)["height"]),
        }
        control_problems = []
        if not node.get("actionable"):
            control_problems.append("not_actionable")
        if not row["inside_viewport"]:
            control_problems.append("outside_viewport")
        if hit_key != key:
            control_problems.append("not_topmost_at_hit_point")
        row["problems"] = control_problems
        rows.append(row)
        if control_problems:
            problems.append({"key": key, "problems": control_problems})
        box = (max(0, node["x"] - 4), max(0, node["y"] - 4), min(cp.images["full"].width, node["x"] + node["w"] + 4), min(cp.images["full"].height, node["y"] + node["h"] + 4))
        evidence.append(_write_crop(run_dir, cp.name, check["check"], key.replace(".", "_"), cp.images["full"].crop(box)))
    expected = {"close_controls": ["gump.7.34.button.0", "gump.8.35.button.0"], "actionable": True, "topmost_at_hit_point": True}
    actual = {"controls": rows, "problems": problems}
    status = "pass" if not problems else "fail"
    return Outcome(status, expected, actual, evidence=evidence, detail=None if status == "pass" else "close_control_unreachable")


def resize_recipient(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    params = check["params"]
    point = params["point"]
    probe = _probe(cp, point[0], point[1])
    expected = {"point": point, "topmost_eligible": params["expected_ui_key"], "ui_alpha_min": 255}
    actual = {"probe": probe}
    problems = []
    if probe is None or probe.get("ui_key") != params["expected_ui_key"]:
        problems.append("wrong_topmost_recipient")
    if probe is not None and (probe.get("ui_alpha") or 0) < 255:
        problems.append("topmost_not_opaque")
    evidence = _probe_evidence(run_dir, cp, check["check"], [point], [{"x": point[0], "y": point[1], "ui_key_prefix": "gump.8.35.button.202"}])
    status = "pass" if not problems else "fail"
    return Outcome(status, expected, {**actual, "problems": problems}, evidence=evidence, detail=None if status == "pass" else ",".join(problems))


def resize_scrolled(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    before_value = ctx.state.get("scroll_before", 0)
    index = 0
    node = None
    for n in _nodes(cp):
        if n.get("role") == "scrollbar":
            if n.get("key") == "gump.7.34.scrollbar.0":
                node = n
                break
            if index == 0:
                node = n
            index += 1
    expected = {
        "scrollbar": "gump.7.34.scrollbar.0",
        "scroll_after": f">{before_value}",
        "page_still_open": ["gump.7.34"],
        "focus_preserved": ctx.state.get("focus_key"),
    }
    actual = {
        "scrollbar": {k: node.get(k) for k in ("key", "scroll", "min_value", "max_value", "visible", "actionable")} if node else None,
        "windows": [n.get("key") for n in _nodes(cp) if n.get("role") == "window" and n.get("key", "").startswith("gump.")],
    }
    problems = []
    if node is None:
        problems.append("scrollbar_missing")
    else:
        if node.get("scroll", 0) <= before_value:
            problems.append("scroll_not_routed")
        if node.get("scroll", 0) > node.get("max_value", 0) and node.get("max_value", 0) > 0:
            problems.append("scroll_out_of_range")
    if "gump.7.34" not in actual["windows"]:
        problems.append("window_closed_by_scroll")
    evidence = []
    if node:
        box = (max(0, node["x"] - 20), max(0, node["y"] - 4), min(cp.images["full"].width, node["x"] + node["w"] + 20), min(cp.images["full"].height, node["y"] + node["h"] + 4))
        evidence.append(_write_crop(run_dir, cp.name, check["check"], "actual", cp.images["full"].crop(box)))
    status = "pass" if not problems else "fail"
    return Outcome(status, expected, {**actual, "problems": problems}, evidence=evidence, detail=None if status == "pass" else ",".join(problems))


def resize_replies(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    params = check["params"]
    new_events = _events_after(cp, _marker(ctx, params))
    replies = [e.get("value") for e in new_events if e.get("kind") == "gump-reply"]
    expected = {
        "replies": params["expected_replies"],
        "windows_present": params["expected_windows"],
        "forbidden_replies": params.get("forbidden_replies", []),
    }
    actual = {
        "replies": replies,
        "windows": [n.get("key") for n in _nodes(cp) if n.get("role") == "window" and n.get("key", "").startswith("gump.")],
        "recent_events": [(e.get("kind"), e.get("value")) for e in new_events[-20:]],
    }
    problems = []
    if replies != params["expected_replies"]:
        problems.append("reply_sequence_mismatch")
    for forbidden in params.get("forbidden_replies", []):
        if forbidden in replies:
            problems.append(f"leaked_reply_{forbidden}")
    if actual["windows"] != params["expected_windows"]:
        problems.append("window_set_mismatch")
    evidence = _probe_evidence(run_dir, cp, check["check"], [params["click_point"]]) if "click_point" in params else []
    status = "pass" if not problems else "fail"
    return Outcome(status, expected, {**actual, "problems": problems}, evidence=evidence, detail=None if status == "pass" else ",".join(problems))


# ── Baseline crop checks (reviewed local baselines) ─────────────────────────


def baseline_crop(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    params = check["params"]
    if ctx.viewport_flags.get("final_requested_viewport_mismatch"):
        return Outcome(
            "blocked",
            expected={"requested": ctx.viewport_flags.get("requested"), "observed": ctx.viewport_flags.get("final_observed")},
            actual=None,
            reason="requested_viewport_mismatch",
            detail="requested window size differs from observed viewport; pixel diff interpretation refused",
        )
    layer = params.get("layer", "full")
    image = cp.images[layer]
    crop = params.get("crop")
    actual_image = crop_rect(image, crop) if crop else image
    baseline_root = Path(ctx.config.get("baselines_dir") or (ctx.run_dir / "baselines"))
    baseline_path = baseline_root / ctx.case_id / ctx.config["variant"] / f"{params['baseline_id']}.png"
    subject = params.get("subject_rect")
    if subject is None:
        subject = [0, 0, actual_image.width, actual_image.height]
    threshold = params.get("threshold", 0)
    allow_pixels = params.get("allow_pixels", 0)
    masks = params.get("masks", [])
    diff_rel = f"checks/{cp.name}/{check['check']}/diff.png"
    meta_path = baseline_path.with_name("baseline.json")
    reviewed = False
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            reviewed = bool(meta.get("reviewed")) and bool(meta.get("reviewer"))
        except Exception:
            reviewed = False
    if baseline_path.is_file() and not reviewed:
        evidence = [_write_crop(run_dir, cp.name, check["check"], "actual", actual_image)]
        evidence.append(_write_crop(run_dir, cp.name, check["check"], "baseline", load_rgba(baseline_path)))
        return Outcome(
            "blocked",
            expected={"baseline": str(baseline_path), "reviewed": True},
            actual={"reviewed": False, "meta_present": meta_path.is_file()},
            evidence=evidence,
            reason="baseline_unreviewed",
            detail="local baseline exists but has no reviewed reviewer metadata; run baseline review before accepting",
        )
    try:
        outcome = compare_exact(
            actual_image,
            baseline_path,
            subject_rect=subject,
            masks=masks,
            threshold=threshold,
            allow_pixels=allow_pixels,
            diff_path=run_dir / diff_rel,
        )
    except Exception as exc:
        data = getattr(exc, "data", {"code": type(exc).__name__})
        evidence = [_write_crop(run_dir, cp.name, check["check"], "actual", actual_image)]
        return Outcome("blocked", expected={"baseline": str(baseline_path)}, actual={"error": data}, evidence=evidence, reason="invalid_comparison_config", detail=json.dumps(data))
    evidence = [_write_crop(run_dir, cp.name, check["check"], "actual", actual_image)]
    if baseline_path.is_file():
        evidence.append(_write_crop(run_dir, cp.name, check["check"], "baseline", load_rgba(baseline_path)))
    if outcome.status != "blocked":
        evidence.append(diff_rel)
    return Outcome(outcome.status, outcome.expected, outcome.actual, evidence=evidence, detail=outcome.detail, reason=outcome.reason)


# ── Assets/precondition common checks ───────────────────────────────────────


def assets_present(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    obs = _obs(cp)
    expected = {"assets_loaded": True, "layer_capture": ["full", "ui", "world"]}
    actual = {
        "assets": obs.get("assets"),
        "backend": obs.get("backend"),
        "layer_sizes": cp.observation.get("layer_capture"),
        "data_dir": ctx.config.get("data_dir"),
    }
    if obs.get("assets") is not True:
        return Outcome("blocked", expected, actual, reason="missing_assets", detail="local UO assets not loaded (set BLOODUO_DATA_DIR or --data-dir)")
    if cp.images["full"].size != (obs.get("width"), obs.get("height")):
        return Outcome("blocked", expected, actual, reason="layer_capture_mismatch", detail="capture dimensions differ from observed viewport")
    return Outcome("pass", expected, actual)


def layer_capture_check(check, cp: CheckpointData, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    expected = {"layers": {"ui": list(cp.images["ui"].size), "world": list(cp.images["world"].size)}}
    actual = {"layers": {"ui": list(cp.images["ui"].size), "world": list(cp.images["world"].size)}}
    passed = cp.images["ui"].size == cp.images["world"].size == cp.images["full"].size
    return Outcome("pass" if passed else "fail", expected, actual, detail=None if passed else "layer dimensions differ")


CHECK_REGISTRY = {
    "precondition_player_pick": precondition_player_pick,
    "precondition_health_bar_present": precondition_health_bar_present,
    "precondition_target_fixture": precondition_target_fixture,
    "precondition_gold_item": precondition_gold_item,
    "precondition_chat_ready": precondition_chat_ready,
    "precondition_stacked_windows": precondition_stacked_windows,
    "assets_present": assets_present,
    "layer_capture": layer_capture_check,
    "bar_drag_preview": bar_drag_preview,
    "bar_released_state": bar_released_state,
    "bar_released_visible": bar_released_visible,
    "bar_targeting_state": bar_targeting_state,
    "bar_target_clicked": bar_target_clicked,
    "health_state": health_state,
    "health_fill": health_fill,
    "target_probe_matrix": target_probe_matrix,
    "target_hover_recipient": target_hover_recipient,
    "target_covered_consumed": target_covered_consumed,
    "target_targeting_state": target_targeting_state,
    "target_cancelled_state": target_cancelled_state,
    "target_selected": target_selected,
    "target_crosshair": target_crosshair,
    "target_cursor_selection": target_cursor_selection,
    "cursor_appearance_unverified": cursor_appearance_unverified,
    "gold_held_state": gold_held_state,
    "gold_item_preview": gold_item_preview,
    "gold_no_ghost": gold_no_ghost,
    "gold_inventory_state": gold_inventory_state,
    "chat_focused_state": chat_focused_state,
    "chat_focus_feedback": chat_focus_feedback,
    "chat_typed_state": chat_typed_state,
    "chat_glyphs": chat_glyphs,
    "chat_caret": chat_caret,
    "chat_submitted_state": chat_submitted_state,
    "chat_submitted_cleared": chat_submitted_cleared,
    "chat_text_value_gap": chat_text_value_gap,
    "resize_viewport": resize_viewport,
    "resize_survives": resize_survives,
    "resize_labels": resize_labels,
    "resize_close_controls": resize_close_controls,
    "resize_recipient": resize_recipient,
    "resize_scrolled": resize_scrolled,
    "resize_replies": resize_replies,
    "baseline_crop": baseline_crop,
}
