"""Private scenario adapter for the visual/interaction audits.

The canonical recording schema/validator lives in tools/blooduo/recording/.
This module mirrors the shared v1 manifest/timeline semantics locally so the
audits can run before/without the canonical module, and integrates with the
canonical validator when it is available.  Input operations not supported by
the canonical schema (key/type/scroll/resize/release) are explicit private
extensions; unsupported rows are reported and block checks.
"""

from __future__ import annotations

import json
import math
import re
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "tools/blooduo"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from detectors import DetectorError, load_rgba  # noqa: E402

SCHEMA_VERSION = 1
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
CASE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
CHECKPOINT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,47}")
ALIAS = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,31}")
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
INPUT_OPS_CANONICAL = ("pointer_move", "pointer_down", "pointer_up")
INPUT_OPS_EXTENDED = ("key", "key_down", "key_up", "type", "scroll", "resize", "release")
SERVER_EVENTS_CANONICAL = ("health", "movement", "target_request")
SERVER_EVENTS_EXTENDED = ("deny_move", "raw_packet")
CHECKPOINT_SAMPLE_LIMIT = 512


class Blocked(Exception):
    """A missing observation/asset/feature keeps dependent checks from passing."""

    def __init__(self, code: str, **details):
        super().__init__(code)
        self.data = {"code": code, **details}


