"""Offline/native gameplay audit runner and report writer."""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TOOLS = ROOT / "tools/blooduo"
TESTS = ROOT / "tests/polish/audits"
for path in (str(HERE), str(TOOLS), str(TESTS)):
    if path not in sys.path:
        sys.path.insert(0, path)

from PIL import ImageChops, ImageDraw  # noqa: E402

from adapter import (  # noqa: E402
    Blocked,
    ScenarioContext,
    capture_checkpoint,
    run_timeline,
    validate_bundle_data,
    validate_bundle_dir,
)
from checks import CHECK_REGISTRY  # noqa: E402
from detectors import DetectorError, Outcome, measure_noise  # noqa: E402
from report import write_index  # noqa: E402

CASES_DIR = TESTS / "cases"
BASELINES_DIR = TESTS / "baselines"
DEFAULT_OUT = HERE / "reports" / "latest"
SHARED_EXAMPLE = TESTS / "shared-example"

PIXEL_DETECTORS = {
    "bar_drag_preview",
    "bar_released_visible",
    "health_fill",
    "target_probe_matrix",
    "target_hover_recipient",
    "target_covered_consumed",
    "target_crosshair",
    "gold_item_preview",
    "gold_no_ghost",
    "chat_focus_feedback",
    "chat_glyphs",
    "chat_caret",
    "chat_submitted_cleared",
    "baseline_crop",
}


def _calibrate_layers(ctx: ScenarioContext):
    """Detect renderer readback stride/scale mismatch before interpreting pixels."""
    from adapter import capture_checkpoint

    cp = capture_checkpoint(ctx, "calibration", meta={"purpose": "capture layer calibration"})
    obs = cp.observation["observation"]
    width, height = cp.images["ui"].size
    mask = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(mask)
    rect_count = 0
    for node in obs.get("nodes", []):
        if not node.get("visible"):
            continue
        if node.get("kind") == "Base":
            continue
        x, y, w, h = node["x"], node["y"], node["w"], node["h"]
        if w <= 0 or h <= 0:
            continue
        left, top = max(0, x), max(0, y)
        right, bottom = min(width, x + w), min(height, y + h)
        if right <= left or bottom <= top:
            continue
        draw.rectangle((left, top, right - 1, bottom - 1), fill=255)
        rect_count += 1
    alpha = cp.images["ui"].split()[3].point(lambda v: 255 if v > 0 else 0)
    outside = ImageChops.subtract(alpha, mask)
    histogram = outside.histogram()
    outside_pixels = width * height - histogram[0]
    bbox = alpha.getbbox()
    details = {
        "outside_visible_node_pixel_count": outside_pixels,
        "ui_alpha_bbox": list(bbox) if bbox else None,
        "visible_node_rect_count": rect_count,
        "viewport": [width, height],
        "host_backing_scale": ctx.config.get("host_backing_scale"),
        "backend": obs.get("backend"),
    }
    ctx.viewport_flags["layer_calibration"] = details
    if outside_pixels > 0 and obs.get("screen") == "in-game":
        ctx.viewport_flags["layer_capture_mismatch"] = {
            **details,
            "reason": (
                "UI overlay readback pixels fall outside every visible control rectangle; "
                "on native Retina the readback buffer appears to be physical (backing-scaled) "
                "while the client reads logical viewport dimensions (stride/scale mismatch)"
            ),
        }
    return cp


def load_cases():
    from cases import CASES

    return CASES


def _iso_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


def _clean(value):
    try:
        return json.loads(json.dumps(value, ensure_ascii=False, default=str, allow_nan=False))
    except Exception:
        return json.loads(json.dumps(value, ensure_ascii=False, default=str))


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_clean(data), ensure_ascii=False, indent=2), encoding="utf-8")


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(_clean(row), ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n" for row in rows),
        encoding="utf-8",
    )


