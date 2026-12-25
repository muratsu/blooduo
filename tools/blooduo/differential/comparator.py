"""Differential comparator for two canonical observation streams.

Compares checkpoint-by-checkpoint by case, checkpoint id and stable role/fixture
aliases.  Discrete values are exact.  Timing/position tolerances are opt-in,
record the raw delta and require a rationale per check.  Transport framing,
memory addresses and wall-clock fields are ignored by allowlist-prefix.

Mock streams can be compared to prove the comparator, but a mock result is
explicitly labelled and can never establish client parity.
"""

from __future__ import annotations

import fnmatch
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bundle import Blocked, canonical_json

SCHEMA_VERSION = 1

# Transport framing, memory and wall-clock fields are never gameplay evidence.
IGNORE_PREFIXES = (
    "framing",
    "framing.",
    "memory",
    "memory.",
    "memory_address",
    "memory_addresses",
    "wall",
    "wall.",
    "wall_ms",
    "wall_time",
    "wall_us",
    "elapsed_wall",
    "sent_at",
    "received_at",
    "timestamp",
    "packet_id",
    "packet_len",
    "socket",
)

# Alias-bearing keys whose numeric serials may be remapped via metadata.aliases.
SERIAL_KEYS = {
    "serial",
    "entity",
    "entity_serial",
    "owner",
    "owner_serial",
    "target",
    "target_serial",
    "selected_target",
    "selected_entity",
    "last_target",
    "container",
    "container_serial",
    "player_serial",
    "held_serial",
    "fallback",
}

CLASSIFICATIONS = (
    "blood_defect",
    "intended_divergence",
    "reference_issue",
    "harness_issue",
    "unresolved",
)


@dataclass
class Stream:
    client: str
    label: str  # "real" or "mock"
    metadata: dict
    checkpoints: list[dict] = field(default_factory=list)
    results: list[dict] = field(default_factory=list)
    source: str = ""

    def checkpoint_ids(self) -> list[str]:
        return [row.get("checkpoint") for row in self.checkpoints]


def _strict_loads(text: str):
    def pairs(pairs):
        out = {}
        for key, value in pairs:
            if key in out:
                raise Blocked("DUPLICATE_FIELD", field=key)
            out[key] = value
        return out

    def const(value):
        raise Blocked("INVALID_NUMBER", value=value)

    try:
        return json.loads(text, object_pairs_hook=pairs, parse_constant=const)
    except Blocked:
        raise
    except (json.JSONDecodeError, ValueError) as exc:
        raise Blocked("INVALID_JSON", detail=str(exc).splitlines()[0][:120]) from None


def _read_jsonl(path: Path) -> list[dict]:
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        row = _strict_loads(line)
        if not isinstance(row, dict):
            raise Blocked("EXPECTED_OBJECT", line=number, file=path.name)
        rows.append(row)
    return rows