def _reject_duplicates(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise Blocked("DUPLICATE_FIELD", field=key)
        out[key] = value
    return out


def _reject_constant(value):
    raise Blocked("INVALID_NUMBER", value=value)


def strict_loads(text: str):
    try:
        return json.loads(
            text,
            object_pairs_hook=_reject_duplicates,
            parse_constant=_reject_constant,
        )
    except Blocked:
        raise
    except (json.JSONDecodeError, ValueError) as exc:
        raise Blocked("INVALID_JSON", detail=str(exc).splitlines()[0][:120]) from None


def load_jsonl(path: Path) -> list[dict]:
    rows = []
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        raise Blocked("MISSING_TIMELINE", file=str(path)) from None
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = strict_loads(line)
        except Blocked as exc:
            raise Blocked(exc.data["code"], line=number, file=Path(path).name) from None
        if not isinstance(row, dict):
            raise Blocked("EXPECTED_OBJECT", line=number, file=Path(path).name)
        rows.append(row)
    return rows


def dump_jsonl(rows: list[dict]) -> str:
    return "".join(
        json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"
        for row in rows
    )


def _is_int(value, low=None, high=None) -> bool:
    return type(value) is int and (low is None or value >= low) and (high is None or value <= high)


def _is_number(value, low=None, high=None) -> bool:
    if type(value) not in (int, float):
        return False
    if isinstance(value, float) and not math.isfinite(value):
        return False
    return (low is None or value >= low) and (high is None or value <= high)


def _is_str(value, pattern=None, nonempty=True) -> bool:
    if not isinstance(value, str):
        return False
    if nonempty and not value:
        return False
    if pattern is not None and not pattern.fullmatch(value):
        return False
    return True


def _check(condition, code, **details):
    if not condition:
        raise Blocked(code, **details)


def validate_manifest(manifest: dict) -> dict:
    _check(isinstance(manifest, dict), "EXPECTED_OBJECT", field="manifest")
    unknown = sorted(set(manifest) - MANIFEST_KEYS)
    _check(not unknown, "UNKNOWN_FIELD", field=unknown[0], where="manifest") if unknown else None
    required = {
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
    missing = sorted(required - set(manifest))
    _check(not missing, "MISSING_FIELD", field=missing[0] if missing else "", where="manifest") if missing else None
    _check(manifest["version"] == SCHEMA_VERSION, "UNKNOWN_VERSION", field="version")
    _check(_is_str(manifest["case_id"], CASE_ID), "INVALID_FIELD", field="case_id")
    _check(manifest["source"] in ("synthetic", "captured"), "INVALID_FIELD", field="source")
    _check(manifest["fixture"] in FIXTURES, "UNKNOWN_FIXTURE", fixture=manifest.get("fixture"))
    _check(_is_int(manifest["width"], 64, 4096), "INVALID_FIELD", field="width")
    _check(_is_int(manifest["height"], 64, 4096), "INVALID_FIELD", field="height")
    _check(_is_number(manifest["backing_scale"], 0.25, 8), "INVALID_FIELD", field="backing_scale")
    _check(_is_number(manifest["zoom"], 0.1, 8), "INVALID_FIELD", field="zoom")
    _check(type(manifest["complete"]) is bool, "INVALID_FIELD", field="complete")
    if not manifest["complete"]:
        raise Blocked(
            "INCOMPLETE_RECORDING",
            reason=manifest.get("incomplete_reason", "INCOMPLETE"),
        )
    return manifest


def _validate_input_row(row: dict, manifest: dict, where: str) -> bool:
    """Return True when the row uses a documented private extension."""
    op = row.get("op")
    tick, seq, kind = row["tick"], row["seq"], row["kind"]
    if op in INPUT_OPS_CANONICAL:
        allowed = {"tick", "seq", "kind", "op", "button", "x", "y"}
        unknown = sorted(set(row) - allowed)
        _check(not unknown, "UNKNOWN_FIELD", field=unknown[0], where=where) if unknown else None
        _check(_is_int(row.get("x"), 0, manifest["width"] - 1), "INVALID_FIELD", field="x", where=where)
        _check(_is_int(row.get("y"), 0, manifest["height"] - 1), "INVALID_FIELD", field="y", where=where)
        if op in ("pointer_down", "pointer_up"):
            _check(row.get("button") in ("left", "right"), "INVALID_FIELD", field="button", where=where)
        else:
            _check("button" not in row, "UNKNOWN_FIELD", field="button", where=where)
        return False
    if op in INPUT_OPS_EXTENDED:
        if op in ("key", "key_down", "key_up"):
            allowed = {"tick", "seq", "kind", "op", "key"}
            unknown = sorted(set(row) - allowed)
            _check(not unknown, "UNKNOWN_FIELD", field=unknown[0], where=where) if unknown else None
            _check(_is_str(row.get("key")), "INVALID_FIELD", field="key", where=where)
        elif op == "type":
            allowed = {"tick", "seq", "kind", "op", "text"}
            unknown = sorted(set(row) - allowed)
            _check(not unknown, "UNKNOWN_FIELD", field=unknown[0], where=where) if unknown else None
            _check(isinstance(row.get("text"), str) and len(row["text"]) <= 4096, "INVALID_FIELD", field="text", where=where)
        elif op == "scroll":
            allowed = {"tick", "seq", "kind", "op", "x", "y", "button", "count"}
            unknown = sorted(set(row) - allowed)
            _check(not unknown, "UNKNOWN_FIELD", field=unknown[0], where=where) if unknown else None
            _check(_is_int(row.get("x"), 0, manifest["width"] - 1), "INVALID_FIELD", field="x", where=where)
            _check(_is_int(row.get("y"), 0, manifest["height"] - 1), "INVALID_FIELD", field="y", where=where)
            _check(row.get("button", "down") in ("up", "down"), "INVALID_FIELD", field="button", where=where)
            _check(_is_int(row.get("count", 1), 1, 100), "INVALID_FIELD", field="count", where=where)
        elif op == "resize":
            allowed = {"tick", "seq", "kind", "op", "width", "height"}
            unknown = sorted(set(row) - allowed)
            _check(not unknown, "UNKNOWN_FIELD", field=unknown[0], where=where) if unknown else None
            _check(_is_int(row.get("width"), 64, 4096), "INVALID_FIELD", field="width", where=where)
            _check(_is_int(row.get("height"), 64, 4096), "INVALID_FIELD", field="height", where=where)
        elif op == "release":
            unknown = sorted(set(row) - {"tick", "seq", "kind", "op"})
            _check(not unknown, "UNKNOWN_FIELD", field=unknown[0], where=where) if unknown else None
        return True
    raise Blocked("UNSUPPORTED_EVENT", op=op, where=where)


def _validate_server_event(row: dict, manifest: dict, where: str) -> bool:
    event = row.get("event")
    if event == "health":
        allowed = {"tick", "seq", "kind", "event", "entity", "max_hits", "hits"}
        unknown = sorted(set(row) - allowed)
        _check(not unknown, "UNKNOWN_FIELD", field=unknown[0], where=where) if unknown else None
        _check(_is_str(row.get("entity"), ALIAS), "INVALID_FIELD", field="entity", where=where)
        _check(_is_int(row.get("max_hits"), 0, 65535), "INVALID_FIELD", field="max_hits", where=where)
        _check(_is_int(row.get("hits"), 0, 65535), "INVALID_FIELD", field="hits", where=where)
        if row["max_hits"]:
            _check(row["hits"] <= row["max_hits"], "INVALID_FIELD", field="hits", where=where)
        else:
            _check(row["hits"] == 0, "INVALID_FIELD", field="hits", where=where)
        return False
    if event == "target_request":
        allowed = {"tick", "seq", "kind", "event", "state", "cursor_id", "target_type"}
        unknown = sorted(set(row) - allowed)
        _check(not unknown, "UNKNOWN_FIELD", field=unknown[0], where=where) if unknown else None
        if "state" in row:
            _check(_is_int(row["state"], 0, 3), "INVALID_FIELD", field="state", where=where)
        _check(_is_int(row.get("cursor_id"), 0, 2**32 - 1), "INVALID_FIELD", field="cursor_id", where=where)
        _check(_is_int(row.get("target_type"), 0, 255), "INVALID_FIELD", field="target_type", where=where)
        return False
    if event == "movement":
        allowed = {"tick", "seq", "kind", "event", "entity", "x", "y", "z", "direction"}
        unknown = sorted(set(row) - allowed)
        _check(not unknown, "UNKNOWN_FIELD", field=unknown[0], where=where) if unknown else None
        _check(_is_str(row.get("entity"), ALIAS), "INVALID_FIELD", field="entity", where=where)
        for field, low, high in (("x", 0, 65535), ("y", 0, 65535), ("z", -128, 127), ("direction", 0, 7)):
            _check(_is_int(row.get(field), low, high), "INVALID_FIELD", field=field, where=where)
        return False
    if event == "deny_move":
        allowed = {"tick", "seq", "kind", "event", "entity", "code"}
        unknown = sorted(set(row) - allowed)
        _check(not unknown, "UNKNOWN_FIELD", field=unknown[0], where=where) if unknown else None
        if "entity" in row:
            _check(_is_str(row["entity"], ALIAS), "INVALID_FIELD", field="entity", where=where)
        _check(_is_int(row.get("code", 1), 0, 255), "INVALID_FIELD", field="code", where=where)
        return True
    if event == "raw_packet":
        unknown = sorted(set(row) - {"tick", "seq", "kind", "event", "packet"})
        _check(not unknown, "UNKNOWN_FIELD", field=unknown[0], where=where) if unknown else None
        _check(isinstance(row.get("packet"), list) and all(_is_int(v, 0, 255) for v in row["packet"]), "INVALID_FIELD", field="packet", where=where)
        return True
    raise Blocked("UNSUPPORTED_EVENT", event=event, where=where)


def validate_timeline(rows: list[dict], manifest: dict) -> tuple[list[str], set[str]]:
    _check(isinstance(rows, list) and rows, "EMPTY_TIMELINE")
    _check(len(rows) <= 100_000, "TIMELINE_LIMIT")
    expected_tick = 1
    current_tick = None
    seq = -1
    saw_advance = False
    saw_flush = False
    checkpoint_after_flush = False
    checkpoints: set[str] = set()
    extensions: list[str] = []
    for index, row in enumerate(rows):
        where = f"timeline[{index}]"
        _check(isinstance(row, dict), "EXPECTED_OBJECT", where=where)
        _check(set(["tick", "seq", "kind"]) <= set(row), "MISSING_FIELD", where=where)
        tick, row_seq, kind = row["tick"], row["seq"], row["kind"]
        _check(_is_int(tick, 1, 100000), "INVALID_FIELD", field="tick", where=where)
        _check(_is_int(row_seq, 0, 100000), "INVALID_FIELD", field="seq", where=where)
        if tick != current_tick:
            _check(tick == expected_tick, "DISORDERED_TICK", expected=expected_tick, actual=tick, where=where)
            _check(row_seq == 0, "DISORDERED_SEQ", expected=0, actual=row_seq, where=where)
            _check(kind == "advance", "TICK_MUST_START_WITH_ADVANCE", kind=kind, tick=tick, where=where)
            if current_tick is not None:
                _check(saw_flush, "MISSING_FLUSH", tick=current_tick, where=where)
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
            unknown = sorted(set(row) - {"tick", "seq", "kind", "delta_us"})
            _check(not unknown, "UNKNOWN_FIELD", field=unknown[0], where=where) if unknown else None
            _check(row_seq == 0 and not saw_advance, "DISORDERED_ROW", where=where)
            _check(_is_int(row.get("delta_us"), 1, 10_000_000), "INVALID_FIELD", field="delta_us", where=where)
            saw_advance = True
        elif kind == "input":
            _check(not saw_flush, "DISORDERED_ROW", where=where)
            if _validate_input_row(row, manifest, where):
                extensions.append(f"input:{row['op']}")
        elif kind == "flush":
            unknown = sorted(set(row) - {"tick", "seq", "kind"})
            _check(not unknown, "UNKNOWN_FIELD", field=unknown[0], where=where) if unknown else None
            _check(not saw_flush, "DUPLICATE_FLUSH", where=where)
            _check(not checkpoint_after_flush, "DISORDERED_ROW", where=where)
            saw_flush = True
        elif kind == "checkpoint":
            unknown = sorted(set(row) - {"tick", "seq", "kind", "id"})
            _check(not unknown, "UNKNOWN_FIELD", field=unknown[0], where=where) if unknown else None
            _check(saw_flush, "CHECKPOINT_BEFORE_FLUSH", where=where)
            _check(_is_str(row.get("id"), CHECKPOINT_ID), "INVALID_FIELD", field="id", where=where)
            _check(row["id"] not in checkpoints, "DUPLICATE_CHECKPOINT", id=row["id"], where=where)
            checkpoints.add(row["id"])
            checkpoint_after_flush = True
        elif kind == "server_event":
            _check(not saw_flush, "DISORDERED_ROW", where=where)
            if _validate_server_event(row, manifest, where):
                extensions.append(f"server_event:{row['event']}")
        else:
            raise Blocked("UNKNOWN_ROW_KIND", kind=kind, where=where)
    _check(current_tick is not None and saw_advance, "EMPTY_TIMELINE")
    _check(saw_flush, "MISSING_FLUSH", tick=current_tick)
    _check(checkpoints, "MISSING_CHECKPOINT")
    return list(dict.fromkeys(extensions)), checkpoints


@dataclass
class ValidationInfo:
    validator: str
    canonical: str
    extensions: list[str] = field(default_factory=list)
    details: dict | None = None


def validate_with_canonical(manifest: dict, timeline: list[dict], extensions: list[str], bundle_dir: Path | None = None) -> ValidationInfo:
    """Integrate the recording agent's canonical validator when available.

    Full canonical bundles (e.g. the shared example) are validated by
    recording.schema.validate_bundle_files(require_complete=True).  Bundles
    using documented private input extensions are validated locally and marked
    as extended; any other canonical rejection blocks the audit.
    """
    try:
        from recording import schema as canonical  # type: ignore
    except Exception as exc:  # pragma: no cover - canonical module may be absent
        return ValidationInfo("local", "unavailable", extensions, {"import_error": type(exc).__name__})
    try:
        if bundle_dir is not None and (bundle_dir / "manifest.json").is_file():
            canonical.validate_bundle_files(bundle_dir, require_complete=True)
        else:
            canonical.validate_manifest(manifest)
            canonical.validate_timeline(timeline, manifest, canonical.declared_aliases(None))
        return ValidationInfo("recording.schema", "passed", extensions)
    except Exception as exc:
        data = getattr(exc, "data", {"code": type(exc).__name__})
        code = data.get("code", type(exc).__name__)
        if extensions and code in (
            "UNKNOWN_INPUT",
            "UNKNOWN_EVENT",
            "UNKNOWN_FIELD",
            "UNKNOWN_ROW_KIND",
            "MISSING_FIELD",
            "INVALID_FIELD",
        ):
            return ValidationInfo(
                "local-extended",
                "extended",
                extensions,
                {"canonical_code": code, **{k: v for k, v in data.items() if k != "code"}},
            )
        raise Blocked(
            "VALIDATION_FAILED",
            validator="recording.schema",
            canonical_code=code,
            **{k: v for k, v in data.items() if k != "code"},
        ) from None


# ── Synthetic packet helpers (offline fixture extension) ────────────────────


def var_packet(op: int, data: bytes) -> bytes:
    return bytes([op]) + struct.pack(">H", len(data) + 3) + data


def object_78(serial: int, graphic: int, x: int, y: int, z: int = 0, direction: int = 0, hue: int = 0, flags: int = 0, notoriety: int = 0) -> bytes:
    body = struct.pack(">IHHHbBHBB", serial, graphic, x, y, z, direction, hue, flags, notoriety) + struct.pack(">I", 0)
    return var_packet(0x78, body)


def health_packet(serial: int, max_hits: int, hits: int) -> bytes:
    return bytes([0xA1]) + struct.pack(">IHH", serial, max_hits, hits)


def target_request_packet(cursor_id: int, target_type: int, state: int = 0) -> bytes:
    raw = bytes([0x6C, state & 0xFF]) + struct.pack(">I", cursor_id) + bytes([target_type & 0xFF])
    return raw.ljust(19, b"\x01")


def movement_packet(serial: int, x: int, y: int, z: int, direction: int, graphic: int = 0x0190) -> bytes:
    # 0x78 creates/updates both mobiles and items without a prior entity.
    return object_78(serial, graphic, x, y, z, direction)


# ── Runtime bundle validation ───────────────────────────────────────────────


@dataclass
class BundleSpec:
    manifest: dict
    timeline: list[dict]
    validation: ValidationInfo


def validate_bundle_dir(path: Path) -> BundleSpec:
    path = Path(path)
    manifest_path = path / "manifest.json"
    if not manifest_path.is_file():
        raise Blocked("MISSING_MANIFEST", path=str(manifest_path))
    manifest = strict_loads(manifest_path.read_text(encoding="utf-8"))
    validate_manifest(manifest)
    timeline = load_jsonl(path / "timeline.jsonl")
    extensions, _ = validate_timeline(timeline, manifest)
    info = validate_with_canonical(manifest, timeline, extensions, bundle_dir=path)
    return BundleSpec(manifest, timeline, info)


def validate_bundle_data(manifest: dict, timeline: list[dict], bundle_dir: Path | None = None) -> BundleSpec:
    validate_manifest(manifest)
    extensions, _ = validate_timeline(timeline, manifest)
    info = validate_with_canonical(manifest, timeline, extensions, bundle_dir=bundle_dir)
    return BundleSpec(manifest, timeline, info)


# ── Checkpoints / runtime context ───────────────────────────────────────────


def _json_default(value):
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, bytes):
        return list(value)
    return str(value)


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=_json_default), encoding="utf-8")


