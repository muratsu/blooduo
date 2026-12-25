"""Opt-in bounded recorder built on the passive Blood session trace.

Default off: constructing a Recorder writes nothing. `start()` is the explicit
opt-in control, only valid after world entry at a stable boundary. Rows remain
in memory until `stop()`; no frame-loop disk writes occur.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path

try:
    from .schema import (
        ACTION_NAMES,
        CHECKPOINT_ID,
        MANIFEST_FILE,
        TIMELINE_FILE,
        CHECKS_FILE,
        ACTIONS_FILE,
        BOOTSTRAP_FILE,
        RecordingError,
        dump_jsonl,
        validate_bundle_files,
    )
    from .normalize import (
        AliasTable,
        build_bootstrap,
        normalize_action,
        normalize_actions,
        timeline_event_from_row,
    )
    from .packets import packet_for_event
except ImportError:
    from schema import (
        ACTION_NAMES,
        CHECKPOINT_ID,
        MANIFEST_FILE,
        TIMELINE_FILE,
        CHECKS_FILE,
        ACTIONS_FILE,
        BOOTSTRAP_FILE,
        RecordingError,
        dump_jsonl,
        validate_bundle_files,
    )
    from normalize import (
        AliasTable,
        build_bootstrap,
        normalize_action,
        normalize_actions,
        timeline_event_from_row,
    )
    from packets import packet_for_event


CHECKPOINT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,47}")
CASE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
ERROR_CODE_RE = re.compile(r"[A-Z][A-Z0-9_]{1,47}")


def safe_code(value) -> str:
    """Never store an arbitrary error string or payload in metadata."""
    return value if isinstance(value, str) and ERROR_CODE_RE.fullmatch(value) else "UNKNOWN_ERROR"


def _atomic_write(path: Path, text: str, writer=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    (writer or _default_write)(tmp, text)
    tmp.replace(path)


def _default_write(path: Path, text: str):
    with path.open("w", encoding="utf-8") as handle:
        handle.write(text)


def default_compatibility(obs: dict, *, scale=1, zoom=1, data_dir=None) -> dict:
    """Compatibility identifiers without including local paths or account data."""
    revision = os.environ.get("BLOODUO_BUILD_REVISION", "").strip()
    if not revision:
        head = Path(__file__).resolve().parents[3] / ".git" / "HEAD"
        try:
            raw = head.read_text().strip()
            if raw.startswith("ref: "):
                ref = head.parent / raw[5:]
                revision = ref.read_text().strip()[:12]
            else:
                revision = raw[:12]
        except OSError:
            revision = "unknown"
    assets = "synthetic"
    actual_dir = data_dir or os.environ.get("BLOODUO_DATA_DIR")
    if actual_dir:
        digest = hashlib.sha256()
        root = Path(actual_dir)
        try:
            entries = sorted(
                (p.name, p.stat().st_size)
                for p in root.iterdir()
                if p.is_file()
            )
            for name, size in entries:
                digest.update(f"{name}:{size};".encode())
            assets = digest.hexdigest()[:16]
        except OSError:
            assets = "unavailable"
    return {
        "protocol": 63,
        "client_version": "7.0.60.0",
        "assets": assets,
        "build_revision": revision or "unknown",
        "settings": {
            "fps": int(obs.get("fps", 60)),
            "width": int(obs.get("width", 640)),
            "height": int(obs.get("height", 480)),
            "backend": str(obs.get("backend", "software")),
            "zoom": zoom,
            "scale": scale,
        },
    }


class Recorder:
    def __init__(
        self,
        fixture: str,
        *,
        width: int = 640,
        height: int = 480,
        backing_scale=1,
        zoom=1,
        max_rows: int = 2048,
        max_duration_ms: int = 60_000,
        max_disk_bytes: int = 4_000_000,
        source: str = "captured",
        writer=None,
    ):
        if fixture not in (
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
        ):
            raise RecordingError("UNKNOWN_FIXTURE", fixture=fixture)
        self.fixture = fixture
        self.width = int(width)
        self.height = int(height)
        self.backing_scale = backing_scale
        self.zoom = zoom
        self.max_rows = int(max_rows)
        self.max_duration_ms = int(max_duration_ms)
        self.max_disk_bytes = int(max_disk_bytes)
        self.source = source
        self._writer = writer

        # Default off: nothing is observed or written until start().
        self.enabled = False
        self.started = False
        self.active = False
        self.reason = ""
        self.reason_counts: dict[str, int] = {}
        self.unsupported_count = 0
        self.trace_rows: list[dict] = []
        self.checkpoints: list[tuple[int, str]] = []
        self.queue_high_water = 0
        self.start_tick = 0
        self.start_now_ms = 0
        self.duration_ms = 0
        self.aliases: AliasTable | None = None
        self.bootstrap: dict | None = None
        self.compatibility: dict | None = None
        self.observed_events: dict[str, int] = {}
        self._last_obs: dict | None = None
        self._runtime_stopped = False
        self._stopped_obs: dict | None = None

    # ── reason codes without payloads ───────────────────────────────────────

    def _mark(self, code: str):
        if not code:
            return
        self.reason_counts[code] = self.reason_counts.get(code, 0) + 1
        if not self.reason:
            self.reason = code

    def mark_unsupported(self, code: str = "UNSUPPORTED_INPUT"):
        self._mark(code)

    # ── explicit opt-in start ───────────────────────────────────────────────

    def start(self, client, *, compatibility: dict | None = None):
        if self.started:
            raise RecordingError("RECORDING_ALREADY_STARTED")
        obs = client.request(entities=True, tree=True)
        if obs.get("screen") != "in-game" or not obs.get("player"):
            raise RecordingError("NEED_WORLD_ENTRY")
        unstable = [
            field
            for field in ("held_item", "dragging", "target_cursor")
            if obs.get(field) is not None
        ]
        if obs.get("targeting") or "targeting" in unstable:
            unstable.append("targeting")
        for field in ("left_down", "right_down", "keys_down"):
            if obs.get(field):
                unstable.append(field)
        if unstable:
            raise RecordingError("RECORDING_NOT_STABLE", field=unstable[0])
        begin = client.request("record_begin", tree=False, events=False)
        if begin.get("error"):
            raise RecordingError(safe_code(begin["error"]), phase="record_begin")
        self._last_obs = begin
        self.start_tick = int(obs.get("tick", 0))
        self.start_now_ms = int(obs.get("now_ms", 0))
        self.aliases = AliasTable.from_observation(obs)
        self.bootstrap = build_bootstrap(
            obs,
            self.aliases,
            manifest_fixture=self.fixture,
            width=self.width,
            height=self.height,
        )
        self.compatibility = compatibility or default_compatibility(
            obs, scale=self.backing_scale, zoom=self.zoom
        )
        self.enabled = True
        self.started = True
        self.active = True
        self._runtime_stopped = False
        self.trace_rows = list(begin.get("recording", {}).get("rows", []))
        return self.bootstrap

    # ── bounded interaction controls ────────────────────────────────────────

    def _refresh(self, client):
        if self._runtime_stopped or not self.started:
            return self._last_obs or {}
        resp = client.request("record_drain", tree=False, events=False)
        if resp.get("error"):
            self._mark(safe_code(resp["error"]))
            return resp
        self._absorb_trace(resp)
        self._last_obs = resp
        if resp.get("screen") != "in-game":
            self._mark("LOGOUT")
            self._stop_runtime(client)
        return resp

    def _absorb_trace(self, resp: dict):
        rec = resp.get("recording", {})
        self.trace_rows = list(rec.get("rows", []))
        self.queue_high_water = max(self.queue_high_water, int(rec.get("high_water", 0)))
        self.unsupported_count = max(self.unsupported_count, int(rec.get("unsupported", 0)))
        if rec.get("overflow"):
            self._mark("QUEUE_OVERFLOW")
        if rec.get("reason"):
            self._mark(rec["reason"])
        if len(self.trace_rows) > self.max_rows:
            self._mark("QUEUE_OVERFLOW")
        self.duration_ms = max(
            self.duration_ms,
            sum(
                int(row.get("delta_us", 0))
                for row in self.trace_rows
                if row.get("kind") == "advance"
            )
            // 1000,
        )
        if self.duration_ms > self.max_duration_ms:
            self._mark("DURATION_LIMIT")
        counts: dict[str, int] = {}
        for row in self.trace_rows:
            if row.get("kind") == "server_event" and row.get("event"):
                counts[row["event"]] = counts.get(row["event"], 0) + 1
        self.observed_events = counts

    def _stop_runtime(self, client):
        if self._runtime_stopped or not self.started:
            return
        self._runtime_stopped = True
        self.active = False
        try:
            resp = client.request("record_end", tree=False, events=False)
            self._stopped_obs = resp
            if not resp.get("error"):
                self._absorb_trace(resp)
            else:
                self._mark(safe_code(resp["error"]))
        except Exception:
            self._mark("MISSING_DEPENDENCY")

    def queue_input(self, client, op: str, x: int, y: int, button: str | None = None):
        if not self.active:
            raise RecordingError("RECORDING_INACTIVE")
        if op not in ("pointer_move", "pointer_down", "pointer_up"):
            self._mark("UNSUPPORTED_INPUT")
            raise RecordingError("UNSUPPORTED_INPUT")
        if not (0 <= x < self.width and 0 <= y < self.height):
            raise RecordingError("INVALID_FIELD", field="x")
        if op in ("pointer_down", "pointer_up") and button not in ("left", "right"):
            raise RecordingError("INVALID_FIELD", field="button")
        if op == "pointer_move" and button not in (None, ""):
            raise RecordingError("UNKNOWN_FIELD", field="button")
        resp = client.request(
            "queue",
            tree=False,
            events=False,
            input_op=op,
            x=x,
            y=y,
            button=button or "",
        )
        if resp.get("error"):
            raise RecordingError(safe_code(resp["error"]))
        return resp

    def queue_event(self, client, event_row: dict):
        if not self.active:
            raise RecordingError("RECORDING_INACTIVE")
        player = (self._last_obs or {}).get("player") or {}
        try:
            packet = packet_for_event(event_row, self.aliases, player)
        except RecordingError as exc:
            self._mark(exc.data["code"])
            raise
        resp = client.request(
            "queue_packet", tree=False, events=False, packet=list(packet)
        )
        if resp.get("error"):
            raise RecordingError(safe_code(resp["error"]))
        return resp

    def step(self, client, count: int = 1):
        if not self.active:
            raise RecordingError("RECORDING_INACTIVE")
        resp = client.request("step", count=count, tree=False, events=False)
        if resp.get("error"):
            self._mark(safe_code(resp["error"]))
            raise RecordingError(safe_code(resp["error"]))
        self._refresh(client)
        return resp

    def checkpoint(self, client, checkpoint_id: str):
        if not self.active:
            raise RecordingError("RECORDING_INACTIVE")
        if not isinstance(checkpoint_id, str) or not CHECKPOINT_RE.fullmatch(checkpoint_id):
            raise RecordingError("INVALID_CHECKPOINT")
        if any(name == checkpoint_id for _, name in self.checkpoints):
            raise RecordingError("DUPLICATE_CHECKPOINT", id=checkpoint_id)
        self._refresh(client)
        rel_tick = sum(1 for row in self.trace_rows if row.get("kind") == "advance")
        if rel_tick < 1:
            raise RecordingError("CHECKPOINT_BEFORE_TICK")
        self.checkpoints.append((rel_tick, checkpoint_id))
        return rel_tick

    # ── conversion from runtime trace to canonical bundle ───────────────────

    def _build_timeline(self):
        rows = self.trace_rows
        advances = [r for r in rows if r.get("kind") == "advance"]
        rel_by_abs: dict[int, int] = {}
        groups: dict[int, dict] = {}
        for index, row in enumerate(advances):
            rel = index + 1
            abs_tick = int(row.get("tick", 0))
            rel_by_abs[abs_tick] = rel
            groups[rel] = {
                "delta_us": int(row.get("delta_us", 0)),
                "rows": [],
            }
        for row in rows:
            kind = row.get("kind")
            if kind == "advance" or kind == "outgoing":
                continue
            abs_tick = int(row.get("tick", 0))
            rel = rel_by_abs.get(abs_tick)
            if rel is None:
                self._mark("INCOMPLETE")
                continue
            groups[rel]["rows"].append(row)
        if not groups:
            self._mark("INCOMPLETE")
            return [], []
        checkpoints_by_tick: dict[int, list[str]] = {}
        if not self.checkpoints:
            last_rel = max(groups)
            self.checkpoints.append((last_rel, "end"))
        for rel, name in self.checkpoints:
            checkpoints_by_tick.setdefault(rel, []).append(name)
        timeline = []
        for rel in sorted(groups):
            group = groups[rel]
            seq = 0
            timeline.append(
                {
                    "tick": rel,
                    "seq": seq,
                    "kind": "advance",
                    "delta_us": group["delta_us"],
                }
            )
            seq += 1
            saw_flush = False
            for row in group["rows"]:
                kind = row.get("kind")
                if kind == "input":
                    rec = {
                        "tick": rel,
                        "seq": seq,
                        "kind": "input",
                        "op": row.get("op", ""),
                        "x": int(row.get("x", 0)),
                        "y": int(row.get("y", 0)),
                    }
                    if row.get("op") in ("pointer_down", "pointer_up"):
                        rec["button"] = row.get("button", "")
                    timeline.append(rec)
                    seq += 1
                elif kind == "server_event":
                    ev = timeline_event_from_row(row, self.aliases)
                    if ev is None:
                        self._mark("UNKNOWN_EVENT")
                        continue
                    rec = {"tick": rel, "seq": seq, "kind": "server_event", **ev}
                    timeline.append(rec)
                    seq += 1
                elif kind == "flush":
                    if saw_flush:
                        self._mark("INCOMPLETE")
                        continue
                    timeline.append({"tick": rel, "seq": seq, "kind": "flush"})
                    seq += 1
                    saw_flush = True
            if not saw_flush:
                self._mark("INCOMPLETE")
                timeline.append({"tick": rel, "seq": seq, "kind": "flush"})
                seq += 1
            for name in checkpoints_by_tick.get(rel, []):
                timeline.append(
                    {"tick": rel, "seq": seq, "kind": "checkpoint", "id": name}
                )
                seq += 1
        return timeline, checkpoints_by_tick

    def _expected_actions(self):
        rows = []
        for row in self.trace_rows:
            if row.get("kind") != "outgoing":
                continue
            action = normalize_action(row, self.aliases)
            if action.get("action") not in ACTION_NAMES:
                self._mark("UNSUPPORTED_OUTGOING")
                continue
            rows.append(action)
        return rows

    def _manifest(self, complete: bool, attachments: dict, duration_ms: int, disk_bytes: int):
        manifest = {
            "version": 1,
            "case_id": attachments["case_id"],
            "source": self.source,
            "fixture": self.fixture,
            "width": self.width,
            "height": self.height,
            "backing_scale": self.backing_scale,
            "zoom": self.zoom,
            "complete": complete,
        }
        if self.bootstrap is not None:
            manifest["bootstrap"] = BOOTSTRAP_FILE
        if self.compatibility is not None:
            manifest["compatibility"] = self.compatibility
        unsupporteded = sum(
            count
            for code, count in self.reason_counts.items()
            if code.startswith("UNSUPPORTED_")
        )
        manifest["event_coverage"] = {
            "observed": dict(sorted(self.observed_events.items())),
            "unsupported": max(self.unsupported_count, unsupporteded),
            "unsupported_events": sorted(
                code
                for code in self.reason_counts
                if code.startswith("UNSUPPORTED_")
            ),
        }
        manifest["recording"] = {
            "enabled": True,
            "queue_high_water": self.queue_high_water,
            "max_rows": self.max_rows,
            "duration_ms": duration_ms,
            "disk_bytes": disk_bytes,
            "dropped": max(0, len(self.trace_rows) - self.max_rows),
        }
        if not complete:
            manifest["incomplete_reason"] = self.reason or "INCOMPLETE"
        return manifest

    def stop(
        self,
        client,
        output_dir,
        *,
        case_id: str,
        checks: list[dict] | None = None,
        expected_actions: bool = True,
    ):
        if not self.started:
            # Recording disabled: produce no files and no directory.
            return None
        if not isinstance(case_id, str) or not CASE_RE.fullmatch(case_id):
            raise RecordingError("INVALID_FIELD", field="case_id")
        was_active = self.active
        if self.active:
            self._stop_runtime(client)
        if not was_active and self._stopped_obs is None:
            self._absorb_trace({"recording": {"rows": self.trace_rows}})
        self.enabled = False
        timeline, _ = self._build_timeline()
        actions = self._expected_actions() if expected_actions else []
        last_cp = self.checkpoints[-1][1] if self.checkpoints else None
        if checks is None:
            checks = [
                {
                    "version": 1,
                    "checkpoint": last_cp or "end",
                    "check": "outgoing_actions",
                    "op": "actions",
                }
            ]
        else:
            checks = [dict(row) for row in checks]
        if self.bootstrap is not None and self.aliases is not None:
            self.bootstrap["aliases"] = self.aliases.mapping()

        payloads = {}
        payloads[TIMELINE_FILE] = dump_jsonl(timeline)
        if self.bootstrap is not None:
            payloads[BOOTSTRAP_FILE] = json.dumps(
                self.bootstrap, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            )
        if checks:
            payloads[CHECKS_FILE] = dump_jsonl(checks)
        if expected_actions:
            payloads[ACTIONS_FILE] = dump_jsonl(actions)
        disk_bytes = sum(len(text.encode()) for text in payloads.values()) + 512
        complete = (
            not self.reason
            and not self.reason_counts
            and self.unsupported_count == 0
            and len(timeline) > 0
        )
        if disk_bytes > self.max_disk_bytes:
            self._mark("DISK_LIMIT")
            complete = False
        output = Path(output_dir)
        attachments = {"case_id": case_id}
        manifest = self._manifest(complete, attachments, self.duration_ms, disk_bytes)
        if not complete:
            # Never leave a partial bundle that could appear complete.
            manifest["complete"] = False
            manifest.setdefault("incomplete_reason", self.reason or "INCOMPLETE")
            output.mkdir(mode=0o700, parents=True, exist_ok=True)
            if disk_bytes > self.max_disk_bytes:
                # Disk budget exceeded: only metadata may be written.
                payloads = {}
            return self._write_bundle(output, manifest, payloads)
        return self._write_bundle(output, manifest, payloads)

    def _write_bundle(self, output: Path, manifest: dict, payloads: dict):
        output.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            for relative, text in payloads.items():
                _atomic_write(output / relative, text, self._writer)
            _atomic_write(
                output / MANIFEST_FILE,
                json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False),
                self._writer,
            )
            # Validate what was just written; an invalid bundle cannot pass.
            validate_bundle_files(output, require_complete=False)
        except Exception as exc:
            interrupted = dict(manifest)
            interrupted["complete"] = False
            interrupted["incomplete_reason"] = "INTERRUPTED_WRITE"
            try:
                output.mkdir(mode=0o700, parents=True, exist_ok=True)
                _atomic_write(
                    output / MANIFEST_FILE,
                    json.dumps(interrupted, sort_keys=True, separators=(",", ":"), ensure_ascii=False),
                )
            except Exception:
                pass
            if isinstance(exc, RecordingError):
                raise
            raise RecordingError("INTERRUPTED_WRITE") from None
        return output