def _host_backing_scale() -> tuple[float | None, str]:
    env = os.environ.get("BLOODUO_BACKING_SCALE")
    if env:
        try:
            return float(env), "BLOODUO_BACKING_SCALE"
        except ValueError:
            pass
    try:
        out = subprocess.run(
            [
                "osascript",
                "-l",
                "JavaScript",
                "-e",
                'ObjC.import("AppKit"); $.NSScreen.mainScreen.backingScaleFactor',
            ],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if out.returncode == 0 and out.stdout.strip():
            return float(out.stdout.strip()), "NSScreen.backingScaleFactor"
    except Exception:
        pass
    return None, "unavailable"


def _scale_label(scale: float | None) -> str:
    if scale is None:
        return "unknown"
    if abs(scale - round(scale)) < 1e-6:
        return f"{int(round(scale))}x"
    return f"{scale:g}x"


def _baseline_path(ctx: ScenarioContext, params: dict) -> Path:
    return BASELINES_DIR / ctx.case_id / ctx.config["variant"] / f"{params['baseline_id']}.png"


def _is_pixel_check(check: dict) -> bool:
    detector = check.get("detector")
    if detector not in PIXEL_DETECTORS:
        return False
    params = check.get("params") or {}
    if detector == "target_probe_matrix":
        return any(
            "ui_alpha_min" in row or "ui_alpha_max" in row
            for row in params.get("expectations", [])
        )
    if detector == "target_hover_recipient":
        return "ui_alpha_max" in params
    return True


def _evaluate(check: dict, cp, ctx: ScenarioContext, run_dir: Path) -> Outcome:
    detector = check.get("detector")
    if _is_pixel_check(check) and ctx.viewport_flags.get("layer_capture_mismatch"):
        gap = ctx.viewport_flags["layer_capture_mismatch"]
        return Outcome(
            "blocked",
            expected={"layer_capture": "logical viewport pixels consistent with control bounds"},
            actual=gap,
            reason="native_layer_capture_mismatch",
            detail=gap.get("reason"),
        )
    fn = CHECK_REGISTRY.get(detector)
    if fn is None:
        return Outcome("blocked", expected={"detector": detector}, actual={"available": sorted(CHECK_REGISTRY)}, reason="unknown_detector")
    try:
        return fn(check, cp, ctx, run_dir)
    except Blocked as exc:
        return Outcome("blocked", expected=None, actual=exc.data, reason=exc.data.get("code", "BLOCKED"))
    except DetectorError as exc:
        return Outcome("blocked", expected=None, actual=exc.data, reason=exc.data.get("code", "DETECTOR_ERROR"))
    except Exception as exc:
        return Outcome(
            "blocked",
            expected=None,
            actual={"error": type(exc).__name__, "detail": str(exc)[:300]},
            reason="detector_exception",
        )


def _result_row(ctx: ScenarioContext, check: dict, outcome: Outcome, cp, run_dir: Path) -> dict:
    evidence = []
    if cp is not None:
        evidence.extend(cp.evidence)
    evidence.extend(outcome.evidence)
    # Keep only relative paths inside the run directory, de-duplicated.
    cleaned = []
    for path in evidence:
        if not path:
            continue
        rel = str(path)
        if rel.startswith("/"):
            try:
                rel = str(Path(rel).relative_to(run_dir))
            except ValueError:
                continue
        if rel not in cleaned:
            cleaned.append(rel)
    row = {
        "version": 1,
        "case_id": ctx.case_id,
        "checkpoint": check.get("checkpoint"),
        "check": check.get("check"),
        "status": outcome.status,
        "expected": _clean(outcome.expected),
        "actual": _clean(outcome.actual),
        "evidence": cleaned,
        "required": bool(check.get("required", True)),
        "detector": check.get("detector"),
        "description": check.get("description", ""),
        "impact": check.get("impact", "medium"),
        "reproducibility": check.get("reproducibility", "deterministic"),
    }
    if outcome.detail:
        row["detail"] = outcome.detail
    if outcome.reason:
        row["reason"] = outcome.reason
    return row


def _block_rows(ctx: ScenarioContext, checks_list: list[dict], run_dir: Path, reason: str, detail: str, evidence: list[str] | None = None, actual=None) -> list[dict]:
    rows = []
    if not checks_list:
        checks_list = [
            {
                "version": 1,
                "checkpoint": "start",
                "check": "case_blocked",
                "detector": None,
                "required": True,
                "description": "case could not be executed",
                "impact": ctx.config.get("case_impact", "high"),
                "reproducibility": "deterministic",
            }
        ]
    for check in checks_list:
        outcome = Outcome(
            "blocked",
            expected={"check": check.get("check"), "reason": reason},
            actual=actual if actual is not None else {"reason": reason},
            evidence=evidence or [],
            reason=reason,
            detail=detail,
        )
        rows.append(_result_row(ctx, check, outcome, None, run_dir))
    return rows


def _result_ok(row: dict) -> bool:
    return not (row.get("required", True) and row.get("status") in ("fail", "blocked"))


def run_case_on_client(client, case, config: dict, run_dir: Path, repeat: int, args) -> dict:
    from commands import execute

    run_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "version": 1,
        "case_id": case.id,
        "source": case.source,
        "fixture": case.fixture,
        "width": case.width,
        "height": case.height,
        "backing_scale": config["backing_scale"],
        "zoom": 1,
        "complete": True,
    }
    ctx = ScenarioContext(client, run_dir, case.id, config, manifest)
    ctx.config["case_impact"] = case.impact
    results: list[dict] = []
    validation_info = None
    timeline = []
    checks_list: list[dict] = []
    setup_blocked = None
    started = False
    try:
        execute(client, "reset", {})
        ctx.record_setup("reset")
        fixture_obs = execute(client, "fixture", {"name": case.fixture})
        ctx.record_setup("fixture", fixture_obs, case.fixture)
        pre = client.request(tree=False)
        requested = [case.width, case.height]
        pre_observed = [pre.get("width"), pre.get("height")]
        ctx.viewport_flags = {
            "requested": requested,
            "pre_setup_observed": pre_observed,
            "requested_viewport_mismatch": pre_observed != requested,
        }
        if pre_observed != requested:
            ctx.record_setup(
                "resize",
                execute(client, "resize", {"width": case.width, "height": case.height}),
                (
                    "auto_resize_native_window_to_requested_after_flagging_mismatch"
                    if config["mode"] == "window"
                    else "auto_resize_headless_to_requested_after_flagging_mismatch"
                ),
            )
        post = client.request(tree=False)
        if ctx.viewport_flags["requested_viewport_mismatch"] and config["mode"] == "window":
            ctx.viewport_flags["initial_requested_viewport_mismatch_flagged"] = True
        ctx.viewport_flags["final_observed"] = [post.get("width"), post.get("height")]
        ctx.viewport_flags["final_requested_viewport_mismatch"] = [post.get("width"), post.get("height")] != requested
        _calibrate_layers(ctx)
        case.setup(ctx)
        started = True
        checks_list = case.checks(ctx)
        if args.require_baselines:
            for check in checks_list:
                if check.get("detector") == "baseline_crop":
                    check["required"] = True
        timeline = case.build_timeline(ctx)
        manifest_clean = {
            "version": 1,
            "case_id": case.id,
            "source": case.source,
            "fixture": case.fixture,
            "width": case.width,
            "height": case.height,
            "backing_scale": config["backing_scale"],
            "zoom": 1,
            "complete": True,
        }
        _write_json(run_dir / "manifest.json", manifest_clean)
        _write_jsonl(run_dir / "timeline.jsonl", timeline)
        validation_bundle = validate_bundle_data(manifest_clean, timeline, bundle_dir=run_dir)
        validation_info = validation_bundle.validation
        checkpoint_names = {r["id"] for r in timeline if r["kind"] == "checkpoint"} | {"start"}
        unknown_checks = [c for c in checks_list if c.get("checkpoint") not in checkpoint_names or c.get("detector") not in CHECK_REGISTRY]
        # Evaluate start checks immediately; failed required start checks block the case.
        start_cp = ctx.checkpoints.get("start")
        start_checks = [c for c in checks_list if c.get("checkpoint") == "start"]
        for check in start_checks:
            outcome = _evaluate(check, start_cp, ctx, run_dir)
            results.append(_result_row(ctx, check, outcome, start_cp, run_dir))
        failed_preconditions = [
            row["check"] for row in results
            if row.get("required", True)
            and row.get("status") != "pass"
            and row.get("reason") != "native_layer_capture_mismatch"
        ]
        remaining = [c for c in checks_list if c.get("checkpoint") != "start"]
        if failed_preconditions:
            for check in remaining:
                outcome = Outcome(
                    "blocked",
                    expected={"check": check.get("check"), "precondition": "passed"},
                    actual={"blocked_by": failed_preconditions},
                    reason="precondition_failed",
                    detail="case precondition failed; dependent check not executed",
                )
                results.append(_result_row(ctx, check, outcome, ctx.checkpoints.get("start"), run_dir))
            started = False
        elif unknown_checks:
            for check in unknown_checks:
                outcome = Outcome(
                    "blocked",
                    expected={"check": check.get("check"), "checkpoint_exists": True, "detector_exists": True},
                    actual={"checkpoint": check.get("checkpoint"), "detector": check.get("detector")},
                    reason="invalid_check_definition",
                )
                results.append(_result_row(ctx, check, outcome, None, run_dir))
            remaining = [c for c in remaining if c not in unknown_checks]
        if started:
            evaluated = {(r["checkpoint"], r["check"]) for r in results}
            todo_by_cp: dict[str, list[dict]] = {}
            for check in remaining:
                if check.get("checkpoint") in checkpoint_names and check.get("detector") in CHECK_REGISTRY:
                    todo_by_cp.setdefault(check["checkpoint"], []).append(check)
            completed_cps = set()

            def on_checkpoint(cp):
                completed_cps.add(cp.name)
                for check in todo_by_cp.get(cp.name, []):
                    key = (check["checkpoint"], check["check"])
                    if key in evaluated:
                        continue
                    outcome = _evaluate(check, cp, ctx, run_dir)
                    results.append(_result_row(ctx, check, outcome, cp, run_dir))
                    evaluated.add(key)

            try:
                timeline_audit = run_timeline(ctx, timeline, on_checkpoint)
            except Blocked as exc:
                timeline_audit = {"error": exc.data}
                # Emit rows for all checks that never ran.
                for cp_name, pending in todo_by_cp.items():
                    if cp_name in completed_cps:
                        continue
                    for check in pending:
                        key = (check["checkpoint"], check["check"])
                        if key in evaluated:
                            continue
                        outcome = Outcome(
                            "blocked",
                            expected={"check": check.get("check")},
                            actual=exc.data,
                            reason=exc.data.get("code", "TIMELINE_BLOCKED"),
                            detail="timeline execution blocked before checkpoint",
                        )
                        results.append(_result_row(ctx, check, outcome, ctx.checkpoints.get(cp_name), run_dir))
                        evaluated.add(key)
            # Any checks on start/unknown not yet emitted.
            for check in checks_list:
                key = (check.get("checkpoint"), check.get("check"))
                if key in evaluated or check in unknown_checks:
                    continue
                outcome = Outcome(
                    "blocked",
                    expected={"check": check.get("check"), "checkpoint": check.get("checkpoint")},
                    actual={"checkpoint_present": check.get("checkpoint") in completed_cps},
                    reason="checkpoint_not_reached",
                )
                results.append(_result_row(ctx, check, outcome, ctx.checkpoints.get(check.get("checkpoint")), run_dir))
                evaluated.add(key)
        # Preserve timeline audit.
        _write_json(run_dir / "timeline_audit.json", locals().get("timeline_audit", {}))
    except Blocked as exc:
        setup_blocked = exc.data
        if not checks_list:
            try:
                checks_list = case.checks(ctx)
            except Exception:
                checks_list = []
        results.extend(
            _block_rows(
                ctx,
                checks_list,
                run_dir,
                exc.data.get("code", "BLOCKED"),
                json.dumps(exc.data, default=str),
                evidence=[],
            )
        )
    except Exception as exc:
        setup_blocked = {"code": type(exc).__name__, "detail": str(exc)[:400]}
        if not checks_list:
            try:
                checks_list = case.checks(ctx)
            except Exception:
                checks_list = []
        results.extend(
            _block_rows(
                ctx,
                checks_list,
                run_dir,
                "CASE_ERROR",
                f"{type(exc).__name__}: {exc}"[:400],
                evidence=[],
            )
        )
    if setup_blocked is not None:
        _write_json(run_dir / "setup_blocked.json", setup_blocked)
        for row in results:
            if not row["evidence"]:
                row["evidence"] = ["setup_blocked.json"]
    # Write results.jsonl in this run's own output directory.
    _write_jsonl(run_dir / "results.jsonl", results)
    start_obs = ctx.checkpoints.get("start").observation["observation"] if ctx.checkpoints.get("start") else {}
    case_meta = {
        "case_id": case.id,
        "variant": config["variant"],
        "repeat": repeat,
        "description": case.description,
        "config": config,
        "manifest": manifest,
        "validation": validation_info.__dict__ if validation_info else None,
        "viewport_flags": ctx.viewport_flags,
        "setup_actions": ctx.setup_actions,
        "applied_inputs": ctx.applied_inputs,
        "start_observed": [start_obs.get("width"), start_obs.get("height")],
        "backend": start_obs.get("backend"),
        "assets": start_obs.get("assets"),
        "checkpoints": sorted(ctx.checkpoints),
        "setup_blocked": setup_blocked,
    }
    _write_json(run_dir / "case.json", case_meta)
    # Index metadata for report.
    return {
        "case_id": case.id,
        "variant": config["variant"],
        "repeat": repeat,
        "run_dir": str(run_dir),
        "results": results,
        "config": {
            **config,
            "requested": [case.width, case.height],
            "start_observed": [start_obs.get("width"), start_obs.get("height")],
            "backend": start_obs.get("backend"),
            "requested_viewport_mismatch": bool(
                ctx.viewport_flags.get("requested_viewport_mismatch")
                or ctx.viewport_flags.get("final_requested_viewport_mismatch")
            ),
        },
        "validator": validation_info.validator if validation_info else None,
        "viewport_flags": ctx.viewport_flags,
        "setup_blocked": setup_blocked,
    }


