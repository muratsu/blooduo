"""Offline replay driver and first-divergence reporting."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

try:
    from .schema import (
        RecordingError,
        dump_jsonl,
        validate_bundle_files,
    )
    from .normalize import (
        AliasTable,
        bootstrap_mismatch,
        compare_checkpoint_streams,
        first_difference,
        normalize_actions,
        normalize_observation,
    )
    from .packets import packet_for_event
    from .recorder import default_compatibility, _atomic_write
    from .transport import launch_offline
except ImportError:
    from schema import (
        RecordingError,
        dump_jsonl,
        validate_bundle_files,
    )
    from normalize import (
        AliasTable,
        bootstrap_mismatch,
        compare_checkpoint_streams,
        first_difference,
        normalize_actions,
        normalize_observation,
    )
    from packets import packet_for_event
    from recorder import default_compatibility, _atomic_write
    from transport import launch_offline

import client as blooduo_client
from commands import execute as execute_command


@dataclass
class ReplayResult:
    status: str
    case_id: str
    exit_code: int
    output: str
    results: list[dict] = field(default_factory=list)
    summary: dict = field(default_factory=dict)
    checkpoints: list[dict] = field(default_factory=list)
    divergence: dict | None = None


def typed_equal(actual, expected) -> bool:
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(
            typed_equal(actual[k], v) for k, v in expected.items()
        )
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            typed_equal(a, b) for a, b in zip(actual, expected)
        )
    return actual == expected


def resolve_path(state: dict, path: str):
    current = state
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit():
            index = int(part)
            if 0 <= index < len(current):
                current = current[index]
            else:
                return None, False
        else:
            return None, False
    return current, True


def _write_report_files(output: Path, results: list[dict], summary: dict):
    output.mkdir(parents=True, exist_ok=True)
    _atomic_write(output / "results.jsonl", dump_jsonl(results))
    _atomic_write(
        output / "summary.json",
        json.dumps(summary, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
    )


def _blocked_report(
    output: Path,
    case_id: str,
    code: str,
    *,
    check: str = "validation",
    checkpoint: str = "manifest",
    details: dict | None = None,
    manifest: dict | None = None,
) -> ReplayResult:
    details = details or {}
    result = {
        "version": 1,
        "case_id": case_id,
        "checkpoint": checkpoint,
        "check": check,
        "status": "blocked",
        "expected": "complete valid bundle",
        "actual": code,
        "reason": code,
        "evidence": [],
    }
    for key in ("field", "where", "line", "version", "fixture"):
        if key in details:
            result[key] = details[key]
    summary = {
        "version": 1,
        "case_id": case_id,
        "status": "blocked",
        "checks": {"pass": 0, "fail": 0, "blocked": 1, "skipped": 0, "total": 1},
        "first_failure": {
            "checkpoint": checkpoint,
            "check": check,
            "reason": code,
            **{k: details[k] for k in ("field", "where", "line") if k in details},
        },
        "report_files": ["results.jsonl", "summary.json"],
    }
    if manifest is not None:
        summary["incomplete_reason"] = manifest.get("incomplete_reason")
        summary["compatibility"] = manifest.get("compatibility")
        summary["event_coverage"] = manifest.get("event_coverage")
    _write_report_files(output, [result], summary)
    return ReplayResult(
        status="blocked",
        case_id=case_id,
        exit_code=1,
        output=str(output),
        results=[result],
        summary=summary,
    )


def _actions_for_checkpoint(bundle, checkpoint: str) -> list[dict]:
    last = bundle.last_checkpoint
    with_cp = [row for row in bundle.actions if "checkpoint" in row]
    if with_cp:
        selected = [row for row in bundle.actions if row.get("checkpoint") == checkpoint]
    elif checkpoint == last:
        selected = list(bundle.actions)
    else:
        selected = []
    rows = []
    for row in selected:
        clean = dict(row)
        clean.pop("checkpoint", None)
        rows.append(clean)
    return rows


def _preceding_rows(timeline: list[dict], checkpoint: str) -> list[dict]:
    if checkpoint == "start":
        return []
    rows = []
    for row in timeline:
        if row["kind"] == "checkpoint" and row.get("id") == checkpoint:
            break
        rows.append(row)
    return rows


def _prefix_rows(timeline: list[dict], checkpoint: str) -> list[dict]:
    if checkpoint == "start":
        return []
    rows = []
    for row in timeline:
        rows.append(row)
        if row["kind"] == "checkpoint" and row.get("id") == checkpoint:
            break
    return rows


def _checkpoint_tick(timeline: list[dict], checkpoint: str) -> int:
    if checkpoint == "start":
        return 0
    for row in timeline:
        if row["kind"] == "checkpoint" and row.get("id") == checkpoint:
            return int(row["tick"])
    return 0


def _compatibility_check(manifest: dict, data_dir: str | None) -> dict | None:
    compat = manifest.get("compatibility")
    if not compat:
        return None
    protocol = compat.get("protocol")
    if protocol not in (63, "63"):
        raise RecordingError("INCOMPATIBLE_PROTOCOL", expected=63, actual=protocol)
    if compat.get("client_version") != "7.0.60.0":
        raise RecordingError(
            "INCOMPATIBLE_CLIENT_VERSION",
            expected="7.0.60.0",
            actual=compat.get("client_version"),
        )
    settings = compat.get("settings", {})
    if "width" in settings and settings["width"] != manifest["width"]:
        raise RecordingError("INCOMPATIBLE_SETTING", field="width")
    if "height" in settings and settings["height"] != manifest["height"]:
        raise RecordingError("INCOMPATIBLE_SETTING", field="height")
    expected_assets = compat.get("assets")
    actual_dir = data_dir or os.environ.get("BLOODUO_DATA_DIR")
    if expected_assets not in (None, "synthetic", "unknown", "unavailable", "local") and actual_dir:
        actual = default_compatibility(
            {}, scale=manifest["backing_scale"], zoom=manifest["zoom"], data_dir=actual_dir
        )["assets"]
        if actual != expected_assets:
            raise RecordingError(
                "INCOMPATIBLE_ASSET", expected=expected_assets, actual=actual
            )
    return compat


def _record_result(
    bundle,
    checkpoint: str,
    check: dict,
    actual,
    *,
    passed: bool,
    evidence: str,
    field: str | None = None,
    expected=None,
    preceding: list[dict] | None = None,
) -> dict:
    if passed:
        status = "pass"
    elif not check.get("required", True):
        status = "skipped"
    else:
        status = "fail"
    row = {
        "version": 1,
        "case_id": bundle.case_id,
        "checkpoint": checkpoint,
        "check": check["check"],
        "status": status,
        "expected": check.get("expected") if expected is None else expected,
        "actual": actual,
        "evidence": [evidence],
    }
    if field is not None:
        row["field"] = field
    if status in ("fail", "blocked") and preceding is not None:
        row["events"] = preceding[-64:]
    return row


def _evaluate_check(
    c,
    bundle,
    check: dict,
    checkpoint: str,
    state: dict,
    actions: list[dict],
    aliases: AliasTable,
    evidence: str,
    preceding: list[dict],
) -> dict:
    op = check.get("op", "equals")
    expected = check.get("expected")
    field = None
    actual = None
    passed = False
    if op in ("equals", "count"):
        field = check["path"]
        actual, found = resolve_path(state, field)
        if op == "count":
            actual = len(actual) if isinstance(actual, list) else None
        passed = found and typed_equal(actual, expected)
    elif op == "action_count":
        field = "actions"
        actual = sum(1 for row in actions if row.get("action") == check["action"])
        passed = typed_equal(actual, expected)
    elif op == "pick":
        field = "pick"
        obs = c.request("pick", x=check["x"], y=check["y"], tree=False, events=False)
        picked = obs.get("pick")
        serial = picked.get("serial") if isinstance(picked, dict) else None
        actual = aliases.alias_for(int(serial), create=True) if serial else None
        passed = typed_equal(actual, expected)
    elif op == "actions":
        field = "actions"
        expected = _actions_for_checkpoint(bundle, checkpoint)
        actual = actions
        passed = typed_equal(actual, expected)
        if not passed:
            diff = first_difference(expected, actual)
            if diff and diff.get("field"):
                field = "actions." + diff["field"] if diff["field"] != "." else "actions"
    else:
        raise RecordingError("UNKNOWN_CHECK_OP", op=op)
    return _record_result(
        bundle,
        checkpoint,
        check,
        actual,
        passed=passed,
        evidence=evidence,
        field=field,
        expected=expected,
        preceding=preceding,
    )


def _replay_on_client(c, bundle, output: Path, manifest: dict, case_id: str):
    """Run one fixture generation on an open offline client."""
    execute_command(c, "fixture", {"name": manifest["fixture"]})
    obs0 = c.request(entities=True, tree=True)
    if obs0.get("screen") != "in-game" or not obs0.get("player"):
        raise RecordingError("NEED_WORLD_ENTRY")
    if bundle.bootstrap is not None:
        aliases = AliasTable.from_bootstrap(bundle.bootstrap)
        boot_player_serial = aliases.serial_for("player")
        actual_player_serial = int(obs0["player"].get("serial", 0))
        if boot_player_serial != actual_player_serial:
            raise RecordingError("INCOMPATIBLE_STATE", field="bootstrap.player.alias")
        diff = bootstrap_mismatch(bundle.bootstrap, obs0, aliases)
        if diff:
            raise RecordingError("INCOMPATIBLE_STATE", field=diff["field"])
    else:
        aliases = AliasTable.from_observation(obs0)
    start_state = normalize_observation(obs0, aliases, relative_tick=0)
    start_record = {
        "version": 1,
        "case_id": case_id,
        "checkpoint": "start",
        "state": start_state,
        "actions": [],
    }
    start_evidence = "evidence/start/observation.json"
    _atomic_write(
        output / start_evidence,
        json.dumps(start_record, sort_keys=True, separators=(",", ":"), ensure_ascii=False),
    )
    results: list[dict] = []
    for check in bundle.checks:
        if check["checkpoint"] != "start":
            continue
        results.append(
            _evaluate_check(
                c, bundle, check, "start", start_state, [], aliases, start_evidence, []
            )
        )
    begin = c.request("record_begin", tree=False, events=False)
    if begin.get("error"):
        raise RecordingError(begin["error"])
    base_tick = int(obs0.get("tick", 0))
    ticks: dict[int, list[dict]] = {}
    for row in bundle.timeline:
        ticks.setdefault(int(row["tick"]), []).append(row)
    checkpoints_out: list[dict] = []
    checkpoint_ids_seen: set[str] = set()
    for tick in sorted(ticks):
        rows = ticks[tick]
        checkpoints_here = []
        for row in rows:
            kind = row["kind"]
            if kind == "input":
                resp = c.request(
                    "queue",
                    tree=False,
                    events=False,
                    input_op=row["op"],
                    x=row["x"],
                    y=row["y"],
                    button=row.get("button", ""),
                )
                if resp.get("error"):
                    raise RecordingError(resp["error"])
            elif kind == "server_event":
                player = obs0.get("player") or {}
                packet = packet_for_event(row, aliases, player)
                resp = c.request(
                    "queue_packet", tree=False, events=False, packet=list(packet)
                )
                if resp.get("error"):
                    raise RecordingError(resp["error"])
            elif kind == "checkpoint":
                checkpoints_here.append(row["id"])
                checkpoint_ids_seen.add(row["id"])
        resp = c.request("step", count=1, tree=False, events=False)
        if resp.get("error"):
            raise RecordingError(resp["error"])
        drain = c.request("record_drain", tree=False, events=False)
        if drain.get("error"):
            raise RecordingError(drain["error"])
        trace_rows = drain.get("recording", {}).get("rows", [])
        abs_tick = base_tick + tick
        actions_cum = normalize_actions(trace_rows, aliases, max_tick=abs_tick)
        obs = c.request(entities=True, tree=True)
        normalized = normalize_observation(
            obs, aliases, relative_tick=tick, actions=actions_cum
        )
        for cp in checkpoints_here:
            record = {
                "version": 1,
                "case_id": case_id,
                "checkpoint": cp,
                "state": normalized,
                "actions": actions_cum,
            }
            checkpoints_out.append(record)
            evidence = f"evidence/{cp}/observation.json"
            _atomic_write(
                output / evidence,
                json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False),
            )
            preceding = _preceding_rows(bundle.timeline, cp)
            for check in bundle.checks:
                if check["checkpoint"] != cp:
                    continue
                results.append(
                    _evaluate_check(
                        c,
                        bundle,
                        check,
                        cp,
                        normalized,
                        actions_cum,
                        aliases,
                        evidence,
                        preceding,
                    )
                )
    end = c.request("record_end", tree=False, events=False)
    rec = end.get("recording", {})
    trace_reason = None
    if end.get("error") or not rec.get("complete", False):
        trace_reason = rec.get("reason") or end.get("error") or "INCOMPLETE"
    for check in bundle.checks:
        cp = check["checkpoint"]
        if cp == "start" or cp in checkpoint_ids_seen:
            continue
        results.append(
            {
                "version": 1,
                "case_id": case_id,
                "checkpoint": cp,
                "check": check["check"],
                "status": "blocked",
                "expected": check.get("expected"),
                "actual": "missing checkpoint",
                "reason": "MISSING_CHECKPOINT",
                "evidence": [],
            }
        )
    if trace_reason is not None:
        results.append(
            {
                "version": 1,
                "case_id": case_id,
                "checkpoint": sorted(checkpoint_ids_seen)[-1] if checkpoint_ids_seen else "end",
                "check": "replay_trace",
                "status": "blocked",
                "expected": "complete replay trace",
                "actual": trace_reason,
                "reason": trace_reason,
                "evidence": [],
            }
        )
    return results, checkpoints_out


def _finish_report(
    bundle, output: Path, case_id: str, manifest: dict, results: list[dict], checkpoints_out: list[dict]
) -> ReplayResult:
    counts = {"pass": 0, "fail": 0, "blocked": 0, "skipped": 0}
    for row in results:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    counts["total"] = len(results)
    if counts["fail"] or counts["blocked"]:
        status = "blocked" if counts["blocked"] and not counts["fail"] else "fail"
        if counts["blocked"] and counts["fail"]:
            status = "fail"
    else:
        status = "pass"
    first_failure = None
    divergence = None
    prefix = None
    for row in results:
        if row["status"] in ("fail", "blocked"):
            cp = row["checkpoint"]
            tick = _checkpoint_tick(bundle.timeline, cp) if cp not in ("manifest", "run", "end") else 0
            preceding = _preceding_rows(bundle.timeline, cp) if cp not in ("manifest", "run", "end") else []
            first_failure = {
                "checkpoint": cp,
                "check": row["check"],
                "status": row["status"],
                "field": row.get("field"),
                "reason": row.get("reason"),
                "tick": tick,
                "expected": row.get("expected"),
                "actual": row.get("actual"),
            }
            divergence = {
                "version": 1,
                "case_id": case_id,
                "checkpoint": cp,
                "check": row["check"],
                "field": row.get("field"),
                "expected": row.get("expected"),
                "actual": row.get("actual"),
                "tick": tick,
                "preceding_events": preceding[-64:],
                "evidence": row.get("evidence", []),
            }
            if cp not in ("manifest", "run"):
                prefix = _prefix_rows(bundle.timeline, cp)
            break
    if divergence is not None:
        _atomic_write(
            output / "divergence.json",
            json.dumps(divergence, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
        )
    if prefix is not None:
        _atomic_write(output / "prefix.jsonl", dump_jsonl(prefix))
    if checkpoints_out:
        _atomic_write(output / "checkpoints.jsonl", dump_jsonl(checkpoints_out))
    summary = {
        "version": 1,
        "case_id": case_id,
        "status": status,
        "checks": counts,
        "first_failure": first_failure,
        "report_files": ["results.jsonl", "summary.json"]
        + (["checkpoints.jsonl"] if checkpoints_out else [])
        + (["divergence.json"] if divergence is not None else [])
        + (["prefix.jsonl"] if prefix is not None else []),
        "compatibility": manifest.get("compatibility"),
        "event_coverage": manifest.get("event_coverage"),
        "checkpoints": [row["checkpoint"] for row in checkpoints_out],
    }
    _write_report_files(output, results, summary)
    return ReplayResult(
        status=status,
        case_id=case_id,
        exit_code=0 if status == "pass" else 1,
        output=str(output),
        results=results,
        summary=summary,
        checkpoints=checkpoints_out,
        divergence=divergence,
    )


def run_bundle(
    bundle_path,
    output_dir,
    *,
    data_dir: str | None = None,
    launcher=None,
    timeout: int = 60,
) -> ReplayResult:
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    try:
        bundle = validate_bundle_files(Path(bundle_path), require_complete=False)
    except RecordingError as exc:
        return _blocked_report(output, "unknown", exc.data["code"], details=exc.data)
    case_id = bundle.case_id
    manifest = bundle.manifest
    if not manifest["complete"]:
        return _blocked_report(
            output,
            case_id,
            manifest.get("incomplete_reason", "INCOMPLETE_RECORDING"),
            check="complete",
            checkpoint="manifest",
            manifest=manifest,
        )
    if not bundle.checks:
        return _blocked_report(
            output, case_id, "MISSING_CHECKS", check="checks", checkpoint="manifest", manifest=manifest
        )
    try:
        _compatibility_check(manifest, data_dir)
    except RecordingError as exc:
        return _blocked_report(
            output, case_id, exc.data["code"], details=exc.data, manifest=manifest
        )
    info = None
    try:
        options = {"width": manifest["width"], "height": manifest["height"], "timeout": timeout}
        if data_dir:
            options["data_dir"] = data_dir
        info = launch_offline(options, launcher=launcher)
        with blooduo_client.Client(info["session"]) as c:
            try:
                results, checkpoints_out = _replay_on_client(
                    c, bundle, output, manifest, case_id
                )
            finally:
                try:
                    c.request("stop", tree=False, deadline=2)
                except Exception:
                    pass
    except RecordingError as exc:
        return _blocked_report(
            output,
            case_id,
            exc.data["code"],
            check="replay",
            checkpoint="run",
            details=exc.data,
            manifest=manifest,
        )
    except Exception as exc:
        code = getattr(exc, "data", {}).get("code", type(exc).__name__)
        return _blocked_report(
            output, case_id, code, check="replay", checkpoint="run", manifest=manifest
        )
    finally:
        if info is not None:
            child = blooduo_client.CHILDREN.pop(info["session"], None)
            if child is not None and child.poll() is None:
                try:
                    child.terminate()
                    child.wait(timeout=2)
                except Exception:
                    pass
    return _finish_report(bundle, output, case_id, manifest, results, checkpoints_out)


def repeat_bundle(
    bundle_path,
    output_dir,
    *,
    count: int = 10,
    data_dir: str | None = None,
    launcher=None,
    fresh_process: bool = False,
) -> dict:
    """Replay a bundle count times in fresh offline generations.

    By default one headless client is launched and `reset` creates a fresh
    Session generation for each run (stale handles invalidated). Set
    `fresh_process=True` to cold-launch a separate process per run.
    """
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    try:
        bundle = validate_bundle_files(Path(bundle_path), require_complete=True)
    except RecordingError as exc:
        report = {
            "version": 1,
            "status": "blocked",
            "count": count,
            "reason": exc.data["code"],
            "details": exc.data,
        }
        _atomic_write(
            output / "repeat-summary.json",
            json.dumps(report, sort_keys=True, indent=2) + "\n",
        )
        return report
    manifest = bundle.manifest
    case_id = bundle.case_id
    baseline = None
    first_divergence = None
    passed = 0

    def handle(index: int, result: ReplayResult) -> dict | None:
        nonlocal baseline, first_divergence, passed
        if result.status != "pass":
            return {
                "version": 1,
                "case_id": case_id,
                "status": result.status,
                "count": count,
                "completed": index,
                "reason": (
                    result.summary.get("first_failure", {}).get("reason")
                    or result.summary.get("first_failure", {}).get("check")
                    or result.status
                ),
                "run": index,
            }
        if baseline is None:
            baseline = result.checkpoints
        else:
            diff = compare_checkpoint_streams(baseline, result.checkpoints)
            if diff:
                cp = diff.get("checkpoint")
                first_divergence = {
                    "version": 1,
                    "case_id": case_id,
                    "run": index,
                    **diff,
                    "preceding_events": _preceding_rows(bundle.timeline, cp)
                    if cp
                    else [],
                }
                _atomic_write(
                    output / "divergence.json",
                    json.dumps(first_divergence, sort_keys=True, indent=2) + "\n",
                )
                return {
                    "version": 1,
                    "case_id": case_id,
                    "status": "fail",
                    "count": count,
                    "identical_runs": passed,
                    "first_divergence": first_divergence,
                }
        passed += 1
        return None

    if fresh_process:
        for index in range(count):
            result = run_bundle(
                bundle_path, output / f"run-{index:02d}", data_dir=data_dir, launcher=launcher
            )
            failed = handle(index, result)
            if failed:
                _atomic_write(
                    output / "repeat-summary.json",
                    json.dumps(failed, sort_keys=True, indent=2) + "\n",
                )
                return failed
    else:
        try:
            _compatibility_check(manifest, data_dir)
        except RecordingError as exc:
            report = {
                "version": 1,
                "case_id": case_id,
                "status": "blocked",
                "count": count,
                "reason": exc.data["code"],
                "details": exc.data,
            }
            _atomic_write(
                output / "repeat-summary.json",
                json.dumps(report, sort_keys=True, indent=2) + "\n",
            )
            return report
        info = launch_offline(
            {
                "width": manifest["width"],
                "height": manifest["height"],
                "timeout": 60,
                **({"data_dir": data_dir} if data_dir else {}),
            },
            launcher=launcher,
        )
        try:
            with blooduo_client.Client(info["session"]) as c:
                try:
                    for index in range(count):
                        c.request("reset", tree=False, events=False)
                        run_out = output / f"run-{index:02d}"
                        run_out.mkdir(parents=True, exist_ok=True)
                        try:
                            results, checkpoints = _replay_on_client(
                                c, bundle, run_out, manifest, case_id
                            )
                            result = _finish_report(
                                bundle, run_out, case_id, manifest, results, checkpoints
                            )
                        except RecordingError as exc:
                            result = _blocked_report(
                                run_out,
                                case_id,
                                exc.data["code"],
                                check="replay",
                                checkpoint="run",
                                details=exc.data,
                                manifest=manifest,
                            )
                        except Exception as exc:
                            code = getattr(exc, "data", {}).get("code", type(exc).__name__)
                            result = _blocked_report(
                                run_out,
                                case_id,
                                code,
                                check="replay",
                                checkpoint="run",
                                manifest=manifest,
                            )
                        failed = handle(index, result)
                        if failed:
                            _atomic_write(
                                output / "repeat-summary.json",
                                json.dumps(failed, sort_keys=True, indent=2) + "\n",
                            )
                            return failed
                finally:
                    try:
                        c.request("stop", tree=False, deadline=2)
                    except Exception:
                        pass
        finally:
            child = blooduo_client.CHILDREN.pop(info["session"], None)
            if child is not None and child.poll() is None:
                try:
                    child.terminate()
                    child.wait(timeout=2)
                except Exception:
                    pass
    report = {
        "version": 1,
        "case_id": case_id,
        "status": "pass" if passed == count else "fail",
        "count": count,
        "identical_runs": passed,
        "checkpoints": [row["checkpoint"] for row in (baseline or [])],
        "first_divergence": first_divergence,
    }
    _atomic_write(
        output / "repeat-summary.json",
        json.dumps(report, sort_keys=True, indent=2) + "\n",
    )
    return report