@dataclass
class CheckpointData:
    name: str
    tick: int
    observation: dict
    images: dict[str, Image.Image]
    paths: dict[str, str]
    evidence: list[str]
    picks: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    events_cursor: int = 0
    logs: list[dict] = field(default_factory=list)
    meta: dict = field(default_factory=dict)


class ScenarioContext:
    def __init__(self, client, run_dir: Path, case_id: str, config: dict, manifest: dict, logger=None):
        self.client = client
        self.run_dir = Path(run_dir)
        self.case_id = case_id
        self.config = config
        self.manifest = manifest
        self.logger = logger or (lambda *a, **k: None)
        self.state: dict[str, Any] = {}
        self.probe_points: list[tuple[int, int]] = []
        self.start_tick: int | None = None
        self.start_event_count: int = 0
        self.checkpoints: dict[str, CheckpointData] = {}
        self.applied_inputs: list[dict] = []
        self.precondition_ok = True
        self.precondition_reasons: list[str] = []
        self.viewport_flags: dict[str, Any] = {}
        self.setup_actions: list[dict] = []
        self.assets = False

    @property
    def evidence(self) -> Path:
        return self.run_dir

    def record_setup(self, op: str, result=None, note: str | None = None):
        row = {"op": op, "tick": self.client.request(tree=False)["tick"]}
        if note:
            row["note"] = note
        if isinstance(result, dict):
            row["result"] = {
                k: v
                for k, v in result.items()
                if k
                in (
                    "screen",
                    "tick",
                    "frame",
                    "width",
                    "height",
                    "backend",
                    "last_packet",
                    "keyboard_owner",
                )
            }
        self.setup_actions.append(row)