def _approve_baselines(runs: list[dict], reviewer: str) -> list[dict]:
    approved = []
    for run in runs:
        run_dir = Path(run["run_dir"])
        for row in run["results"]:
            if row.get("detector") != "baseline_crop" or row.get("status") != "blocked":
                continue
            if row.get("reason") not in ("missing_baseline", "baseline_unreviewed"):
                continue
            baseline = (row.get("expected") or {}).get("baseline")
            if not baseline:
                continue
            actual_rel = next((e for e in row.get("evidence", []) if e.endswith("/actual.png")), None)
            if not actual_rel:
                continue
            src = run_dir / actual_rel
            dst = Path(baseline)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            digest = hashlib.sha256(dst.read_bytes()).hexdigest()
            meta = {
                "case_id": run["case_id"],
                "variant": run["variant"],
                "checkpoint": row["checkpoint"],
                "check": row["check"],
                "reviewer": reviewer,
                "reviewed": True,
                "sha256": digest,
                "source_run": str(run_dir),
                "timestamp": _iso_now(),
                "review_note": "Baseline approved locally; asset-derived crop must stay out of git.",
            }
            _write_json(dst.with_name("baseline.json"), meta)
            approved.append({"baseline": str(dst), "sha256": digest, "check": row["check"], "case_id": run["case_id"]})
    return approved


