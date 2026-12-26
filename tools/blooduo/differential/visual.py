"""Visual checkpoints, trigger detection and image verification.

Triggers are derived deterministically from schema-2 state deltas (health,
body/hue change, disappearing entities, item parent/layer change) plus an
explicit `manual_triggers` event.  Live capture and both offline adapters run
the same rules, so no extra pointer input is needed to reproduce trigger
frames during replay.
"""

from __future__ import annotations

import json
import os
from html import escape
from typing import Any, Iterable

from observations import TRIGGER_NAMES


def _entity_key(entry: dict) -> str:
    role = entry.get("role")
    serial = entry.get("serial")
    return str(role) if role else f"serial-{int(serial or 0):08x}"


def _mobile_map(state: dict) -> dict[str, dict]:
    out = {}
    for entry in state.get("mobiles") or []:
        if isinstance(entry, dict):
            out[_entity_key(entry)] = entry
    return out


def _item_map(state: dict) -> dict[str, dict]:
    out = {}
    for entry in state.get("items") or []:
        if isinstance(entry, dict):
            out[_entity_key(entry)] = entry
    return out


def detect_triggers(prev_state: dict | None, cur_state: dict | None, manual: Iterable[str] = ()) -> list[dict]:
    """Return ordered trigger evidence objects for a state transition."""
    triggers: list[dict] = []
    for name in manual or ():
        name = str(name)
        if name:
            triggers.append(
                {
                    "trigger": "explicit",
                    "entities": [],
                    "evidence": {"manual": True, "name": name},
                }
            )
    if not isinstance(prev_state, dict) or not isinstance(cur_state, dict):
        return triggers

    prev_mobiles = _mobile_map(prev_state)
    cur_mobiles = _mobile_map(cur_state)
    shared_mobiles = sorted(prev_mobiles.keys() & cur_mobiles.keys())

    health_changes = []
    for key in shared_mobiles:
        before = prev_mobiles[key]
        after = cur_mobiles[key]
        b = (before.get("hits"), before.get("max_hits"))
        a = (after.get("hits"), after.get("max_hits"))
        if b != a:
            health_changes.append(
                {
                    "entity": key,
                    "from": {"hits": b[0], "max_hits": b[1]},
                    "to": {"hits": a[0], "max_hits": a[1]},
                }
            )
    if health_changes:
        triggers.append(
            {
                "trigger": "health_update",
                "entities": [c["entity"] for c in health_changes],
                "evidence": {"changes": health_changes},
            }
        )

    body_changes = []
    for key in shared_mobiles:
        before = prev_mobiles[key]
        after = cur_mobiles[key]
        b = (before.get("graphic"), before.get("hue"))
        a = (after.get("graphic"), after.get("hue"))
        if b != a:
            body_changes.append(
                {
                    "entity": key,
                    "from": {"graphic": b[0], "hue": b[1]},
                    "to": {"graphic": a[0], "hue": a[1]},
                }
            )
    if body_changes:
        triggers.append(
            {
                "trigger": "body_changed",
                "entities": [c["entity"] for c in body_changes],
                "evidence": {"changes": body_changes},
            }
        )

    prev_items = _item_map(prev_state)
    cur_items = _item_map(cur_state)
    removed = []
    for key in sorted(prev_mobiles.keys() - cur_mobiles.keys()):
        entry = prev_mobiles[key]
        removed.append(
            {
                "entity": key,
                "kind": "mobile",
                "graphic": entry.get("graphic"),
                "hue": entry.get("hue"),
            }
        )
    for key in sorted(prev_items.keys() - cur_items.keys()):
        entry = prev_items[key]
        removed.append(
            {
                "entity": key,
                "kind": "item",
                "graphic": entry.get("graphic"),
                "hue": entry.get("hue"),
            }
        )
    if removed:
        triggers.append(
            {
                "trigger": "object_disappeared",
                "entities": [r["entity"] for r in removed],
                "evidence": {"removed": removed},
            }
        )

    parent_changes = []
    for key in sorted(prev_items.keys() & cur_items.keys()):
        before = prev_items[key]
        after = cur_items[key]
        b = (before.get("parent"), before.get("layer"))
        a = (after.get("parent"), after.get("layer"))
        if b != a:
            parent_changes.append(
                {
                    "entity": key,
                    "from": {"parent": b[0], "layer": b[1]},
                    "to": {"parent": a[0], "layer": a[1]},
                }
            )
    if parent_changes:
        triggers.append(
            {
                "trigger": "item_parent_changed",
                "entities": [c["entity"] for c in parent_changes],
                "evidence": {"changes": parent_changes},
            }
        )

    triggers.sort(key=lambda t: TRIGGER_NAMES.index(t["trigger"]) if t["trigger"] in TRIGGER_NAMES else 99)
    return triggers