def _annotated_full(full: Image.Image, obs: dict, picks: list[dict] | None = None) -> Image.Image:
    image = full.copy()
    draw = ImageDraw.Draw(image)
    px, py = obs.get("pointer_x", 0), obs.get("pointer_y", 0)
    color = "#ff6961" if obs.get("target_cursor") is not None else "#00f8cd"
    if 0 <= px < image.width and 0 <= py < image.height:
        draw.line((px - 8, py, px + 8, py), fill=color, width=2)
        draw.line((px, py - 8, px, py + 8), fill=color, width=2)
        if obs.get("pointer_down") or obs.get("left_down"):
            draw.ellipse((px - 11, py - 11, px + 11, py + 11), outline=color, width=2)
        draw.text((px + 10, max(0, py - 14)), f"({px},{py})", fill="white", stroke_width=2, stroke_fill="black")
    for probe in picks or []:
        x, y = probe["x"], probe["y"]
        if 0 <= x < image.width and 0 <= y < image.height:
            draw.rectangle((x - 2, y - 2, x + 2, y + 2), outline="#ffd166")
    return image


def collect_picks(ctx: ScenarioContext, image: Image.Image | None = None) -> list[dict]:
    from commands import execute

    rows = []
    for point in ctx.probe_points:
        x, y = int(point[0]), int(point[1])
        try:
            result = execute(ctx.client, "pick", {"x": x, "y": y})
            ui = result.get("ui")
            world = result.get("world")
            rows.append(
                {
                    "x": x,
                    "y": y,
                    "ui_key": ui.get("key") if ui else None,
                    "ui_ref": ui.get("ref") if ui else None,
                    "ui_role": ui.get("role") if ui else None,
                    "ui_name": ui.get("name") if ui else None,
                    "world_serial": world.get("serial") if world else None,
                    "world": world,
                    "ui_alpha": image.getpixel((x, y))[3] if image and 0 <= x < image.width and 0 <= y < image.height else None,
                }
            )
        except Exception as exc:
            rows.append({"x": x, "y": y, "error": getattr(exc, "data", {"code": type(exc).__name__})})
    return rows