def _repeat_noise(runs: list[dict]) -> dict:
    grouped: dict[tuple[str, str], list[dict]] = {}
    for run in runs:
        grouped.setdefault((run["case_id"], run["variant"]), []).append(run)
    noise = {}
    for (case_id, variant), group in grouped.items():
        group = sorted(group, key=lambda r: r["repeat"])
        if len(group) < 2:
            continue
        statuses: dict[tuple[str, str], list[str]] = {}
        for run in group:
            for row in run["results"]:
                statuses.setdefault((row["checkpoint"], row["check"]), []).append(row["status"])
        intermittent = sorted(
            f"{cp}/{check}" for (cp, check), values in statuses.items() if len(set(values)) > 1
        )
        images = []
        for run in group:
            path = Path(run["run_dir"]) / "start" / "full.png"
            if path.is_file():
                with Image.open(path) as image:
                    images.append(image.convert("RGBA"))
        measurement = measure_noise(images)
        noise[f"{case_id}@{variant}"] = {
            "case_id": case_id,
            "variant": variant,
            "repeats": len(group),
            "max_changed": measurement.get("max_changed", 0),
            "noise": measurement,
            "intermittent_checks": intermittent,
        }
    return noise


def _parse_sizes(text: str) -> list[list[int]]:
    sizes = []
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        w, h = part.lower().split("x")
        width, height = int(w), int(h)
        if not (64 <= width <= 4096 and 64 <= height <= 4096):
            raise SystemExit(f"invalid native size: {part}")
        sizes.append([width, height])
    return sizes


