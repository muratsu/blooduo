"""Seeded detector self-checks.

Copies evidence from real offline runs, injects one visual/interaction defect
into the copy, and proves the relevant detector fails while the underlying state
assertions from the unmodified run still pass.  Unchanged controls must pass.
"""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from detectors import (  # type: ignore
    badge_rect,
    check_probe_expectations,
    crop_rect,
    detect_chat_glyphs,
    detect_health_fill,
    detect_item_preview,
    load_rgba,
)


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def _find_run(runs: list[dict], case_id: str) -> dict | None:
    candidates = [r for r in runs if r["case_id"] == case_id and r["variant"].startswith("offline-headless")]
    candidates = [r for r in candidates if r["repeat"] == 1] or candidates
    return candidates[0] if candidates else None


def _status_of(run: dict, checkpoint: str, check: str) -> str | None:
    for row in run["results"]:
        if row["checkpoint"] == checkpoint and row["check"] == check:
            return row["status"]
    return None


def _load_obs(run_dir: Path, cp: str) -> dict:
    return json.loads((run_dir / cp / "observation.json").read_text(encoding="utf-8"))


def _state_assertions(run: dict, checks: list[tuple[str, str]]) -> tuple[str, list[dict]]:
    rows = []
    for cp, name in checks:
        status = _status_of(run, cp, name)
        rows.append({"checkpoint": cp, "check": name, "status": status})
    ok = all(row["status"] == "pass" for row in rows)
    return ("pass" if ok else "fail"), rows


def _save_seed(root: Path, name: str, case_id: str, control, seeded, state_status: str, state_rows: list[dict], evidence: list[str], detail: str) -> dict:
    seed_dir = root / name
    seed_dir.mkdir(parents=True, exist_ok=True)
    row = {
        "version": 1,
        "name": name,
        "case_id": case_id,
        "control_status": control.status,
        "seeded_status": seeded.status,
        "state_assertions_status": state_status,
        "state_assertions": state_rows,
        "control_expected": control.expected,
        "control_actual": control.actual,
        "seeded_expected": seeded.expected,
        "seeded_actual": seeded.actual,
        "evidence": evidence,
        "detail": detail,
    }
    _write_json(seed_dir / "result.json", row)
    return row


def _save_image(path: Path, image: Image.Image) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, compress_level=1)


