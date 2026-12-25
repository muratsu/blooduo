"""Canonical v1 recording/replay interchange schema and validator.

Other projects (differential and visual audits) may import this module directly
or copy a synthetic bundle under their own tests. The validator is standalone:
it does not launch a client, read game assets, or open a socket.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

SCHEMA_VERSION = 1
MANIFEST_FILE = "manifest.json"
TIMELINE_FILE = "timeline.jsonl"
CHECKS_FILE = "checks.jsonl"
ACTIONS_FILE = "expected/actions.jsonl"
BOOTSTRAP_FILE = "bootstrap.json"

FIXTURES = (
    "login",
    "servers",
    "characters",
    "creation",
    "world",
    "gump",
    "paperdoll",
    "container",
    "tabs",
    "gallery",
)

INPUT_OPS = ("pointer_move", "pointer_down", "pointer_up")
BUTTONS = ("left", "right")
SERVER_EVENTS = ("health", "movement", "target_request")
ACTION_NAMES = (
    "walk",
    "attack",
    "double_click",
    "single_click",
    "pick_up",
    "drop",
    "equip",
    "status_request",
    "skills_request",
    "extended_request",
    "target_object",
    "target_xyz",
    "target_cancel",
    "close_status",
)
CHECK_OPS = ("equals", "count", "action_count", "pick", "actions")
REASON_CODES = (
    "QUEUE_OVERFLOW",
    "DURATION_LIMIT",
    "DISK_LIMIT",
    "UNSUPPORTED_INPUT",
    "UNSUPPORTED_EVENT",
    "UNSUPPORTED_OUTGOING",
    "UNSUPPORTED_STATE",
    "MISSING_DEPENDENCY",
    "CONNECTION_CHANGED",
    "LOGOUT",
    "INTERRUPTED_WRITE",
    "UNKNOWN_EVENT",
    "INCOMPLETE",
)
MAX_TIMELINE_ROWS = 100_000
MAX_TICKS = 100_000
MAX_DELTA_US = 10_000_000

CASE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
CHECKPOINT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,47}")
ALIAS = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,31}")
HEX16 = re.compile(r"[0-9a-f]{16}")
HEX64 = re.compile(r"[0-9a-f]{64}")


class RecordingError(Exception):
    def __init__(self, code: str, **details):
        super().__init__(code)
        self.data = {"code": code, **details}

    def __str__(self) -> str:
        if not self.data.keys() - {"code"}:
            return self.data["code"]
        return f"{self.data['code']}: {json.dumps(self.data, sort_keys=True, ensure_ascii=False)}"


@dataclass
class Bundle:
    path: Path
    manifest: dict
    timeline: list[dict]
    checks: list[dict] = field(default_factory=list)
    actions: list[dict] = field(default_factory=list)
    bootstrap: dict | None = None

    @property
    def case_id(self) -> str:
        return self.manifest["case_id"]

    @property
    def checkpoints(self) -> list[str]:
        return [row["id"] for row in self.timeline if row["kind"] == "checkpoint"]

    @property
    def last_checkpoint(self) -> str | None:
        ids = self.checkpoints
        return ids[-1] if ids else None


# ── Strict JSON ─────────────────────────────────────────────────────────────


def _reject_duplicates(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise RecordingError("DUPLICATE_FIELD", field=key)
        out[key] = value
    return out


def _reject_constant(value):
    raise RecordingError("INVALID_NUMBER", value=value)


def strict_loads(text: str):
    try:
        return json.loads(
            text,
            object_pairs_hook=_reject_duplicates,
            parse_constant=_reject_constant,
        )
    except RecordingError:
        raise
    except (json.JSONDecodeError, ValueError) as exc:
        raise RecordingError("INVALID_JSON", detail=str(exc).splitlines()[0][:120]) from None


def strict_load_jsonl(path: Path, code: str = "INVALID_JSONL") -> list[dict]:
    rows = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        raise RecordingError(code, file=path.name) from None
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = strict_loads(line)
        except RecordingError as exc:
            raise RecordingError(exc.data["code"], line=number, file=path.name) from None
        if not isinstance(row, dict):
            raise RecordingError("EXPECTED_OBJECT", line=number, file=path.name)
        rows.append(row)
    return rows


def dump_jsonl(rows: list[dict]) -> str:
    return "".join(
        json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"
        for row in rows
    )


# ── Field helpers ───────────────────────────────────────────────────────────


def _is_int(value, low=None, high=None) -> bool:
    return (
        type(value) is int
        and (low is None or value >= low)
        and (high is None or value <= high)
    )


def _is_number(value, low=None, high=None) -> bool:
    if type(value) not in (int, float):
        return False
    if isinstance(value, float) and not math.isfinite(value):
        return False
    return (low is None or value >= low) and (high is None or value <= high)


def _is_str(value, pattern: re.Pattern | None = None, nonempty=True) -> bool:
    if not isinstance(value, str):
        return False
    if nonempty and not value:
        return False
    if pattern is not None and not pattern.fullmatch(value):
        return False
    return True


def _require_object(value, where: str):
    if not isinstance(value, dict):
        raise RecordingError("EXPECTED_OBJECT", field=where)


def _fields(obj: dict, allowed: set[str], required: set[str], where: str):
    if not isinstance(obj, dict):
        raise RecordingError("EXPECTED_OBJECT", field=where)
    unknown = sorted(set(obj) - allowed)
    if unknown:
        raise RecordingError("UNKNOWN_FIELD", field=unknown[0], where=where)
    missing = sorted(required - set(obj))
    if missing:
        raise RecordingError("MISSING_FIELD", field=missing[0], where=where)


def _check(condition: bool, code: str, **details):
    if not condition:
        raise RecordingError(code, **details)


# ── Manifest ────────────────────────────────────────────────────────────────


MANIFEST_KEYS = {
    "version",
    "case_id",
    "source",
    "fixture",
    "width",
    "height",
    "backing_scale",
    "zoom",
    "complete",
    "bootstrap",
    "compatibility",
    "event_coverage",
    "incomplete_reason",
    "recording",
}
MANIFEST_REQUIRED = {
    "version",
    "case_id",
    "source",
    "fixture",
    "width",
    "height",
    "backing_scale",
    "zoom",
    "complete",
}
SETTINGS_KEYS = {"fps", "width", "height", "backend", "zoom", "scale"}
COMPAT_KEYS = {"protocol", "client_version", "assets", "build_revision", "settings"}
COVERAGE_EVENTS = set(SERVER_EVENTS)
RECORDING_KEYS = {
    "enabled",
    "queue_high_water",
    "max_rows",
    "duration_ms",
    "disk_bytes",
    "dropped",
}


def validate_manifest(manifest: dict) -> dict:
    _fields(manifest, MANIFEST_KEYS, MANIFEST_REQUIRED, "manifest")
    _check(manifest["version"] == SCHEMA_VERSION, "UNKNOWN_VERSION", version=manifest["version"], field="version")
    _check(_is_str(manifest["case_id"], CASE_ID), "INVALID_FIELD", field="case_id")
    _check(manifest["source"] in ("synthetic", "captured"), "INVALID_FIELD", field="source")
    _check(manifest["fixture"] in FIXTURES, "UNKNOWN_FIXTURE", fixture=manifest["fixture"])
    _check(_is_int(manifest["width"], 64, 4096), "INVALID_FIELD", field="width")
    _check(_is_int(manifest["height"], 64, 4096), "INVALID_FIELD", field="height")
    _check(_is_number(manifest["backing_scale"], 0.25, 8), "INVALID_FIELD", field="backing_scale")
    _check(_is_number(manifest["zoom"], 0.1, 8), "INVALID_FIELD", field="zoom")
    _check(type(manifest["complete"]) is bool, "INVALID_FIELD", field="complete")
    if "bootstrap" in manifest:
        _check(manifest["bootstrap"] == BOOTSTRAP_FILE, "INVALID_FIELD", field="bootstrap")
    if "incomplete_reason" in manifest:
        _check(
            _is_str(manifest["incomplete_reason"])
            and (manifest["incomplete_reason"] in REASON_CODES or re.fullmatch(r"[A-Z][A-Z0-9_]{1,47}", manifest["incomplete_reason"])),
            "INVALID_FIELD",
            field="incomplete_reason",
        )
    if manifest["complete"]:
        if "incomplete_reason" in manifest:
            raise RecordingError("INCONSISTENT_COMPLETENESS", field="incomplete_reason")
    else:
        _check("incomplete_reason" in manifest, "MISSING_FIELD", field="incomplete_reason")
    if "compatibility" in manifest:
        validate_compatibility(manifest["compatibility"], manifest)
    if "event_coverage" in manifest:
        validate_event_coverage(manifest["event_coverage"], manifest)
    if "recording" in manifest:
        rec = manifest["recording"]
        _fields(rec, RECORDING_KEYS, set(), "manifest.recording")
        if "enabled" in rec:
            _check(type(rec["enabled"]) is bool, "INVALID_FIELD", field="recording.enabled")
        if "queue_high_water" in rec:
            _check(_is_int(rec["queue_high_water"], 0, 1_000_000), "INVALID_FIELD", field="recording.queue_high_water")
        if "max_rows" in rec:
            _check(_is_int(rec["max_rows"], 1, 1_000_000), "INVALID_FIELD", field="recording.max_rows")
        if "duration_ms" in rec:
            _check(_is_int(rec["duration_ms"], 0, 86_400_000), "INVALID_FIELD", field="recording.duration_ms")
        if "disk_bytes" in rec:
            _check(_is_int(rec["disk_bytes"], 0, 1_000_000_000), "INVALID_FIELD", field="recording.disk_bytes")
        if "dropped" in rec:
            _check(_is_int(rec["dropped"], 0, 1_000_000_000), "INVALID_FIELD", field="recording.dropped")
    return manifest


def validate_compatibility(compat: dict, manifest: dict | None = None) -> dict:
    _fields(compat, COMPAT_KEYS, COMPAT_KEYS, "manifest.compatibility")
    protocol = compat["protocol"]
    _check(
        (_is_int(protocol, 0, 2**32 - 1) or _is_str(protocol)),
        "INVALID_FIELD",
        field="compatibility.protocol",
    )
    _check(_is_str(compat["client_version"]), "INVALID_FIELD", field="compatibility.client_version")
    _check(_is_str(compat["assets"]), "INVALID_FIELD", field="compatibility.assets")
    _check(_is_str(compat["build_revision"]), "INVALID_FIELD", field="compatibility.build_revision")
    settings = compat["settings"]
    _fields(settings, SETTINGS_KEYS, set(), "manifest.compatibility.settings")
    if "fps" in settings:
        _check(_is_int(settings["fps"], 1, 240), "INVALID_FIELD", field="compatibility.settings.fps")
    if "width" in settings:
        _check(_is_int(settings["width"], 64, 4096), "INVALID_FIELD", field="compatibility.settings.width")
    if "height" in settings:
        _check(_is_int(settings["height"], 64, 4096), "INVALID_FIELD", field="compatibility.settings.height")
    if "backend" in settings:
        _check(_is_str(settings["backend"]), "INVALID_FIELD", field="compatibility.settings.backend")
    if "zoom" in settings:
        _check(_is_number(settings["zoom"], 0.1, 8), "INVALID_FIELD", field="compatibility.settings.zoom")
    if "scale" in settings:
        _check(_is_number(settings["scale"], 0.25, 8), "INVALID_FIELD", field="compatibility.settings.scale")
    if manifest is not None:
        if "width" in settings:
            _check(settings["width"] == manifest["width"], "INCOMPATIBLE_SETTING", field="compatibility.settings.width")
        if "height" in settings:
            _check(settings["height"] == manifest["height"], "INCOMPATIBLE_SETTING", field="compatibility.settings.height")
    return compat


def validate_event_coverage(coverage: dict, manifest: dict | None = None) -> dict:
    _fields(coverage, {"observed", "unsupported", "unsupported_events"}, set(), "manifest.event_coverage")
    if "observed" in coverage:
        observed = coverage["observed"]
        _require_object(observed, "event_coverage.observed")
        for name, count in observed.items():
            _check(name in COVERAGE_EVENTS, "UNKNOWN_EVENT", event=name)
            _check(_is_int(count, 0, 1_000_000), "INVALID_FIELD", field=f"event_coverage.observed.{name}")
    if "unsupported" in coverage:
        _check(_is_int(coverage["unsupported"], 0, 1_000_000), "INVALID_FIELD", field="event_coverage.unsupported")
        if manifest is not None and manifest.get("complete"):
            _check(coverage["unsupported"] == 0, "INCONSISTENT_COMPLETENESS", field="event_coverage.unsupported")
    if "unsupported_events" in coverage:
        events = coverage["unsupported_events"]
        _check(isinstance(events, list), "INVALID_FIELD", field="event_coverage.unsupported_events")
        for i, name in enumerate(events):
            _check(_is_str(name, re.compile(r"[A-Z][A-Z0-9_]{1,47}")), "INVALID_FIELD", field=f"event_coverage.unsupported_events.{i}")
    return coverage


# ── Timeline ────────────────────────────────────────────────────────────────


TIMELINE_KEYS = {"tick", "seq", "kind", "op", "button", "x", "y", "delta_us", "id", "event"}
SERVER_EVENT_KEYS = {
    "health": ({"tick", "seq", "kind", "event", "entity", "max_hits", "hits"}, {"entity", "max_hits", "hits"}),
    "movement": ({"tick", "seq", "kind", "event", "entity", "x", "y", "z", "direction"}, {"entity", "x", "y", "z", "direction"}),
    "target_request": ({"tick", "seq", "kind", "event", "state", "cursor_id", "target_type"}, {"cursor_id", "target_type"}),
}


def validate_server_event(row: dict, where: str, manifest: dict, aliases: set[str] | None):
    event = row.get("event")
    _check(event in SERVER_EVENT_KEYS, "UNKNOWN_EVENT", event=event, where=where)
    allowed, required = SERVER_EVENT_KEYS[event]
    _fields(row, allowed, required, where)
    if "entity" in row:
        _check(_is_str(row["entity"], ALIAS), "INVALID_FIELD", field="entity", where=where)
        if aliases is not None:
            _check(row["entity"] in aliases, "UNRESOLVED_ENTITY", entity=row["entity"], where=where)
    if event == "health":
        _check(_is_int(row["max_hits"], 0, 65535), "INVALID_FIELD", field="max_hits", where=where)
        _check(_is_int(row["hits"], 0, 65535), "INVALID_FIELD", field="hits", where=where)
        _check(row["hits"] <= row["max_hits"] if row["max_hits"] else row["hits"] == 0, "INVALID_FIELD", field="hits", where=where)
    elif event == "movement":
        _check(_is_int(row["x"], 0, 65535), "INVALID_FIELD", field="x", where=where)
        _check(_is_int(row["y"], 0, 65535), "INVALID_FIELD", field="y", where=where)
        _check(_is_int(row["z"], -128, 127), "INVALID_FIELD", field="z", where=where)
        _check(_is_int(row["direction"], 0, 7), "INVALID_FIELD", field="direction", where=where)
    elif event == "target_request":
        if "state" in row:
            _check(_is_int(row["state"], 0, 3), "INVALID_FIELD", field="state", where=where)
        _check(_is_int(row["cursor_id"], 0, 2**32 - 1), "INVALID_FIELD", field="cursor_id", where=where)
        _check(_is_int(row["target_type"], 0, 255), "INVALID_FIELD", field="target_type", where=where)


def validate_timeline(rows: list[dict], manifest: dict, aliases: set[str] | None = None) -> list[dict]:
    _check(isinstance(rows, list) and rows, "EMPTY_TIMELINE")
    _check(len(rows) <= MAX_TIMELINE_ROWS, "TIMELINE_LIMIT")
    width, height = manifest["width"], manifest["height"]
    expected_tick = 1
    seq = -1
    current_tick = None
    saw_advance = False
    saw_flush = False
    checkpoint_after_flush = False
    checkpoints: set[str] = set()
    for index, row in enumerate(rows):
        where = f"timeline[{index}]"
        _fields(row, TIMELINE_KEYS | {"entity", "max_hits", "hits", "z", "direction", "state", "cursor_id", "target_type"}, {"tick", "seq", "kind"}, where)
        kind = row["kind"]
        tick = row["tick"]
        row_seq = row["seq"]
        _check(_is_int(tick, 1, MAX_TICKS), "INVALID_FIELD", field="tick", where=where)
        _check(_is_int(row_seq, 0, MAX_TIMELINE_ROWS), "INVALID_FIELD", field="seq", where=where)
        if tick != current_tick:
            _check(tick == expected_tick, "DISORDERED_TICK", expected=expected_tick, actual=tick, where=where)
            _check(row_seq == 0, "DISORDERED_SEQ", expected=0, actual=row_seq, where=where)
            _check(kind == "advance", "TICK_MUST_START_WITH_ADVANCE", kind=kind, tick=tick, where=where)
            if current_tick is not None:
                _check(saw_flush, "MISSING_FLUSH", tick=current_tick, where=where)
                _check(checkpoint_after_flush or not any(r["tick"] == current_tick and r["kind"] == "checkpoint" for r in rows), "DISORDERED_ROW", tick=current_tick, where=where)
            current_tick = tick
            expected_tick += 1
            seq = 0
            saw_advance = False
            saw_flush = False
            checkpoint_after_flush = False
        else:
            seq += 1
            _check(row_seq == seq, "DISORDERED_SEQ", expected=seq, actual=row_seq, where=where)
        if kind == "advance":
            _fields(row, {"tick", "seq", "kind", "delta_us"}, {"delta_us"}, where)
            _check(row_seq == 0 and not saw_advance, "DISORDERED_ROW", where=where)
            _check(_is_int(row["delta_us"], 1, MAX_DELTA_US), "INVALID_FIELD", field="delta_us", where=where)
            saw_advance = True
        elif kind == "input":
            _fields(row, {"tick", "seq", "kind", "op", "button", "x", "y"}, {"op", "x", "y"}, where)
            _check(not saw_flush, "DISORDERED_ROW", where=where)
            op = row["op"]
            _check(op in INPUT_OPS, "UNKNOWN_INPUT", op=op, where=where)
            _check(_is_int(row["x"], 0, width - 1), "INVALID_FIELD", field="x", where=where)
            _check(_is_int(row["y"], 0, height - 1), "INVALID_FIELD", field="y", where=where)
            if op in ("pointer_down", "pointer_up"):
                _check(row.get("button") in BUTTONS, "INVALID_FIELD", field="button", where=where)
            elif "button" in row:
                raise RecordingError("UNKNOWN_FIELD", field="button", where=where)
        elif kind == "flush":
            _fields(row, {"tick", "seq", "kind"}, set(), where)
            _check(not saw_flush, "DUPLICATE_FLUSH", where=where)
            _check(not checkpoint_after_flush, "DISORDERED_ROW", where=where)
            saw_flush = True
        elif kind == "checkpoint":
            _fields(row, {"tick", "seq", "kind", "id"}, {"id"}, where)
            _check(saw_flush, "CHECKPOINT_BEFORE_FLUSH", where=where)
            _check(_is_str(row["id"], CHECKPOINT_ID), "INVALID_FIELD", field="id", where=where)
            _check(row["id"] not in checkpoints, "DUPLICATE_CHECKPOINT", id=row["id"], where=where)
            checkpoints.add(row["id"])
            checkpoint_after_flush = True
        elif kind == "server_event":
            _check(not saw_flush, "DISORDERED_ROW", where=where)
            validate_server_event(row, where, manifest, aliases)
        else:
            raise RecordingError("UNKNOWN_ROW_KIND", kind=kind, where=where)
    _check(current_tick is not None and saw_advance, "EMPTY_TIMELINE")
    _check(saw_flush, "MISSING_FLUSH", tick=current_tick)
    _check(checkpoints, "MISSING_CHECKPOINT")
    return rows


# ── Expected actions ────────────────────────────────────────────────────────


ACTION_FIELDS = {
    "walk": ({"direction", "sequence", "fast_walk"}, {"direction", "sequence", "fast_walk"}),
    "attack": ({"entity"}, {"entity"}),
    "double_click": ({"entity"}, {"entity"}),
    "single_click": ({"entity"}, {"entity"}),
    "pick_up": ({"entity", "amount"}, {"entity", "amount"}),
    "drop": ({"entity", "x", "y", "z", "slot", "container"}, {"entity", "x", "y", "z", "slot", "container"}),
    "equip": ({"entity", "layer", "container"}, {"entity", "layer", "container"}),
    "status_request": ({"kind", "entity"}, {"kind", "entity"}),
    "skills_request": ({"kind", "entity"}, {"kind", "entity"}),
    "extended_request": ({"kind", "entity"}, {"kind", "entity"}),
    "target_object": ({"cursor_id", "target_type", "entity", "x", "y", "z", "graphic"}, {"cursor_id", "target_type", "entity", "x", "y", "z", "graphic"}),
    "target_xyz": ({"cursor_id", "target_type", "x", "y", "z", "graphic"}, {"cursor_id", "target_type", "x", "y", "z", "graphic"}),
    "target_cancel": ({"mode", "cursor_id", "target_type"}, {"mode", "cursor_id", "target_type"}),
    "close_status": ({"entity"}, {"entity"}),
}


def validate_action(row: dict, where: str, checkpoints: set[str] | None, aliases: set[str] | None) -> dict:
    _require_object(row, where)
    action = row.get("action")
    _check(action in ACTION_FIELDS, "UNKNOWN_ACTION", action=action, where=where)
    allowed, required = ACTION_FIELDS[action]
    _fields(row, allowed | {"action", "checkpoint"}, required | {"action"}, where)
    if "checkpoint" in row:
        _check(_is_str(row["checkpoint"], CHECKPOINT_ID), "INVALID_FIELD", field="checkpoint", where=where)
        if checkpoints is not None:
            _check(row["checkpoint"] in checkpoints, "UNKNOWN_CHECKPOINT", id=row["checkpoint"], where=where)
    for key in ("entity", "container"):
        if key in row and row[key] is not None:
            _check(_is_str(row[key], ALIAS), "INVALID_FIELD", field=key, where=where)
            if aliases is not None:
                _check(row[key] in aliases, "UNRESOLVED_ENTITY", entity=row[key], where=where)
    if action == "walk":
        _check(_is_int(row["direction"], 0, 255), "INVALID_FIELD", field="direction", where=where)
        _check(_is_int(row["sequence"], 0, 255), "INVALID_FIELD", field="sequence", where=where)
        _check(_is_int(row["fast_walk"], 0, 2**32 - 1), "INVALID_FIELD", field="fast_walk", where=where)
    elif action in ("attack", "double_click", "single_click"):
        pass
    elif action == "pick_up":
        _check(_is_int(row["amount"], 0, 65535), "INVALID_FIELD", field="amount", where=where)
    elif action == "drop":
        _check(_is_int(row["x"], 0, 65535), "INVALID_FIELD", field="x", where=where)
        _check(_is_int(row["y"], 0, 65535), "INVALID_FIELD", field="y", where=where)
        _check(_is_int(row["z"], -128, 127), "INVALID_FIELD", field="z", where=where)
        _check(_is_int(row["slot"], 0, 255), "INVALID_FIELD", field="slot", where=where)
    elif action == "equip":
        _check(_is_int(row["layer"], 0, 255), "INVALID_FIELD", field="layer", where=where)
    elif action in ("status_request", "skills_request", "extended_request"):
        _check(_is_int(row["kind"], 0, 255), "INVALID_FIELD", field="kind", where=where)
    elif action in ("target_object", "target_xyz"):
        _check(_is_int(row["cursor_id"], 0, 2**32 - 1), "INVALID_FIELD", field="cursor_id", where=where)
        _check(_is_int(row["target_type"], 0, 255), "INVALID_FIELD", field="target_type", where=where)
        for key in ("x", "y"):
            _check(_is_int(row[key], 0, 65535), "INVALID_FIELD", field=key, where=where)
        _check(_is_int(row["z"], -32768, 32767), "INVALID_FIELD", field="z", where=where)
        _check(_is_int(row["graphic"], 0, 65535), "INVALID_FIELD", field="graphic", where=where)
    elif action == "target_cancel":
        _check(_is_int(row["mode"], 0, 255), "INVALID_FIELD", field="mode", where=where)
        _check(_is_int(row["cursor_id"], 0, 2**32 - 1), "INVALID_FIELD", field="cursor_id", where=where)
        _check(_is_int(row["target_type"], 0, 255), "INVALID_FIELD", field="target_type", where=where)
    elif action == "close_status":
        pass
    return row


def validate_actions(rows: list[dict], checkpoints: set[str] | None = None, aliases: set[str] | None = None) -> list[dict]:
    _check(isinstance(rows, list), "EXPECTED_LIST")
    for index, row in enumerate(rows):
        validate_action(row, f"expected/actions[{index}]", checkpoints, aliases)
    return rows


# ── Checks ──────────────────────────────────────────────────────────────────


CHECK_COMMON = {"version", "checkpoint", "check", "op", "required"}


def validate_checks(rows: list[dict], timeline: list[dict], aliases: set[str] | None = None) -> list[dict]:
    _check(isinstance(rows, list), "EXPECTED_LIST")
    checkpoint_ids = {r["id"] for r in timeline if r["kind"] == "checkpoint"}
    width = None
    seen = set()
    for index, row in enumerate(rows):
        where = f"checks[{index}]"
        _require_object(row, where)
        _fields(row, CHECK_COMMON | {"path", "expected", "action", "x", "y"}, {"version", "checkpoint", "check"}, where)
        _check(row["version"] == SCHEMA_VERSION, "UNKNOWN_VERSION", version=row["version"], field=f"{where}.version")
        cp = row["checkpoint"]
        _check(_is_str(cp, CHECKPOINT_ID) and (cp == "start" or cp in checkpoint_ids), "UNKNOWN_CHECKPOINT", id=cp, where=where)
        _check(_is_str(row["check"]), "INVALID_FIELD", field="check", where=where)
        key = (cp, row["check"])
        _check(key not in seen, "DUPLICATE_CHECK", checkpoint=cp, check=row["check"])
        seen.add(key)
        if "required" in row:
            _check(type(row["required"]) is bool, "INVALID_FIELD", field="required", where=where)
        op = row.get("op", "equals")
        _check(op in CHECK_OPS, "UNKNOWN_CHECK_OP", op=op, where=where)
        if op in ("equals", "count"):
            _fields(row, CHECK_COMMON | {"path", "expected"}, {"path", "expected"}, where)
            _check(_is_str(row["path"]), "INVALID_FIELD", field="path", where=where)
        elif op == "action_count":
            _fields(row, CHECK_COMMON | {"action", "expected"}, {"action", "expected"}, where)
            _check(row["action"] in ACTION_NAMES, "UNKNOWN_ACTION", action=row["action"], where=where)
            _check(_is_int(row["expected"], 0, MAX_TIMELINE_ROWS), "INVALID_FIELD", field="expected", where=where)
        elif op == "pick":
            _fields(row, CHECK_COMMON | {"x", "y", "expected"}, {"x", "y", "expected"}, where)
            manifest_width = None
            # Bounds are checked by caller-provided manifest in validate_bundle.
            _check(_is_int(row["x"], 0, 4095), "INVALID_FIELD", field="x", where=where)
            _check(_is_int(row["y"], 0, 4095), "INVALID_FIELD", field="y", where=where)
            _check(row["expected"] is None or (_is_str(row["expected"], ALIAS) and (aliases is None or row["expected"] in aliases)), "INVALID_FIELD", field="expected", where=where)
        elif op == "actions":
            _fields(row, CHECK_COMMON, {"version", "checkpoint", "check"}, where)
    return rows


# ── Bootstrap ───────────────────────────────────────────────────────────────


PLAYER_KEYS = {
    "alias",
    "x",
    "y",
    "z",
    "direction",
    "hits",
    "max_hits",
    "hits_percentage",
    "mana",
    "max_mana",
    "stamina",
    "max_stamina",
    "dead",
    "war_mode",
    "notoriety",
    "graphic",
    "hue",
    "weight",
    "gold",
    "strength",
    "dexterity",
    "intelligence",
}
ENTITY_KEYS = {
    "alias",
    "x",
    "y",
    "z",
    "graphic",
    "hue",
    "mobile",
    "dead",
    "amount",
    "container",
    "distance",
    "layer",
    "flags",
    "war_mode",
}
UI_KEYS = {
    "role",
    "kind",
    "gump_type",
    "key",
    "x",
    "y",
    "w",
    "h",
    "visible",
    "enabled",
    "actionable",
    "checked",
    "focused",
    "hovered",
    "selected",
    "page",
    "active",
    "target_page",
    "current",
    "movable",
    "modal",
    "server",
    "serial_alias",
}
BOOTSTRAP_KEYS = {
    "version",
    "fixture",
    "width",
    "height",
    "aliases",
    "view",
    "timing",
    "player",
    "entities",
    "ui",
}


def validate_bootstrap(boot: dict, manifest: dict) -> dict:
    _fields(boot, BOOTSTRAP_KEYS, {"version", "fixture", "width", "height", "aliases", "view", "player", "entities", "ui"}, "bootstrap")
    _check(boot["version"] == SCHEMA_VERSION, "UNKNOWN_VERSION", version=boot["version"], field="bootstrap.version")
    _check(boot["fixture"] == manifest["fixture"], "INCOMPATIBLE_STATE", field="fixture")
    _check(boot["width"] == manifest["width"] and boot["height"] == manifest["height"], "INCOMPATIBLE_STATE", field="view")
    aliases = boot["aliases"]
    _require_object(aliases, "bootstrap.aliases")
    _check("player" in aliases, "MISSING_FIELD", field="bootstrap.aliases.player")
    for name, value in aliases.items():
        _check(_is_str(name, ALIAS), "INVALID_FIELD", field="bootstrap.aliases")
        _check(_is_int(value, 0, 2**32 - 1) or _is_str(value, re.compile(r"(?:0x)?[0-9a-fA-F]{1,16}")), "INVALID_FIELD", field=f"bootstrap.aliases.{name}")
    view = boot["view"]
    _fields(view, {"screen", "map", "width", "height"}, {"screen", "width", "height"}, "bootstrap.view")
    _check(view["screen"] == "in-game", "INCOMPATIBLE_STATE", field="bootstrap.view.screen")
    _check(view["width"] == boot["width"] and view["height"] == boot["height"], "INCOMPATIBLE_STATE", field="bootstrap.view")
    if "map" in view:
        _check(view["map"] is None or _is_int(view["map"], 0, 255), "INVALID_FIELD", field="bootstrap.view.map")
    if "timing" in boot:
        timing = boot["timing"]
        _fields(timing, {"tick_ms", "fps"}, set(), "bootstrap.timing")
        if "tick_ms" in timing:
            _check(_is_int(timing["tick_ms"], 1, 1000), "INVALID_FIELD", field="bootstrap.timing.tick_ms")
        if "fps" in timing:
            _check(_is_int(timing["fps"], 1, 240), "INVALID_FIELD", field="bootstrap.timing.fps")
    player = boot["player"]
    _fields(player, PLAYER_KEYS, {"alias"}, "bootstrap.player")
    _check(player["alias"] == "player", "INCOMPATIBLE_STATE", field="bootstrap.player.alias")
    for name in ("x", "y"):
        _check(_is_int(player[name], 0, 65535), "INVALID_FIELD", field=f"bootstrap.player.{name}")
    if "z" in player:
        _check(_is_int(player["z"], -128, 127), "INVALID_FIELD", field="bootstrap.player.z")
    if "hits" in player and "max_hits" in player:
        _check(_is_int(player["hits"], 0, 65535) and _is_int(player["max_hits"], 0, 65535), "INVALID_FIELD", field="bootstrap.player.hits")
    for i, ent in enumerate(boot["entities"]):
        _fields(ent, ENTITY_KEYS, {"alias"}, f"bootstrap.entities[{i}]")
        _check(_is_str(ent["alias"], ALIAS), "INVALID_FIELD", field="alias", where=f"bootstrap.entities[{i}]")
        if "container" in ent and ent["container"] is not None:
            _check(_is_str(ent["container"], ALIAS), "INVALID_FIELD", field="container", where=f"bootstrap.entities[{i}]")
    for i, node in enumerate(boot["ui"]):
        _fields(node, UI_KEYS, {"role"}, f"bootstrap.ui[{i}]")
        _check(_is_str(node["role"]), "INVALID_FIELD", field="role", where=f"bootstrap.ui[{i}]")
    return boot


# ── Bundle loading/validation ───────────────────────────────────────────────


def declared_aliases(bootstrap: dict | None) -> set[str]:
    aliases = {"player"}
    if bootstrap:
        aliases.update(bootstrap.get("aliases", {}).keys())
        for ent in bootstrap.get("entities", []):
            if isinstance(ent, dict) and isinstance(ent.get("alias"), str):
                aliases.add(ent["alias"])
    return aliases


def validate_bundle_files(path: Path, *, require_complete: bool = False) -> Bundle:
    path = Path(path)
    if path.is_dir():
        bundle_dir = path
    else:
        bundle_dir = path.parent
    manifest_path = bundle_dir / MANIFEST_FILE
    if not manifest_path.is_file():
        raise RecordingError("MISSING_MANIFEST", path=str(manifest_path))
    manifest = strict_loads(manifest_path.read_text(encoding="utf-8"))
    validate_manifest(manifest)
    if require_complete and not manifest["complete"]:
        raise RecordingError("INCOMPLETE_RECORDING", reason=manifest.get("incomplete_reason", "INCOMPLETE"))
    bootstrap = None
    if "bootstrap" in manifest:
        boot_path = bundle_dir / BOOTSTRAP_FILE
        if not boot_path.is_file():
            raise RecordingError("MISSING_BOOTSTRAP", file=BOOTSTRAP_FILE)
        bootstrap = strict_loads(boot_path.read_text(encoding="utf-8"))
        validate_bootstrap(bootstrap, manifest)
    aliases = declared_aliases(bootstrap)
    timeline_path = bundle_dir / TIMELINE_FILE
    if not timeline_path.is_file():
        raise RecordingError("MISSING_TIMELINE", file=TIMELINE_FILE)
    timeline = validate_timeline(strict_load_jsonl(timeline_path, "INVALID_TIMELINE"), manifest, aliases)
    checkpoint_ids = {r["id"] for r in timeline if r["kind"] == "checkpoint"}
    checks_path = bundle_dir / CHECKS_FILE
    checks = []
    if checks_path.is_file():
        checks = validate_checks(strict_load_jsonl(checks_path, "INVALID_CHECKS"), timeline, aliases)
        for i, row in enumerate(checks):
            if row.get("op", "equals") == "pick":
                if not (0 <= row["x"] < manifest["width"] and 0 <= row["y"] < manifest["height"]):
                    raise RecordingError("INVALID_FIELD", field="x", where=f"checks[{i}]")
    actions_path = bundle_dir / ACTIONS_FILE
    actions = []
    if actions_path.is_file():
        actions = validate_actions(
            strict_load_jsonl(actions_path, "INVALID_ACTIONS"), checkpoint_ids, aliases
        )
    for i, row in enumerate(checks):
        if row.get("op") == "actions" and not actions_path.is_file():
            raise RecordingError("MISSING_ACTIONS", where=f"checks[{i}]")
    # Every expected action checkpoint must be a real checkpoint.
    for i, row in enumerate(actions):
        if "checkpoint" in row and row["checkpoint"] not in checkpoint_ids:
            raise RecordingError("UNKNOWN_CHECKPOINT", id=row["checkpoint"], where=f"expected/actions[{i}]")
    return Bundle(path=bundle_dir, manifest=manifest, timeline=timeline, checks=checks, actions=actions, bootstrap=bootstrap)
