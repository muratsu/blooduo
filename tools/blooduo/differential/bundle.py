"""Shared v1 bundle reader/writer for differential testing.

Integrates with the canonical recording schema/validator in
``tools/blooduo/recording/schema.py`` without modifying it.  A differential
bundle is a canonical v1 bundle (manifest.json, timeline.jsonl, checks.jsonl,
optional expected/actions.jsonl and bootstrap.json) plus optional client
observation streams written by each runner.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "tools/blooduo"
RECORDING = TOOLS / "recording"
for _entry in (str(TOOLS), str(RECORDING)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

try:  # direct import of the canonical standalone validator
    from schema import (  # type: ignore
        RecordingError,
        dump_jsonl,
        strict_load_jsonl,
        validate_bundle_files,
        validate_manifest,
        validate_timeline,
        validate_checks,
        validate_actions,
    )
except ImportError as _exc:  # pragma: no cover - import guard
    raise SystemExit(f"canonical recording schema unavailable: {_exc}") from _exc


class Blocked(Exception):
    """A missing observation/asset/reference blocks dependent checks."""

    def __init__(self, code: str, **details):
        super().__init__(code)
        self.data = {"code": code, **details}


def canonical_json(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def compute_fixture_digest(bundle_dir) -> str:
    """Digest of every canonical fixture input (never results or reports)."""
    path = Path(bundle_dir)
    parts: list[str] = []
    for name in (
        "manifest.json",
        "timeline.jsonl",
        "checks.jsonl",
        "expected/actions.jsonl",
        "bootstrap.json",
    ):
        file = path / name
        if file.is_file():
            # Parse and re-serialize so whitespace changes do not change identity.
            text = file.read_text(encoding="utf-8")
            try:
                if name.endswith(".jsonl"):
                    rows = [json.loads(line) for line in text.splitlines() if line.strip()]
                    payload = canonical_json(rows)
                else:
                    payload = canonical_json(json.loads(text))
            except (json.JSONDecodeError, ValueError) as exc:
                raise Blocked("INVALID_FIXTURE", file=name, detail=str(exc)[:120]) from None
            parts.append(f"{name}:{sha256_text(payload)}")
    if not parts:
        raise Blocked("EMPTY_BUNDLE", path=str(path))
    return sha256_text("\n".join(parts))


def load_bundle(path, *, require_complete: bool = False) -> dict:
    """Validate a canonical v1 bundle and return its parsed contents + digest."""
    bundle_dir = Path(path)
    if not bundle_dir.is_dir():
        raise Blocked("MISSING_BUNDLE", path=str(bundle_dir))
    try:
        bundle = validate_bundle_files(bundle_dir, require_complete=require_complete)
    except RecordingError as exc:
        raise Blocked(exc.data["code"], **{k: v for k, v in exc.data.items() if k != "code"}) from None
    try:
        digest = compute_fixture_digest(bundle_dir)
    except Blocked:
        raise
    checkpoint_order = [row["id"] for row in bundle.timeline if row["kind"] == "checkpoint"]
    return {
        "path": str(bundle_dir),
        "manifest": bundle.manifest,
        "timeline": bundle.timeline,
        "checks": bundle.checks,
        "actions": bundle.actions,
        "bootstrap": bundle.bootstrap,
        "fixture_digest": digest,
        "checkpoint_order": checkpoint_order,
        "case_id": bundle.case_id,
    }


def materialize_bundle(directory, *, manifest, timeline, checks=(), actions=(), bootstrap=None) -> Path:
    """Write a canonical v1 bundle after validating it with the canonical schema."""
    out = Path(directory)
    out.mkdir(parents=True, exist_ok=True)
    manifest = dict(manifest)
    if bootstrap is not None:
        manifest["bootstrap"] = "bootstrap.json"
    # Use an in-memory validation path identical to validate_bundle_files pieces.
    validate_manifest(manifest)
    aliases = None
    if bootstrap is not None:
        from schema import declared_aliases, validate_bootstrap  # type: ignore

        validate_bootstrap(bootstrap, manifest)
        aliases = declared_aliases(bootstrap)
    validate_timeline(list(timeline), manifest, aliases)
    checkpoint_ids = {r["id"] for r in timeline if r["kind"] == "checkpoint"}
    if checks:
        validate_checks(list(checks), list(timeline), aliases)
    if actions:
        validate_actions(list(actions), checkpoint_ids, aliases)
    (out / "manifest.json").write_text(
        json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (out / "timeline.jsonl").write_text(dump_jsonl(list(timeline)), encoding="utf-8")
    if checks:
        (out / "checks.jsonl").write_text(dump_jsonl(list(checks)), encoding="utf-8")
    if actions:
        (out / "expected").mkdir(exist_ok=True)
        (out / "expected/actions.jsonl").write_text(dump_jsonl(list(actions)), encoding="utf-8")
    if bootstrap is not None:
        (out / "bootstrap.json").write_text(
            json.dumps(bootstrap, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    elif (out / "bootstrap.json").exists():
        (out / "bootstrap.json").unlink()
    return out


def default_data_dir() -> str | None:
    env = os.environ.get("BLOODUO_DATA_DIR")
    if env:
        return env
    fallback = Path.home() / "Downloads" / "Ultima Online Classic"
    return str(fallback) if fallback.is_dir() else None