def load_stream(path, *, label: str | None = None, client: str | None = None) -> Stream:
    """Load a stream from a JSON document or a JSONL observation/checkpoint file."""
    target = Path(path)
    if not target.exists():
        raise Blocked("MISSING_STREAM", path=str(target))
    metadata: dict = {}
    results: list[dict] = []
    if target.is_dir():
        metadata_path = target / "metadata.json"
        if metadata_path.is_file():
            metadata = _strict_loads(metadata_path.read_text(encoding="utf-8"))
        results_path = target / "results.jsonl"
        if results_path.is_file():
            results = _read_jsonl(results_path)
        for name in ("observations.jsonl", "checkpoints.jsonl"):
            candidate = target / name
            if candidate.is_file():
                rows = _read_jsonl(candidate)
                return _stream_from_rows(rows, metadata, results, label, client, str(target))
        raise Blocked("MISSING_OBSERVATIONS", path=str(target))
    if target.suffix == ".json":
        doc = _strict_loads(target.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            raise Blocked("EXPECTED_OBJECT", path=str(target))
        return _stream_from_doc(doc, label, client, str(target))
    rows = _read_jsonl(target)
    meta_file = target.parent / "metadata.json"
    if meta_file.is_file():
        metadata = _strict_loads(meta_file.read_text(encoding="utf-8"))
    return _stream_from_rows(rows, metadata, results, label, client, str(target))


def _stream_from_doc(doc: dict, label, client, source) -> Stream:
    if "checkpoints" in doc:
        checkpoints = doc.get("checkpoints") or []
        metadata = doc.get("metadata") or {}
        client = client or doc.get("client") or "unknown"
        label = label or doc.get("label") or ("mock" if doc.get("mock") else "real")
        results = doc.get("results") or []
        return Stream(
            client=client,
            label=label,
            metadata=metadata,
            checkpoints=list(checkpoints),
            results=list(results),
            source=source,
        )
    if "observations" in doc:
        rows = doc.get("observations") or []
        metadata = doc.get("metadata") or {}
        client = client or doc.get("client") or "unknown"
        label = label or doc.get("label") or ("mock" if doc.get("mock") else "real")
        return _stream_from_rows(rows, metadata, doc.get("results") or [], label, client, source)
    # Single observation row.
    return _stream_from_rows([doc], {}, [], label, client, source)


def _stream_from_rows(rows, metadata, results, label, client, source) -> Stream:
    checkpoints = []
    for row in rows:
        if "state" in row or "actions" in row:
            entry = {
                "checkpoint": row.get("checkpoint") or row.get("id"),
                "state": row.get("state") or {},
                "actions": row.get("actions") or [],
            }
            for extra in ("tick", "observed_at"):
                if extra in row and extra not in entry["state"]:
                    entry["state"] = {**entry["state"], extra: row[extra]}
            checkpoints.append(entry)
        elif "checkpoint" in row and ("observation" in row or "result" in row):
            checkpoints.append(
                {
                    "checkpoint": row.get("checkpoint"),
                    "state": row.get("observation") or row.get("state") or {},
                    "actions": row.get("actions") or [],
                }
            )
    if not checkpoints:
        raise Blocked("EMPTY_STREAM", source=source)
    first = rows[0]
    client = client or metadata.get("client") or first.get("client") or "unknown"
    label = label or metadata.get("label") or first.get("label") or (
        "mock" if metadata.get("mock") or first.get("mock") else "real"
    )
    merged_meta = dict(metadata)
    if not merged_meta and isinstance(first.get("metadata"), dict):
        merged_meta = dict(first["metadata"])
    return Stream(
        client=client,
        label=label,
        metadata=merged_meta,
        checkpoints=checkpoints,
        results=list(results),
        source=source,
    )


def _is_ignored(path: str) -> bool:
    tail = path.split(".")[-1]
    if tail in IGNORE_PREFIXES:
        return True
    return any(path == p or path.startswith(p + ".") for p in IGNORE_PREFIXES)


def _alias_map(metadata: dict) -> dict[str, str]:
    raw = metadata.get("aliases") or {}
    out: dict[str, str] = {}
    for key, value in raw.items():
        if isinstance(value, str):
            out[str(value).lower()] = key
        elif isinstance(value, int):
            out[hex(value)] = key
    return out


def _normalize_value(value, aliases: dict[str, str], key: str | None = None):
    if isinstance(value, dict):
        return {k: _normalize_value(v, aliases, k) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalize_value(v, aliases, key) for v in value]
    if key in SERIAL_KEYS and isinstance(value, str):
        return aliases.get(value.lower(), value)
    if key in SERIAL_KEYS and isinstance(value, int):
        return aliases.get(hex(value), aliases.get(str(value), value))
    if isinstance(value, str):
        return aliases.get(value.lower(), value) if value.lower() in aliases else value
    return value


def canonical_state(stream: Stream, state: dict) -> dict:
    aliases = _alias_map(stream.metadata)
    return _normalize_value(state, aliases)


def canonical_actions(stream: Stream, actions: list[dict]) -> list[dict]:
    aliases = _alias_map(stream.metadata)
    out = []
    for action in actions:
        if not isinstance(action, dict):
            out.append(action)
            continue
        cleaned = {
            k: _normalize_value(v, aliases, k)
            for k, v in action.items()
            if not _is_ignored(k) and not _is_ignored(f"actions.{k}")
        }
        out.append(cleaned)
    return out


def _type_equal(a, b) -> bool:
    return type(a) is type(b)


def _match_tolerance(path: str, tolerances: list[dict]):
    for rule in tolerances:
        pattern = rule.get("field", "")
        if pattern == path or fnmatch.fnmatch(path, pattern) or path.endswith("." + pattern):
            if not rule.get("rationale"):
                raise ValueError(f"tolerance for {pattern} requires a rationale")
            return rule
    return None


def _match_exception(case_id: str, path: str, exceptions: list[dict]):
    for exc in exceptions:
        if exc.get("case_id") != case_id:
            continue
        for key in ("field",):
            if not exc.get(key):
                raise ValueError("exception requires field")
        if not exc.get("rationale") or not exc.get("review_revision"):
            raise ValueError("exception requires rationale and review_revision")
        pattern = exc["field"]
        if pattern == path or fnmatch.fnmatch(path, pattern) or path.endswith("." + pattern):
            return exc
    return None


def _num_diff(path, left, right, tolerances, exc, *, timing=False):
    delta = None
    if isinstance(left, (int, float)) and isinstance(right, (int, float)) and not isinstance(left, bool) and not isinstance(right, bool):
        delta = abs(right - left) if isinstance(right - left, (int, float)) else None
    rule = _match_tolerance(path, tolerances)
    tolerance = rule["tolerance"] if rule else 0
    within = delta is not None and delta <= tolerance
    if within and not timing:
        return None, None
    diff = {
        "path": path,
        "kind": "timing" if (timing or rule) and delta is not None and delta > tolerance else "value",
        "left": left,
        "right": right,
        "delta": delta,
        "tolerance": tolerance,
        "tolerance_applied": bool(rule),
        "justification": rule.get("rationale") if rule else None,
        "timing": bool(timing or (rule and (delta is not None and delta > tolerance))),
    }
    if within and timing:
        diff["kind"] = "timing"
        diff["within_tolerance"] = True
    if exc:
        diff.update(_exception_fields(exc))
    return diff, within


def _exception_fields(exc: dict) -> dict:
    return {
        "exception": {
            "case_id": exc.get("case_id"),
            "field": exc.get("field"),
            "rationale": exc.get("rationale"),
            "review_revision": exc.get("review_revision"),
            "classification": exc.get("classification", "intended_divergence"),
        },
        "classification": exc.get("classification", "intended_divergence"),
        "accepted": exc.get("classification") in ("intended_divergence",) or bool(exc.get("accepted", False)),
    }


def diff_values(
    left,
    right,
    path: str,
    differences: list[dict],
    tolerances: list[dict],
    exceptions: list[dict],
    *,
    case_id: str,
    cp: str,
) -> None:
    if _is_ignored(path):
        return
    if isinstance(left, dict) and isinstance(right, dict):
        for key in sorted(set(left) | set(right)):
            child = f"{path}.{key}" if path else key
            if _is_ignored(child):
                continue
            if key not in left:
                _emit(
                    differences,
                    {
                        "path": child,
                        "kind": "missing",
                        "left": None,
                        "right": right[key],
                    },
                    case_id,
                    cp,
                    exceptions,
                )
            elif key not in right:
                _emit(
                    differences,
                    {
                        "path": child,
                        "kind": "extra",
                        "left": left[key],
                        "right": None,
                    },
                    case_id,
                    cp,
                    exceptions,
                )
            else:
                diff_values(
                    left[key], right[key], child, differences, tolerances, exceptions,
                    case_id=case_id, cp=cp,
                )
        return
    if isinstance(left, list) and isinstance(right, list):
        if len(left) != len(right):
            _emit(
                differences,
                {
                    "path": path,
                    "kind": "length",
                    "left": len(left),
                    "right": len(right),
                    "left_value": left,
                    "right_value": right,
                },
                case_id,
                cp,
                exceptions,
            )
        # Compare common prefix and leftovers to report the earliest changed element.
        for i in range(min(len(left), len(right))):
            diff_values(
                left[i], right[i], f"{path}[{i}]", differences, tolerances, exceptions,
                case_id=case_id, cp=cp,
            )
        for i in range(min(len(left), len(right)), len(right)):
            _emit(
                differences,
                {
                    "path": f"{path}[{i}]",
                    "kind": "missing" if len(left) <= i and len(right) > len(left) else "extra",
                    "left": left[i] if i < len(left) else None,
                    "right": right[i],
                },
                case_id,
                cp,
                exceptions,
            )
        return
    if type(left) is not type(right):
        _emit(
            differences,
            {"path": path, "kind": "type", "left": left, "right": right},
            case_id,
            cp,
            exceptions,
            left_type=type(left).__name__,
            right_type=type(right).__name__,
        )
        return
    if left == right:
        return
    timing = path.endswith("tick") or path.endswith("animation_phase") or path.endswith("frame")
    diff, _within = _num_diff(path, left, right, tolerances, None, timing=timing)
    if diff is None:
        return
    if timing and isinstance(left, (int, float)) and isinstance(right, (int, float)):
        diff["kind"] = "timing"
    _emit(differences, diff, case_id, cp, exceptions)


def _emit(differences, diff, case_id, cp, exceptions, **extra):
    diff = {"case_id": case_id, "checkpoint": cp, **extra, **diff}
    diff.setdefault("classification", "unresolved")
    diff.setdefault("accepted", False)
    if diff.get("classification") == "unresolved":
        exc = _match_exception(case_id, diff["path"], exceptions)
        if exc:
            diff.update(_exception_fields(exc))
    differences.append(diff)


def compare_actions(
    left_actions: list[dict],
    right_actions: list[dict],
    *,
    case_id: str,
    cp: str,
    differences: list[dict],
    tolerances: list[dict],
    exceptions: list[dict],
) -> None:
    left_actions = canonical_actions_stream_placeholder(left_actions)
    right_actions = canonical_actions_stream_placeholder(right_actions)
    for i in range(max(len(left_actions), len(right_actions))):
        if i >= len(left_actions):
            _emit(
                differences,
                {
                    "path": f"actions[{i}]",
                    "kind": "action_extra",
                    "left": None,
                    "right": right_actions[i],
                },
                case_id,
                cp,
                exceptions,
            )
            continue
        if i >= len(right_actions):
            _emit(
                differences,
                {
                    "path": f"actions[{i}]",
                    "kind": "action_missing",
                    "left": left_actions[i],
                    "right": None,
                },
                case_id,
                cp,
                exceptions,
            )
            continue
        if left_actions[i] != right_actions[i]:
            before = len(differences)
            diff_values(
                left_actions[i],
                right_actions[i],
                f"actions[{i}]",
                differences,
                tolerances,
                exceptions,
                case_id=case_id,
                cp=cp,
            )
            for diff in differences[before:]:
                diff["kind"] = "action_" + diff.get("kind", "changed")
                if not any(d.get("field") == "kind" for d in [diff]) and "kind" in diff:
                    pass
                diff["action"] = left_actions[i].get("action") if isinstance(left_actions[i], dict) else None


def canonical_actions_stream_placeholder(actions: list[dict]) -> list[dict]:
    """Strip ignored transport fields already cleaned per stream; keep order and duplicates."""
    out = []
    for action in actions:
        if isinstance(action, dict):
            out.append({k: v for k, v in action.items() if not _is_ignored(k)})
        else:
            out.append(action)
    return out


def compare_streams(
    left: Stream,
    right: Stream,
    *,
    case_id: str | None = None,
    tolerances: list[dict] | None = None,
    exceptions: list[dict] | None = None,
    checkpoint_order: list[str] | None = None,
) -> dict:
    tolerances = list(tolerances or [])
    exceptions = list(exceptions or [])
    case_id = case_id or left.metadata.get("case_id") or right.metadata.get("case_id") or "unknown"
    if left.metadata.get("case_id") and right.metadata.get("case_id"):
        if left.metadata["case_id"] != right.metadata["case_id"]:
            raise Blocked(
                "CASE_MISMATCH",
                left=left.metadata["case_id"],
                right=right.metadata["case_id"],
            )
    mock = left.label == "mock" or right.label == "mock"
    differences: list[dict] = []
    left_by_cp = {row["checkpoint"]: row for row in left.checkpoints}
    right_by_cp = {row["checkpoint"]: row for row in right.checkpoints}
    left_order = [row["checkpoint"] for row in left.checkpoints]
    right_order = [row["checkpoint"] for row in right.checkpoints]
    if left_by_cp and len(left_by_cp) != len(left.checkpoints):
        raise Blocked("DUPLICATE_CHECKPOINT", client=left.client)
    if right_by_cp and len(right_by_cp) != len(right.checkpoints):
        raise Blocked("DUPLICATE_CHECKPOINT", client=right.client)

    # Checkpoint membership/order differences (earliest first).
    if checkpoint_order:
        for cp in checkpoint_order:
            if cp not in left_by_cp and cp not in right_by_cp:
                continue
            if cp not in left_by_cp:
                _emit(differences, {"path": "checkpoint", "kind": "checkpoint_missing", "left": None, "right": cp}, case_id, cp, exceptions)
            elif cp not in right_by_cp:
                _emit(differences, {"path": "checkpoint", "kind": "checkpoint_extra", "left": cp, "right": None}, case_id, cp, exceptions)
            else:
                li, ri = left_order.index(cp), right_order.index(cp)
                if li != ri:
                    _emit(differences, {"path": "checkpoint_order", "kind": "order", "left": li, "right": ri}, case_id, cp, exceptions)
    common_order = [cp for cp in left_order if cp in right_by_cp]
    if not checkpoint_order:
        for cp in right_order:
            if cp not in left_by_cp:
                _emit(differences, {"path": "checkpoint", "kind": "checkpoint_missing", "left": None, "right": cp}, case_id, cp, exceptions)
        for cp in left_order:
            if cp not in right_by_cp:
                _emit(differences, {"path": "checkpoint", "kind": "checkpoint_extra", "left": cp, "right": None}, case_id, cp, exceptions)

    cp_diffs: dict[str, list[dict]] = {}
    matching_checkpoints = 0
    for cp in common_order:
        before = len(differences)
        row_left = left_by_cp[cp]
        row_right = right_by_cp[cp]
        diff_values(
            canonical_state(left, row_left.get("state") or {}),
            canonical_state(right, row_right.get("state") or {}),
            "state",
            differences,
            tolerances,
            exceptions,
            case_id=case_id,
            cp=cp,
        )
        compare_actions(
            canonical_actions(left, row_left.get("actions") or []),
            canonical_actions(right, row_right.get("actions") or []),
            case_id=case_id,
            cp=cp,
            differences=differences,
            tolerances=tolerances,
            exceptions=exceptions,
        )
        cp_diffs[cp] = differences[before:]
        if not cp_diffs[cp]:
            matching_checkpoints += 1

    for index, diff in enumerate(differences):
        diff["order"] = index
        diff["earliest"] = index == 0
    first = differences[0] if differences else None
    accepted = [d for d in differences if d.get("accepted")]
    unresolved = [d for d in differences if not d.get("accepted")]
    if not differences:
        base_status = "match"
    elif not unresolved:
        base_status = "match_with_exceptions"
    else:
        base_status = "mismatch"
    status = ("mock_" + base_status) if mock else base_status
    parity_established = (not mock) and base_status in ("match", "match_with_exceptions")
    checkpoints_summary = []
    for cp in common_order:
        checkpoints_summary.append(
            {
                "checkpoint": cp,
                "match": not cp_diffs.get(cp),
                "differences": cp_diffs.get(cp, []),
            }
        )
    return {
        "version": SCHEMA_VERSION,
        "case_id": case_id,
        "status": status,
        "mock": mock,
        "left": {"client": left.client, "label": left.label, "source": left.source},
        "right": {"client": right.client, "label": right.label, "source": right.source},
        "parity_established": parity_established,
        "label": "mock" if mock else "real",
        "label_note": (
            "MOCK COMPARISON: proves comparator behavior only; cannot establish client parity."
            if mock
            else "Real client observation comparison."
        ),
        "matching_checkpoints": matching_checkpoints,
        "total_checkpoints": len(common_order),
        "difference_count": len(differences),
        "unresolved_count": len(unresolved),
        "accepted_count": len(accepted),
        "first_mismatch": first,
        "first_changed_checkpoint": first["checkpoint"] if first else None,
        "differences": differences,
        "checkpoints": checkpoints_summary,
        "tolerances": tolerances,
        "exceptions_applied": [
            {
                "case_id": d["case_id"],
                "checkpoint": d["checkpoint"],
                "field": d["path"],
                **d["exception"],
            }
            for d in differences
            if d.get("exception")
        ],
        "ignored_fields": list(IGNORE_PREFIXES),
    }


def write_stream(path, stream: Stream) -> Path:
    """Write a stream directory (metadata.json + observations.jsonl + results.jsonl)."""
    out = Path(path)
    out.mkdir(parents=True, exist_ok=True)
    meta = dict(stream.metadata)
    meta.setdefault("client", stream.client)
    meta.setdefault("label", stream.label)
    (out / "metadata.json").write_text(
        json.dumps(meta, sort_keys=True, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    with (out / "observations.jsonl").open("w", encoding="utf-8") as handle:
        for row in stream.checkpoints:
            handle.write(
                canonical_json(
                    {
                        "version": SCHEMA_VERSION,
                        "case_id": meta.get("case_id"),
                        "checkpoint": row["checkpoint"],
                        "state": row.get("state") or {},
                        "actions": row.get("actions") or [],
                    }
                )
                + "\n"
            )
    if stream.results:
        with (out / "results.jsonl").open("w", encoding="utf-8") as handle:
            for row in stream.results:
                handle.write(canonical_json(row) + "\n")
    return out


# ── Seeded mutation helpers for acceptance evidence ─────────────────────────


def seed_wrong_target(stream: Stream, *, checkpoint: str | None = None, alias: str = "mobile-other") -> Stream:
    """Replace the target_object entity with a wrong alias at a checkpoint and later."""
    checkpoints = []
    changed = False
    for row in stream.checkpoints:
        row = json.loads(json.dumps(row))
        if checkpoint is None or row["checkpoint"] == checkpoint:
            changed = True
        if changed:
            for action in row.get("actions") or []:
                if action.get("action") in ("target_object", "target_xyz"):
                    action["entity"] = alias
        checkpoints.append(row)
    return Stream(stream.client + "+seed-wrong-target", stream.label, stream.metadata, checkpoints, stream.results, stream.source)


def seed_duplicate_reply(stream: Stream, *, checkpoint: str | None = None, action_name: str = "target_object") -> Stream:
    checkpoints = []
    changed = False
    for row in stream.checkpoints:
        row = json.loads(json.dumps(row))
        if checkpoint is None or row["checkpoint"] == checkpoint:
            changed = True
        if changed:
            actions = row.get("actions") or []
            for i in range(len(actions) - 1, -1, -1):
                if actions[i].get("action") == action_name:
                    actions.insert(i, json.loads(json.dumps(actions[i])))
                    break
            row["actions"] = actions
        checkpoints.append(row)
    return Stream(stream.client + "+seed-duplicate-reply", stream.label, stream.metadata, checkpoints, stream.results, stream.source)


def seed_one_tick_delay(stream: Stream, *, checkpoint: str) -> Stream:
    """Delay checkpoint state by one tick: move its state to the next checkpoint."""
    checkpoints = []
    for row in stream.checkpoints:
        row = json.loads(json.dumps(row))
        checkpoints.append(row)
    ids = [row["checkpoint"] for row in checkpoints]
    if checkpoint not in ids:
        raise ValueError(f"unknown checkpoint {checkpoint}")
    index = ids.index(checkpoint)
    if index + 1 < len(checkpoints):
        old_state = checkpoints[index]["state"]
        checkpoints[index]["state"] = json.loads(json.dumps(checkpoints[index + 1]["state"]))
        checkpoints[index + 1]["state"] = old_state
    else:
        checkpoints[index]["state"] = {**checkpoints[index]["state"], "tick": (checkpoints[index]["state"].get("tick", 0) + 1)}
    return Stream(stream.client + "+seed-one-tick-delay", stream.label, stream.metadata, checkpoints, stream.results, stream.source)