def capture_checkpoint(ctx: ScenarioContext, name: str, meta: dict | None = None) -> CheckpointData:
    from commands import execute

    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,47}", name):
        raise Blocked("INVALID_CHECKPOINT", id=name)
    cpdir = ctx.run_dir / name
    cpdir.mkdir(parents=True, exist_ok=True)
    try:
        full_obs = ctx.client.request(
            layer="full", tree=True, entities=True, events=True, fresh=True
        )
        full_img = full_obs.pop("_image")
    except Exception as exc:
        raise Blocked("CAPTURE_FAILED", layer="full", error=getattr(exc, "data", {"code": type(exc).__name__})) from None
    layer_images: dict[str, Image.Image] = {"full": full_img}
    for layer in ("ui", "world"):
        try:
            layer_obs = ctx.client.request(layer=layer, tree=False, entities=False, events=False, fresh=True)
            layer_images[layer] = layer_obs.pop("_image")
        except Exception as exc:
            raise Blocked(
                "CAPTURE_FAILED",
                layer=layer,
                error=getattr(exc, "data", {"code": type(exc).__name__}),
            ) from None
    try:
        logs = execute(ctx.client, "logs", {"last": 32})
    except Exception:
        logs = []
    try:
        events_obs = execute(ctx.client, "events", {"last": CHECKPOINT_SAMPLE_LIMIT})
        events = events_obs.get("events", [])
        event_count = events_obs.get("cursor", full_obs.get("event_count", 0))
    except Exception:
        events = full_obs.get("events", [])
        event_count = full_obs.get("event_count", 0)
    picks = collect_picks(ctx, layer_images.get("ui"))
    annotated = _annotated_full(full_img, full_obs, picks)
    paths = {
        "observation": f"{name}/observation.json",
        "full": f"{name}/full.png",
        "ui": f"{name}/ui.png",
        "world": f"{name}/world.png",
        "annotated": f"{name}/annotated.png",
    }
    full_img.save(cpdir / "full.png", compress_level=1)
    layer_images["ui"].save(cpdir / "ui.png", compress_level=1)
    layer_images["world"].save(cpdir / "world.png", compress_level=1)
    annotated.save(cpdir / "annotated.png", compress_level=1)
    observation = {
        "version": 1,
        "case_id": ctx.case_id,
        "checkpoint": name,
        "tick": full_obs.get("tick"),
        "observation": {k: v for k, v in full_obs.items() if k != "_image"},
        "events_cursor": event_count,
        "events": events,
        "recent_inputs": logs,
        "picks": picks,
        "config": ctx.config,
        "requested": {"width": ctx.manifest["width"], "height": ctx.manifest["height"]},
        "layer_capture": {
            "full": list(full_img.size),
            "ui": list(layer_images["ui"].size),
            "world": list(layer_images["world"].size),
            "backend": full_obs.get("backend"),
            "assets": full_obs.get("assets"),
            "overlay": full_obs.get("overlay"),
        },
        "meta": meta or {},
    }
    _write_json(cpdir / "observation.json", observation)
    evidence = [paths["observation"], paths["full"], paths["ui"], paths["world"], paths["annotated"]]
    cp = CheckpointData(
        name=name,
        tick=full_obs.get("tick", 0),
        observation=observation,
        images={**layer_images, "annotated": annotated},
        paths=paths,
        evidence=evidence,
        picks=picks,
        events=events,
        events_cursor=event_count,
        logs=logs,
        meta=meta or {},
    )
    ctx.checkpoints[name] = cp
    return cp