def build_configs(args) -> tuple[list[dict], list[dict], dict]:
    host_scale, scale_source = _host_backing_scale()
    data_dir = args.data_dir or os.environ.get("BLOODUO_DATA_DIR")
    configs = []
    blocked = []
    coverage = {
        "host_backing_scale": host_scale,
        "backing_scale_source": f"host display {scale_source}; runtime backing_scale is not exposed by debug observation"
        if host_scale is not None
        else "unavailable",
        "headless_does_not_count_as_native_coverage": True,
        "configs": [],
        "blocked_configs": blocked,
        "native_observation_gaps": [
            "runtime backing_scale is not exposed by DebugObservation; host NSScreen.backingScaleFactor is recorded instead",
            "AppKit cursor pixels are absent from renderer captures; cursor appearance is unverified and cursor selection is checked through events",
            "native capture pixels are logical viewport readbacks; physical surface dimensions are not exposed",
        ],
    }
    if args.suite in ("offline", "all"):
        configs.append(
            {
                "name": "offline-headless-640x480-1x",
                "variant": "offline-headless-640x480-1x",
                "mode": "headless",
                "width": 640,
                "height": 480,
                "requested": [640, 480],
                "backing_scale": 1.0,
                "backing_scale_source": "headless logical capture (not native coverage)",
                "host_backing_scale": host_scale,
                "data_dir": data_dir,
                "baselines_dir": str(BASELINES_DIR),
            }
        )
    if args.suite in ("native", "all"):
        scale = host_scale if host_scale is not None else 1.0
        scale_text = _scale_label(host_scale)
        for size in _parse_sizes(args.native_sizes):
            width, height = size
            variant = f"native-window-{width}x{height}-{scale_text}"
            configs.append(
                {
                    "name": variant,
                    "variant": variant,
                    "mode": "window",
                    "width": width,
                    "height": height,
                    "requested": [width, height],
                    "backing_scale": scale,
                    "backing_scale_source": (
                        f"host display {scale_source}; runtime backing_scale not exposed"
                        if host_scale is not None
                        else "unavailable"
                    ),
                    "host_backing_scale": host_scale,
                    "data_dir": data_dir,
                    "baselines_dir": str(BASELINES_DIR),
                }
            )
        if host_scale is None:
            blocked.append({"config": "native-window-*-1x", "reason": "host backing scale unavailable; cannot classify native 1x coverage"})
            blocked.append({"config": "native-window-*-2x", "reason": "host backing scale unavailable; cannot classify native Retina 2x coverage"})
        else:
            if abs(host_scale - 1.0) > 1e-6:
                blocked.append(
                    {
                        "config": "native-window-*-1x",
                        "reason": f"host display backing scale is {host_scale:g}; no 1x native display is available on this host",
                    }
                )
            if abs(host_scale - 2.0) > 1e-6:
                blocked.append(
                    {
                        "config": "native-window-*-2x",
                        "reason": f"host display backing scale is {host_scale:g}; no Retina 2x native display is available on this host",
                    }
                )
    return configs, blocked, coverage


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=["offline", "native", "all"], default="offline")
    parser.add_argument("--case", action="append", dest="cases", help="case id to run (repeatable)")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--native-sizes", default="640x480")
    parser.add_argument("--approve-baselines", action="store_true")
    parser.add_argument("--reviewer", default=None)
    parser.add_argument("--require-baselines", action="store_true")
    parser.add_argument("--seeds", action="store_true", help="run seeded detector self-checks after the audit run")
    parser.add_argument("--seed-case", action="append", default=None)
    args = parser.parse_args(argv)
    if args.repeat < 1:
        raise SystemExit("--repeat must be >= 1")
    if args.approve_baselines and not args.reviewer:
        raise SystemExit("--approve-baselines requires --reviewer NAME")
    cases = load_cases()
    all_cases = {case.id: case for case in cases}
    selected = args.cases or None
    if selected:
        unknown = [name for name in selected if name not in all_cases]
        if unknown:
            raise SystemExit(f"unknown case(s): {', '.join(unknown)}")
    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    configs, blocked_configs, coverage = build_configs(args)
    from client import Client, Error, launch

    runs: list[dict] = []
    config_coverage = []
    config_results = {}
    for config in configs:
        config_cases = selected
        if config_cases is None:
            if config["mode"] == "window" and args.suite == "native":
                config_cases = [c for c in ("drag-player", "health-update", "target-occlusion", "gold-drag") if c in all_cases]
            else:
                config_cases = [case.id for case in cases]
        launch_options = {
            "window": config["mode"] == "window",
            "width": config["width"],
            "height": config["height"],
            "data_dir": config.get("data_dir"),
            "timeout": 600,
        }
        try:
            info = launch(launch_options)
        except Exception as exc:
            data = getattr(exc, "data", {"code": type(exc).__name__, "detail": str(exc)[:200]})
            blocked_configs.append({"config": config["variant"], "reason": f"launch failed: {data}"})
            continue
        with Client(info["session"]) as client:
            try:
                for case_id in config_cases:
                    case = all_cases[case_id]
                    for repeat in range(1, args.repeat + 1):
                        run_dir = out_dir / "runs" / case_id / config["variant"] / f"run-{repeat}"
                        run = run_case_on_client(client, case, config, run_dir, repeat, args)
                        runs.append(run)
                        config_results.setdefault(config["variant"], []).append(run)
            finally:
                try:
                    client.request("stop", tree=False)
                except Exception:
                    pass
        # Record actual display coverage from runs of this config.
        variant_runs = config_results.get(config["variant"], [])
        first = variant_runs[0] if variant_runs else None
        flags = first["viewport_flags"] if first else {}
        layer_gap = flags.get("layer_capture_mismatch")
        note = (
            "initial in-world viewport differed from requested and was flagged before resize"
            if flags.get("initial_requested_viewport_mismatch_flagged")
            else "requested viewport matched observed viewport"
        )
        if layer_gap:
            note += (
                "; native capture layer calibration detected "
                f"{layer_gap.get('outside_visible_node_pixel_count')} UI pixels outside visible control bounds "
                "(readback stride/scale mismatch) — pixel-dependent checks blocked"
            )
            coverage["native_observation_gaps"].append(
                f"{config['variant']}: native windowed capture layer readback is mis-scaled "
                f"(ui_alpha_bbox={layer_gap.get('ui_alpha_bbox')}, visible-node union excludes "
                f"{layer_gap.get('outside_visible_node_pixel_count')} opaque pixels, "
                f"host backing scale={layer_gap.get('host_backing_scale')}); pixel-dependent checks are blocked"
            )
        config_coverage.append(
            {
                "variant": config["variant"],
                "mode": config["mode"],
                "requested": config["requested"],
                "initial_observed": flags.get("pre_setup_observed"),
                "post_resize_observed": flags.get("final_observed"),
                "requested_viewport_mismatch_flagged": bool(flags.get("initial_requested_viewport_mismatch_flagged") or flags.get("requested_viewport_mismatch")),
                "backing_scale": config["backing_scale"],
                "backing_scale_source": config.get("backing_scale_source"),
                "backend": first["config"]["backend"] if first else None,
                "capture_pixels": [config["width"], config["height"]],
                "layer_calibration": flags.get("layer_calibration"),
                "layer_capture_mismatch": layer_gap,
                "note": note,
            }
        )
    coverage["configs"] = config_coverage
    coverage["blocked_configs"] = blocked_configs

    approved = []
    if args.approve_baselines:
        approved = _approve_baselines(runs, args.reviewer)
    if approved:
        coverage["approved_baselines"] = approved

    # Summaries / findings.
    counts = {"pass": 0, "fail": 0, "blocked": 0, "skipped": 0}
    status_by_key: dict[tuple, list[str]] = {}
    for run in runs:
        for row in run["results"]:
            counts[row["status"]] = counts.get(row["status"], 0) + 1
            status_by_key.setdefault((run["case_id"], run["variant"], row["checkpoint"], row["check"]), []).append(row["status"])
    findings = []
    observation_gaps = []
    blocked_checks = []
    for run in runs:
        for row in run["results"]:
            if row["status"] == "blocked":
                blocked_checks.append(
                    {
                        "case_id": run["case_id"],
                        "variant": run["variant"],
                        "checkpoint": row["checkpoint"],
                        "check": row["check"],
                        "required": row.get("required", True),
                        "reason": row.get("reason"),
                        "detail": row.get("detail"),
                        "impact": row.get("impact"),
                        "run_dir": run["run_dir"],
                        "evidence": row.get("evidence", []),
                    }
                )
            if row["status"] in ("fail", "blocked"):
                statuses = status_by_key[(run["case_id"], run["variant"], row["checkpoint"], row["check"])]
                repro = "intermittent" if len(set(statuses)) > 1 else row.get("reproducibility", "deterministic")
                entry = {
                    "case_id": run["case_id"],
                    "variant": run["variant"],
                    "checkpoint": row["checkpoint"],
                    "check": row["check"],
                    "status": row["status"],
                    "required": row.get("required", True),
                    "impact": row.get("impact", "medium"),
                    "reproducibility": repro,
                    "description": row.get("description"),
                    "detail": row.get("detail") or row.get("reason"),
                    "reason": row.get("reason"),
                    "run_dir": run["run_dir"],
                    "evidence": row.get("evidence", []),
                }
                if row.get("required", True):
                    findings.append(entry)
                else:
                    observation_gaps.append(entry)
    rank = {"high": 0, "medium": 1, "low": 2}
    findings.sort(key=lambda f: (rank.get(f["impact"], 3), 0 if f["reproducibility"] == "deterministic" else 1, f["case_id"], f["variant"], f["checkpoint"], f["check"]))
    observation_gaps.sort(key=lambda f: (rank.get(f["impact"], 3), f["case_id"], f["check"]))

    seeds_summary = None
    if args.seeds:
        try:
            from seeds import run_seeds

            seeds_summary = run_seeds(out_dir, runs, selected_cases=args.seed_case)
        except Exception as exc:
            seeds_summary = {"passed": False, "error": f"{type(exc).__name__}: {exc}", "seeds": [], "root": str(out_dir / "seeds")}
    shared_validation = None
    try:
        shared = validate_bundle_dir(SHARED_EXAMPLE)
        shared_validation = {
            "validator": shared.validation.validator,
            "canonical": shared.validation.canonical,
            "rows": len(shared.timeline),
            "extensions": shared.validation.extensions,
        }
    except Exception as exc:
        shared_validation = {"error": getattr(exc, "data", str(exc))}

    repeat_noise = _repeat_noise(runs)
    passed = not findings and not any(f.get("status") in ("fail", "blocked") for f in [])
    if seeds_summary is not None and not seeds_summary.get("passed", False):
        passed = False
    if any(b.get("reason", "").startswith("launch failed") for b in blocked_configs):
        passed = False
    summary = {
        "generated_at": _iso_now(),
        "suite": args.suite,
        "repeat": args.repeat,
        "passed": passed,
        "counts": counts,
        "findings": findings,
        "observation_gaps": observation_gaps,
        "blocked_checks": blocked_checks,
        "coverage": coverage,
        "repeat_noise": repeat_noise,
        "approved_baselines": approved,
        "shared_example_validation": shared_validation,
        "seeds": seeds_summary,
        "runs": [
            {
                "case_id": run["case_id"],
                "variant": run["variant"],
                "repeat": run["repeat"],
                "run_dir": run["run_dir"],
                "validator": run["validator"],
                "setup_blocked": run["setup_blocked"],
            }
            for run in runs
        ],
    }
    _write_json(out_dir / "summary.json", summary)
    all_rows = []
    for run in runs:
        rel_root = os.path.relpath(run["run_dir"], str(out_dir)).replace(os.sep, "/")
        for row in run["results"]:
            all_rows.append(
                {
                    **row,
                    "run": rel_root,
                    "evidence": [f"{rel_root}/{e}" for e in row.get("evidence", [])],
                }
            )
    _write_jsonl(out_dir / "results.jsonl", all_rows)
    index = write_index(out_dir, summary, runs)
    print(json.dumps({
        "report": str(index),
        "summary": str(out_dir / "summary.json"),
        "passed": passed,
        "counts": counts,
        "findings": len(findings),
        "blocked_checks": len(blocked_checks),
        "observation_gaps": len(observation_gaps),
        "runs": len(runs),
        "seeds_passed": seeds_summary.get("passed") if seeds_summary else None,
        "approved_baselines": len(approved),
    }, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