def run_seeds(out_dir: Path, runs: list[dict], selected_cases=None) -> dict:
    out_dir = Path(out_dir)
    root = out_dir / "seeds"
    root.mkdir(parents=True, exist_ok=True)
    results = []

    # 1) Invisible chat glyphs: erase glyph pixels while focus/outgoing state still passes.
    chat_run = _find_run(runs, "chat-submit")
    if chat_run:
        run_dir = Path(chat_run["run_dir"])
        typed_obs = _load_obs(run_dir, "typed")
        focused_obs = _load_obs(run_dir, "focused")
        node = next((n for n in typed_obs["observation"]["nodes"] if n.get("role") == "textbox"), None)
        rect = [node["x"], node["y"], node["w"], node["h"]]
        typed_ui = load_rgba(run_dir / "typed/ui.png")
        focused_ui = load_rgba(run_dir / "focused/ui.png")
        control = detect_chat_glyphs(typed_ui, focused_ui, rect)
        mutated = typed_ui.copy()
        x, y, w, h = rect
        mutated.paste(focused_ui.crop((x, y, x + w, y + h)), (x, y))
        seeded = detect_chat_glyphs(mutated, focused_ui, rect)
        state_status, state_rows = _state_assertions(
            chat_run,
            [
                ("focused", "focus_moves_to_chat_input"),
                ("typed", "typing_keeps_focus_and_movement_idle"),
                ("submitted", "one_outgoing_message_and_focus_cleared"),
            ],
        )
        ev = []
        box = (x, y, x + w, y + h)
        _save_image(root / "invisible_chat_glyphs/actual_seeded.png", mutated.crop(box))
        ev.append("invisible_chat_glyphs/actual_seeded.png")
        _save_image(root / "invisible_chat_glyphs/baseline_focused.png", focused_ui.crop(box))
        ev.append("invisible_chat_glyphs/baseline_focused.png")
        results.append(
            _save_seed(
                root,
                "invisible_chat_glyphs",
                "chat-submit",
                control,
                seeded,
                state_status,
                state_rows,
                ev,
                "typed glyph pixels replaced with the empty-input baseline; state checks unchanged",
            )
        )

    # 2) Badge-only gold drag: keep the valid-drop badge, erase held item pixels.
    gold_run = _find_run(runs, "gold-drag")
    if gold_run:
        run_dir = Path(gold_run["run_dir"])
        obs = _load_obs(run_dir, "drag_preview_1")
        pointer = (obs["observation"]["pointer_x"], obs["observation"]["pointer_y"])
        ui = load_rgba(run_dir / "drag_preview_1/ui.png")
        control = detect_item_preview(ui, pointer)
        mutated = ui.copy()
        px, py = pointer
        radius = 24
        bx, by, bw, bh = badge_rect(pointer)
        for cy in range(max(0, py - radius), min(mutated.height, py + radius + 1)):
            for cx in range(max(0, px - radius), min(mutated.width, px + radius + 1)):
                in_badge = bx <= cx < bx + bw and by <= cy < by + bh
                if in_badge:
                    continue
                r, g, b, a = mutated.getpixel((cx, cy))
                if a > 0:
                    mutated.putpixel((cx, cy), (r, g, b, 0))
        seeded = detect_item_preview(mutated, pointer)
        state_status, state_rows = _state_assertions(gold_run, [("drag_preview_1", "held_state_at_p1")])
        pad = 26
        box = (max(0, px - pad), max(0, py - pad), min(ui.width, px + pad + 1), min(ui.height, py + pad + 1))
        ev = []
        _save_image(root / "badge_only_gold_drag/actual_seeded.png", mutated.crop(box))
        ev.append("badge_only_gold_drag/actual_seeded.png")
        _save_image(root / "badge_only_gold_drag/control_original.png", ui.crop(box))
        ev.append("badge_only_gold_drag/control_original.png")
        results.append(
            _save_seed(
                root,
                "badge_only_gold_drag",
                "gold-drag",
                control,
                seeded,
                state_status,
                state_rows,
                ev,
                "all non-badge preview pixels erased; only the badge rectangle remains",
            )
        )

    # 3) Stale health fill: keep zero HP state but retain half-state fill pixels.
    health_run = _find_run(runs, "health-update")
    if health_run:
        run_dir = Path(health_run["run_dir"])
        zero_obs = _load_obs(run_dir, "zero")
        bar = next((n for n in zero_obs["observation"]["nodes"] if n.get("role") == "window" and n.get("gump_type") == "HealthBar"), None)
        track = None
        if bar:
            for n in zero_obs["observation"]["nodes"]:
                if n.get("parent") == bar["id"] and n.get("kind") == "GumpPicWithWidth" and n.get("graphic") == 0x0806 and n.get("visible"):
                    track = n
                    break
        if track:
            rect = [track["x"], track["y"], track["w"], track["h"]]
            zero_img = load_rgba(run_dir / "zero/full.png")
            half_img = load_rgba(run_dir / "half/full.png")
            control = detect_health_fill(zero_img, rect, 1000, 0)
            mutated = zero_img.copy()
            x, y, w, h = rect
            mutated.paste(half_img.crop((x, y, x + w, y + h)), (x, y))
            seeded = detect_health_fill(mutated, rect, 1000, 0)
            state_status, state_rows = _state_assertions(health_run, [("zero", "hp_state")])
            pad = 4
            box = (max(0, x - pad), max(0, y - pad), min(mutated.width, x + w + pad), min(mutated.height, y + h + pad))
            ev = []
            _save_image(root / "stale_health_fill/actual_seeded.png", mutated.crop(box))
            ev.append("stale_health_fill/actual_seeded.png")
            _save_image(root / "stale_health_fill/control_zero.png", zero_img.crop(box))
            ev.append("stale_health_fill/control_zero.png")
            results.append(
                _save_seed(
                    root,
                    "stale_health_fill",
                    "health-update",
                    control,
                    seeded,
                    state_status,
                    state_rows,
                    ev,
                    "half-state fill pixels pasted over the zero-HP track; player HP state remains zero",
                )
            )

    # 4) Shifted hit region: probes map to adjacent recipients while state assertions pass.
    target_run = _find_run(runs, "target-occlusion")
    if target_run:
        run_dir = Path(target_run["run_dir"])
        start = _load_obs(run_dir, "start")
        probes = start.get("picks", [])
        expectations = start.get("meta", {}).get("expectations", [])
        control = check_probe_expectations(probes, expectations)
        # Simulate a shifted hit region by rotating recipient fields among probes
        # while preserving probe coordinates, so click points resolve elsewhere.
        mutated = []
        if probes:
            ordered = sorted(probes, key=lambda p: (p["x"], p["y"]))
            for index, probe in enumerate(ordered):
                source = ordered[(index + 1) % len(ordered)]
                moved = dict(probe)
                for field in ("ui_key", "ui_ref", "ui_role", "ui_name", "world_serial", "world", "ui_alpha"):
                    moved[field] = source.get(field)
                mutated.append(moved)
        seeded = check_probe_expectations(mutated, expectations)
        state_status, state_rows = _state_assertions(target_run, [("target_mobile_b", "exposed_click_targets_mobile_b")])
        ev = []
        _write_json(root / "shifted_hit_region/expected_probes.json", {"expectations": expectations, "control_probes": probes, "seeded_probes": mutated})
        ev.append("shifted_hit_region/expected_probes.json")
        results.append(
            _save_seed(
                root,
                "shifted_hit_region",
                "target-occlusion",
                control,
                seeded,
                state_status,
                state_rows,
                ev,
                "hit recipient map rotated to adjacent probes while target-selection state assertions stay pass",
            )
        )

    passed = bool(results) and all(
        row["control_status"] == "pass" and row["seeded_status"] == "fail" and row["state_assertions_status"] == "pass"
        for row in results
    )
    summary = {"passed": passed, "root": str(root), "seeds": results}
    _write_json(root / "summary.json", summary)
    rows = [
        {
            "version": 1,
            "case_id": row["case_id"],
            "checkpoint": "seed",
            "check": row["name"],
            "status": "pass" if row["control_status"] == "pass" and row["seeded_status"] == "fail" and row["state_assertions_status"] == "pass" else "fail",
            "expected": {"control": "pass", "seeded": "fail", "state_assertions": "pass"},
            "actual": {
                "control": row["control_status"],
                "seeded": row["seeded_status"],
                "state_assertions": row["state_assertions_status"],
            },
            "evidence": row["evidence"],
            "detail": row["detail"],
        }
        for row in results
    ]
    (root / "results.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )
    return summary