# ── Timeline execution ──────────────────────────────────────────────────────


def _pointer_target(row):
    return [int(row["x"]), int(row["y"])]


def _resolve_entity_alias(ctx: ScenarioContext, alias: str) -> int:
    if alias == "player":
        player = ctx.client.request(tree=False).get("player")
        if not player or not player.get("serial"):
            raise Blocked("UNRESOLVED_ENTITY", entity=alias, reason="player_missing")
        return int(player["serial"])
    value = ctx.state.get("aliases", {}).get(alias)
    if value is None:
        raise Blocked("UNRESOLVED_ENTITY", entity=alias)
    return int(value)


def apply_event(ctx: ScenarioContext, row: dict) -> dict:
    from commands import execute

    kind = row["kind"]
    before = ctx.client.request(tree=False)
    before_tick = before["tick"]
    try:
        if kind == "input":
            op = row["op"]
            if op == "pointer_move":
                result = execute(ctx.client, "hover", {"target": _pointer_target(row)})
            elif op == "pointer_down":
                result = execute(
                    ctx.client,
                    "mousedown",
                    {"target": _pointer_target(row), "button": row.get("button", "left")},
                )
            elif op == "pointer_up":
                result = execute(
                    ctx.client,
                    "mouseup",
                    {"target": _pointer_target(row), "button": row.get("button", "left")},
                )
            elif op in ("key", "key_down", "key_up"):
                command = {"key": "press", "key_down": "keydown", "key_up": "keyup"}[op]
                result = execute(ctx.client, command, {"key": row["key"]})
            elif op == "type":
                result = execute(ctx.client, "type", {"text": row["text"]})
            elif op == "scroll":
                result = execute(
                    ctx.client,
                    "scroll",
                    {
                        "target": _pointer_target(row),
                        "button": row.get("button", "down"),
                        "count": row.get("count", 1),
                    },
                )
            elif op == "resize":
                result = execute(ctx.client, "resize", {"width": row["width"], "height": row["height"]})
            elif op == "release":
                result = execute(ctx.client, "release", {})
            else:  # validated earlier
                raise Blocked("UNSUPPORTED_EVENT", op=op)
        elif kind == "server_event":
            event = row["event"]
            if event == "health":
                serial = _resolve_entity_alias(ctx, row["entity"])
                packet = health_packet(serial, row["max_hits"], row["hits"])
            elif event == "target_request":
                packet = target_request_packet(row["cursor_id"], row["target_type"], row.get("state", 0))
            elif event == "movement":
                serial = _resolve_entity_alias(ctx, row["entity"])
                packet = movement_packet(serial, row["x"], row["y"], row["z"], row["direction"])
            elif event == "deny_move":
                if "entity" in row:
                    _ = _resolve_entity_alias(ctx, row["entity"])
                packet = bytes([0x27, row.get("code", 1) & 0xFF])
            elif event == "raw_packet":
                packet = bytes(row["packet"])
            else:
                raise Blocked("UNSUPPORTED_EVENT", event=event)
            result = ctx.client.request("feed", packet=list(packet))
            result = {
                k: result.get(k)
                for k in ("tick", "frame", "screen", "last_packet", "width", "height")
            }
        else:
            raise Blocked("UNSUPPORTED_EVENT", kind=kind)
    except Blocked:
        raise
    except Exception as exc:
        data = getattr(exc, "data", {"code": type(exc).__name__})
        raise Blocked("DRIVER_ERROR", event=row, error=data) from None
    after = ctx.client.request(tree=False)
    record = {
        "tick": row["tick"],
        "seq": row["seq"],
        "kind": kind,
        "row": row,
        "before_tick": before_tick,
        "after_tick": after["tick"],
        "delta_ticks": after["tick"] - before_tick,
    }
    if isinstance(result, dict):
        record["result"] = {
            k: v
            for k, v in result.items()
            if k
            in (
                "tick",
                "frame",
                "width",
                "height",
                "last_packet",
                "keyboard_owner",
                "target_cursor",
                "targeting",
                "last_target",
                "selected_target",
                "left_down",
                "right_down",
                "held_item",
                "drop_target",
                "pointer_x",
                "pointer_y",
            )
        }
    ctx.applied_inputs.append(record)
    return record