def crop_bounds(pointer_x: Any, pointer_y: Any, width: Any, height: Any, size: int = 96) -> list[int]:
    width = int(width or 640)
    height = int(height or 480)
    if width <= 0 or height <= 0:
        return [0, 0, 0, 0]
    w = min(size, width)
    h = min(size, height)
    try:
        px = int(pointer_x or 0)
        py = int(pointer_y or 0)
    except (TypeError, ValueError):
        px = py = 0
    px = max(0, min(width - 1, px))
    py = max(0, min(height - 1, py))
    x = max(0, min(width - w, px - w // 2))
    y = max(0, min(height - h, py - h // 2))
    return [x, y, w, h]


def row_pointer(row: dict) -> list[int]:
    state = row.get("state") if isinstance(row.get("state"), dict) else {}
    view = state.get("view") if isinstance(state.get("view"), dict) else {}
    px = view.get("pointer_x", 0)
    py = view.get("pointer_y", 0)
    width = int(view.get("width", 640) or 640)
    height = int(view.get("height", 480) or 480)
    try:
        px = int(px or 0)
        py = int(py or 0)
    except (TypeError, ValueError):
        px = py = 0
    return [max(0, min(width - 1, px)), max(0, min(height - 1, py))]


def row_view_size(row: dict) -> tuple[int, int]:
    state = row.get("state") if isinstance(row.get("state"), dict) else {}
    view = state.get("view") if isinstance(state.get("view"), dict) else {}
    return int(view.get("width", 640) or 640), int(view.get("height", 480) or 480)


def trigger_names(rows: list[dict]) -> list[str]:
    return sorted({name for row in rows for name in (row.get("triggers") or [])})


def triggers_fired(rows: list[dict]) -> list[dict]:
    fired = []
    for row in rows:
        names = row.get("triggers") or []
        if not names:
            continue
        evidence = row.get("trigger_evidence") or []
        if not evidence:
            evidence = [
                {"trigger": name, "entities": [], "evidence": {}}
                for name in names
            ]
        fired.append(
            {
                "index": row.get("index"),
                "triggers": list(names),
                "evidence": evidence,
                "entities": sorted({e for item in evidence for e in (item.get("entities") or [])}),
            }
        )
    return fired


def _visual_for(row: dict, group_id: str, names: list[str], evidence: list[dict], phase: str, crop: list[int]) -> dict:
    width, height = row_view_size(row)
    pointer = row_pointer(row)
    entities = sorted({e for item in evidence for e in (item.get("entities") or [])})
    return {
        "id": group_id,
        "trigger": names[0],
        "triggers": list(names),
        "phase": phase,
        "entities": entities,
        "crop": crop,
        "pointer": pointer,
        "viewport": [width, height],
        "evidence": evidence,
    }


def annotate_visual_rows(rows: list[dict]) -> list[dict]:
    """Attach before/during/after visual metadata from trigger rows.

    Rows are expected to have their `triggers` and `trigger_evidence` already
    populated by the adapter (computed from state deltas + manual triggers).
    """
    for row in rows:
        row.pop("visual", None)
    for i, row in enumerate(rows):
        names = row.get("triggers") or []
        if not names:
            continue
        evidence = row.get("trigger_evidence") or [
            {"trigger": name, "entities": [], "evidence": {}}
            for name in names
        ]
        group_id = f"trigger-{row.get('index', i)}-{names[0]}"
        width, height = row_view_size(row)
        pointer = row_pointer(row)
        crop = crop_bounds(pointer[0], pointer[1], width, height)
        if i > 0 and not rows[i - 1].get("visual"):
            rows[i - 1]["visual"] = _visual_for(rows[i - 1], group_id, names, evidence, "before", crop)
        row["visual"] = _visual_for(row, group_id, names, evidence, "during", crop)
        if i + 1 < len(rows) and not rows[i + 1].get("visual"):
            rows[i + 1]["visual"] = _visual_for(rows[i + 1], group_id, names, evidence, "after", crop)
    return rows


def validate_visual_capture(rows: list[dict]) -> list[dict]:
    """Return blocking issues for malformed trigger/visual capture frames."""
    issues = []
    groups: dict[str, dict[str, list[int]]] = {}
    for row in rows:
        index = row.get("index")
        names = row.get("triggers")
        if names is not None:
            if not isinstance(names, list) or any(name not in TRIGGER_NAMES for name in names):
                issues.append({"reason": "invalid_trigger", "index": index, "triggers": names})
            elif names:
                if not row.get("image"):
                    issues.append({"reason": "trigger_frame_missing_image", "index": index})
                if not row.get("visual"):
                    issues.append({"reason": "trigger_frame_missing_visual", "index": index})
        visual = row.get("visual")
        if visual is not None:
            if not isinstance(visual, dict) or visual.get("phase") not in ("before", "during", "after"):
                issues.append({"reason": "invalid_visual_metadata", "index": index})
                continue
            if not row.get("image"):
                issues.append({"reason": "visual_frame_without_image", "index": index})
            crop = visual.get("crop")
            width, height = row_view_size(row)
            if (
                not isinstance(crop, list)
                or len(crop) != 4
                or any(type(v) is not int for v in crop)
                or crop[0] < 0
                or crop[1] < 0
                or crop[2] <= 0
                or crop[3] <= 0
                or crop[0] + crop[2] > width
                or crop[1] + crop[3] > height
            ):
                issues.append({"reason": "crop_out_of_bounds", "index": index, "crop": crop})
            pointer = visual.get("pointer")
            if (
                not isinstance(pointer, list)
                or len(pointer) != 2
                or any(type(v) is not int for v in pointer)
                or not 0 <= pointer[0] < width
                or not 0 <= pointer[1] < height
            ):
                issues.append({"reason": "pointer_out_of_bounds", "index": index, "pointer": pointer})
            group = groups.setdefault(str(visual.get("id")), {})
            group.setdefault(visual.get("phase"), []).append(index)
    for group_id, phases in groups.items():
        for phase in ("before", "during", "after"):
            if phase not in phases:
                issues.append(
                    {
                        "reason": "visual_group_missing_phase",
                        "id": group_id,
                        "phase": phase,
                    }
                )
    return issues


def _compare_images(original, actual, diff):
    from commands import compare

    return compare(original, actual, diff, threshold=3)


def _crop_entry(path, crop, dest):
    from PIL import Image

    with Image.open(path) as image:
        x, y, w, h = crop
        if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > image.width or y + h > image.height:
            raise ValueError("crop_out_of_bounds")
        image.crop((x, y, x + w, y + h)).save(dest)


def visual_report(
    expected_rows: list[dict],
    actual_rows: list[dict],
    source,
    output,
    *,
    visual_checks: list[dict] | None = None,
    expected_triggers: Iterable[str] | None = None,
    roles: dict | None = None,
) -> dict:
    """Compute paired frames, crops, trigger evidence and visual checks."""
    from pathlib import Path

    source = Path(source)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    actual_by_index = {row.get("index"): row for row in actual_rows}
    issues: list[dict] = []
    images: list[dict] = []
    entries_by_index: dict[int, dict] = {}
    phases_by_group: dict[str, dict[str, dict]] = {}

    issues.extend(validate_visual_capture(expected_rows))

    for row in expected_rows:
        if not row.get("image"):
            continue
        index = row.get("index")
        actual = actual_by_index.get(index, {})
        original = source / f"{index}.png"
        dest = output / f"{index}.png"
        delta = output / f"diff-{index}.png"
        visual = row.get("visual") if isinstance(row.get("visual"), dict) else None
        entry = {
            "index": index,
            "changed_pixels": None,
            "bounds": None,
            "status": "compared",
        }
        if visual:
            entry.update(
                {
                    "visual_id": visual.get("id"),
                    "phase": visual.get("phase"),
                    "trigger": visual.get("trigger"),
                    "triggers": visual.get("triggers") or ([visual.get("trigger")] if visual.get("trigger") else []),
                    "entities": visual.get("entities") or [],
                    "crop": visual.get("crop"),
                    "pointer": visual.get("pointer"),
                    "trigger_evidence": visual.get("evidence") or [],
                    "viewport": visual.get("viewport"),
                }
            )
        if not original.is_file():
            entry["status"] = "blocked"
            entry["reason"] = "missing_baseline_image"
            issues.append({"reason": "missing_baseline_image", "index": index})
        elif not dest.is_file():
            entry["status"] = "blocked"
            entry["reason"] = "missing_actual_image"
            issues.append({"reason": "missing_actual_image", "index": index})
        else:
            try:
                result = _compare_images(original, dest, delta)
                entry.update(
                    {
                        "changed_pixels": result["changed"],
                        "bounds": result["bounds"],
                        "expected_image": os.path.relpath(original, output),
                        "actual_image": dest.name,
                        "diff_image": delta.name,
                    }
                )
                if visual and isinstance(visual.get("crop"), list) and len(visual["crop"]) == 4:
                    crop = visual["crop"]
                    expected_crop = output / f"expected-crop-{index}.png"
                    actual_crop = output / f"actual-crop-{index}.png"
                    diff_crop = output / f"crop-diff-{index}.png"
                    try:
                        _crop_entry(original, crop, expected_crop)
                        _crop_entry(dest, crop, actual_crop)
                        _crop_entry(delta, crop, diff_crop)
                        crop_result = _compare_images(expected_crop, actual_crop, diff_crop)
                        entry.update(
                            {
                                "expected_crop": expected_crop.name,
                                "actual_crop": actual_crop.name,
                                "diff_crop": diff_crop.name,
                                "crop_changed_pixels": crop_result["changed"],
                                "crop_bounds": crop_result["bounds"],
                            }
                        )
                    except Exception as exc:  # noqa: BLE001 - malformed crop metadata blocks
                        entry["status"] = "blocked"
                        entry["reason"] = "crop_failed"
                        entry["detail"] = str(exc)
                        issues.append({"reason": "crop_failed", "index": index, "detail": str(exc)})
            except Exception as exc:  # noqa: BLE001 - image mismatch/dimensions block
                entry["status"] = "blocked"
                entry["reason"] = "image_compare_failed"
                entry["detail"] = str(exc)
                issues.append({"reason": "image_compare_failed", "index": index, "detail": str(exc)})
        images.append(entry)
        entries_by_index[index] = entry
        if visual and visual.get("id") is not None:
            group_id = str(visual.get("id"))
            phase = visual.get("phase")
            phases_by_group.setdefault(group_id, {})[phase] = entry

    fired = triggers_fired(expected_rows)
    fired_names = {name for item in fired for name in item["triggers"]}
    expected_trigger_list = []
    if expected_triggers:
        expected_trigger_list = [str(name) for name in expected_triggers]
    else:
        for check in visual_checks or []:
            trig = check.get("trigger") if isinstance(check, dict) else None
            if trig:
                expected_trigger_list.append(str(trig))
    missing_triggers = [name for name in expected_trigger_list if name not in fired_names]
    for name in missing_triggers:
        issues.append({"reason": "expected_trigger_not_fired", "trigger": name})

    # Automated visual checks.
    check_results: list[dict] = []
    covered: set[int] = set()
    visual_failed = False
    visual_blocked = False
    for spec in visual_checks or []:
        if not isinstance(spec, dict):
            continue
        if spec.get("review_required") or spec.get("mode") == "review":
            continue
        targets: list[int] = []
        raw_targets = spec.get("indices", spec.get("checkpoints"))
        if raw_targets is None and "index" in spec:
            raw_targets = [spec["index"]]
        if raw_targets is not None:
            targets = [int(t) for t in raw_targets]
        elif spec.get("trigger"):
            group_entries = [
                e
                for e in images
                if spec["trigger"] in (e.get("triggers") or [])
            ]
            targets = [e["index"] for e in group_entries if e.get("index") is not None]
        elif spec.get("visual_id"):
            group_entries = [
                e for e in images if e.get("visual_id") == spec["visual_id"]
            ]
            targets = [e["index"] for e in group_entries if e.get("index") is not None]
        else:
            # A strict check with no target applies to every visual frame.
            targets = [e["index"] for e in images if e.get("visual_id")]
        if spec.get("phases"):
            allowed = set(spec["phases"])
            targets = [
                idx for idx in targets if entries_by_index.get(idx, {}).get("phase") in allowed
            ]
        result = {
            "id": spec.get("id") or spec.get("name") or f"visual-check-{len(check_results)}",
            "indices": targets,
            "status": "pass",
        }
        if spec.get("max_changed_pixels") is not None:
            result["max_changed_pixels"] = int(spec["max_changed_pixels"])
        if spec.get("max_changed_fraction") is not None:
            result["max_changed_fraction"] = float(spec["max_changed_fraction"])
        if not targets:
            result["status"] = "blocked"
            result["reason"] = "missing_target_frames"
            issues.append({"reason": "visual_check_missing_target", "check": result["id"]})
            visual_blocked = True
            check_results.append(result)
            continue
        for idx in targets:
            covered.add(idx)
            entry = entries_by_index.get(idx)
            if entry is None:
                result["status"] = "blocked"
                result["reason"] = "missing_checkpoint"
                visual_blocked = True
                break
            if entry.get("status") == "blocked":
                result["status"] = "blocked"
                result["reason"] = entry.get("reason", "blocked")
                visual_blocked = True
                break
            changed = int(entry.get("changed_pixels") or 0)
            allowed = True
            if spec.get("max_changed_pixels") is not None:
                allowed = allowed and changed <= int(spec["max_changed_pixels"])
            if spec.get("max_changed_fraction") is not None:
                width, height = row_view_size(expected_rows[0]) if expected_rows else (640, 480)
                fraction = changed / float(max(1, width * height))
                result.setdefault("changed_fractions", []).append(fraction)
                allowed = allowed and fraction <= float(spec["max_changed_fraction"])
            if spec.get("exact") is True:
                allowed = allowed and changed == 0
            if not allowed:
                result["status"] = "flagged"
                result.setdefault("flagged_indices", []).append(idx)
                result["changed_pixels"] = changed
        if result["status"] == "flagged":
            visual_failed = True
        if result["status"] == "blocked":
            visual_blocked = True
        check_results.append(result)

    review_required = [
        entry["index"]
        for entry in images
        if entry.get("status") != "blocked" and entry["index"] not in covered
    ]
    certified = bool(images) and not review_required and not visual_failed and not visual_blocked
    visual_status = "certified"
    if visual_blocked:
        visual_status = "blocked"
    elif visual_failed:
        visual_status = "flagged"
    elif review_required or not images:
        visual_status = "review_required"

    grouped_checkpoints = []
    for group_id in sorted(phases_by_group):
        phase_map = phases_by_group[group_id]
        grouped_checkpoints.append(
            {
                "id": group_id,
                "phases": {
                    phase: phase_map.get(phase)
                    for phase in ("before", "during", "after")
                },
            }
        )

    for entry in images:
        entry["review_required"] = entry["index"] in review_required and entry.get("status") != "blocked"

    return {
        "images": images,
        "checkpoints": grouped_checkpoints,
        "triggers_fired": fired,
        "trigger_names": sorted(fired_names),
        "missing_expected_triggers": missing_triggers,
        "checks": check_results,
        "review_required": review_required,
        "certified": certified,
        "visual_status": visual_status,
        "issues": issues,
        "visual_parity_certified": certified,
        "state_match_certifies_visual": False,
    }


def render_visual_html(doc: dict) -> str:
    """HTML fragment for paired before/during/after visual checkpoints."""
    parts = []
    parts.append(
        "<h2>Visual checkpoints</h2>"
        f"<p>Visual status: <strong>{escape(str(doc.get('visual_status')))}</strong> · "
        f"visual parity certified: {escape(str(doc.get('certified')).lower())} · "
        "state match never certifies visual parity.</p>"
    )
    if doc.get("issues"):
        parts.append("<h3>Visual blockers / issues</h3><pre>" + escape(json.dumps(doc["issues"], indent=2)) + "</pre>")
    if doc.get("triggers_fired"):
        parts.append("<h3>Triggers fired</h3><pre>" + escape(json.dumps(doc["triggers_fired"], indent=2)) + "</pre>")
    if doc.get("missing_expected_triggers"):
        parts.append(
            "<p><strong>Missing expected triggers:</strong> "
            + escape(", ".join(doc["missing_expected_triggers"]))
            + "</p>"
        )
    if doc.get("checks"):
        rows = []
        for check in doc["checks"]:
            rows.append(
                f"<tr><td>{escape(str(check.get('id')))}</td><td>{escape(str(check.get('status')))}</td>"
                f"<td>{escape(json.dumps({k: v for k, v in check.items() if k not in ('id', 'status')}, sort_keys=True))}</td></tr>"
            )
        parts.append(
            "<h3>Automated visual checks</h3><table><thead><tr><th>Check</th><th>Status</th><th>Detail</th></tr></thead><tbody>"
            + "".join(rows)
            + "</tbody></table>"
        )
    if doc.get("review_required"):
        parts.append(
            "<p><strong>Review required (not certified):</strong> checkpoints "
            + escape(", ".join(str(i) for i in doc["review_required"]))
            + "</p>"
        )
    for group in doc.get("checkpoints") or []:
        parts.append(f"<h3>Visual trigger {escape(str(group['id']))}</h3>")
        for phase in ("before", "during", "after"):
            entry = (group.get("phases") or {}).get(phase)
            if not entry:
                parts.append(f"<p><strong>{phase}:</strong> missing</p>")
                continue
            pointer = entry.get("pointer")
            crop = entry.get("crop")
            parts.append(
                f"<h4 id='frame-{entry['index']}'>{escape(phase)} · checkpoint {escape(str(entry['index']))} · "
                f"{escape(str(entry.get('changed_pixels')))} changed pixels · "
                f"phase={escape(str(entry.get('phase')))}</h4>"
                f"<p>Trigger: {escape(str(entry.get('trigger')))} · entities: "
                f"{escape(json.dumps(entry.get('entities') or []))} · pointer: "
                f"{escape(json.dumps(pointer))} · crop: {escape(json.dumps(crop))} · "
                f"crop changed pixels: {escape(str(entry.get('crop_changed_pixels')))}</p>"
                + (
                    "<pre>"
                    + escape(json.dumps(entry.get("trigger_evidence") or [], indent=2))
                    + "</pre>"
                )
            )
            if entry.get("expected_image") and entry.get("actual_image"):
                parts.append(
                    f'<img src="{escape(str(entry["expected_image"]))}">'
                    f'<img src="{escape(str(entry["actual_image"]))}">'
                    f'<img src="{escape(str(entry["diff_image"]))}">'
                )
            if entry.get("expected_crop") and entry.get("actual_crop"):
                parts.append(
                    "<p>Relevant crop:</p>"
                    f'<img src="{escape(str(entry["expected_crop"]))}">'
                    f'<img src="{escape(str(entry["actual_crop"]))}">'
                    f'<img src="{escape(str(entry["diff_crop"]))}">'
                )
    return "".join(parts)