def group_timeline(timeline: list[dict]) -> list[dict]:
    groups = []
    current = None
    for row in timeline:
        if current is None or row["tick"] != current["tick"]:
            current = {"tick": row["tick"], "rows": [], "advance": None, "events": [], "checkpoints": []}
            groups.append(current)
        current["rows"].append(row)
        if row["kind"] == "advance":
            current["advance"] = row
        elif row["kind"] in ("input", "server_event"):
            current["events"].append(row)
        elif row["kind"] == "checkpoint":
            current["checkpoints"].append(row)
    return groups


def run_timeline(ctx: ScenarioContext, timeline: list[dict], on_checkpoint) -> dict:
    from commands import execute

    fps = ctx.client.request(tree=False).get("fps") or 60
    tick_ms = max(1, 1000 // max(int(fps), 1))
    tick_us = tick_ms * 1000
    audit = []
    for group in group_timeline(timeline):
        tick = group["tick"]
        advance = group["advance"]
        delta_us = advance["delta_us"]
        if delta_us % tick_us != 0:
            raise Blocked(
                "UNSUPPORTED_TIMING",
                tick=tick,
                delta_us=delta_us,
                tick_us=tick_us,
                reason="delta_us is not an exact multiple of the session tick",
            )
        expected_ticks = delta_us // tick_us
        events = group["events"]
        if len(events) > 1:
            raise Blocked(
                "UNSUPPORTED_TIMING",
                tick=tick,
                events=len(events),
                reason=(
                    "offline driver advances one session tick per input/packet request; "
                    "multiple injected events in one tick require an input queue that "
                    "flushes without advancing"
                ),
            )
        if events and expected_ticks != 1:
            raise Blocked(
                "UNSUPPORTED_TIMING",
                tick=tick,
                delta_us=delta_us,
                events=1,
                reason="single event requests advance exactly one driver tick",
            )
        before = ctx.client.request(tree=False)
        before_tick = before["tick"]
        applied = []
        if events:
            applied.append(apply_event(ctx, events[0]))
        else:
            execute(ctx.client, "step", {"count": expected_ticks})
        after_tick = ctx.client.request(tree=False)["tick"]
        actual_delta = after_tick - before_tick
        if actual_delta != expected_ticks:
            raise Blocked(
                "TICK_DRIFT",
                tick=tick,
                expected_ticks=expected_ticks,
                actual_ticks=actual_delta,
            )
        entry = {
            "tick": tick,
            "expected_ticks": expected_ticks,
            "before_tick": before_tick,
            "after_tick": after_tick,
            "events": applied,
            "checkpoints": [],
        }
        for cp_row in group["checkpoints"]:
            cp = capture_checkpoint(
                ctx,
                cp_row["id"],
                meta={"timeline_tick": tick, "seq": cp_row["seq"], "events": applied},
            )
            entry["checkpoints"].append(cp_row["id"])
            if on_checkpoint is not None:
                on_checkpoint(cp)
        audit.append(entry)
    return {"tick_us": tick_us, "groups": audit, "applied_inputs": ctx.applied_inputs}
