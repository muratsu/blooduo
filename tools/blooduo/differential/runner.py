"""Differential runner: Blood offline driver + test-only ClassicUO reference.

Native C# startup is attempted explicitly and, if blocked, recorded with the
exact failing step and command.  Blocked runs never produce parity.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from bundle import Blocked, canonical_json, default_data_dir, load_bundle, sha256_text
from cases import mock_streams
from comparator import Stream, compare_streams, load_stream, write_stream
from equivalence import verify_equivalence
from reports import write_report

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "tools/blooduo"
RECORDING = TOOLS / "recording"
for _entry in (str(TOOLS), str(RECORDING)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

DOTNET_CANDIDATES = (
    "/usr/local/share/dotnet/dotnet",
    "/opt/homebrew/share/dotnet/dotnet",
    str(Path.home() / ".dotnet" / "dotnet"),
    "/usr/local/bin/dotnet",
    "/opt/homebrew/bin/dotnet",
)
BUILD_ARGS = [
    "build",
    "reference/ClassicUO/src/ClassicUO.Client/ClassicUO.Client.csproj",
    "-c",
    "Debug",
    "-p:BloodUoDiffHarness=true",
]


def git_revision() -> str:
    try:
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=5
        )
        rev = head.stdout.strip() or "unknown"
        dirty = subprocess.run(
            ["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True, timeout=5
        )
        changed = [line for line in dirty.stdout.splitlines() if line.strip()]
        if changed:
            return f"{rev}+dirty({len(changed)})"
        return rev
    except Exception:
        return "unknown"


def probe_native() -> dict:
    """Check the .NET toolchain and record the exact failing step if absent."""
    dotnet = shutil.which("dotnet")
    if not dotnet:
        for candidate in DOTNET_CANDIDATES:
            if Path(candidate).is_file():
                dotnet = candidate
                break
    if not dotnet:
        return {
            "available": False,
            "step": "dotnet --info",
            "command": "dotnet --info",
            "reason": "DOTNET_NOT_FOUND",
            "detail": "dotnet not found on PATH or standard install locations; cannot build or run ClassicUO.Client",
            "candidates_checked": list(DOTNET_CANDIDATES),
        }
    try:
        info = subprocess.run([dotnet, "--info"], capture_output=True, text=True, timeout=30)
    except Exception as exc:
        return {
            "available": False,
            "step": "dotnet --info",
            "command": f"{dotnet} --info",
            "reason": "DOTNET_PROBE_FAILED",
            "detail": f"{type(exc).__name__}: {exc}",
        }
    if info.returncode != 0:
        return {
            "available": False,
            "step": "dotnet --info",
            "command": f"{dotnet} --info",
            "reason": "DOTNET_PROBE_FAILED",
            "detail": (info.stderr or info.stdout or "")[-2000:],
            "returncode": info.returncode,
        }
    return {"available": True, "dotnet": dotnet, "info": (info.stdout or "")[:4000]}


def run_native_case(case_dir, out_dir, *, data_dir=None, dotnet: str | None = None, timeout: int = 300) -> dict:
    """Build/run the C# test-only harness. Returns status + exact blocker details."""
    probe = probe_native() if dotnet is None else {"available": True, "dotnet": dotnet}
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    if not probe.get("available"):
        blocker = {
            "version": 1,
            "case_id": Path(case_dir).name,
            "status": "blocked",
            "client": "classicuo",
            "step": probe.get("step"),
            "command": probe.get("command"),
            "reason": probe.get("reason"),
            "detail": probe.get("detail"),
            "candidates_checked": probe.get("candidates_checked", []),
            "note": "Native C# reference unavailable; dependent differential checks are blocked and cannot establish parity.",
        }
        (out / "native-blocked.json").write_text(json.dumps(blocker, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        return blocker
    dotnet = probe["dotnet"]
    build_cmd = [dotnet] + BUILD_ARGS
    try:
        build = subprocess.run(build_cmd, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
    except Exception as exc:
        blocker = {
            "version": 1,
            "case_id": Path(case_dir).name,
            "status": "blocked",
            "client": "classicuo",
            "step": "dotnet build",
            "command": " ".join(build_cmd),
            "reason": "NATIVE_BUILD_FAILED",
            "detail": f"{type(exc).__name__}: {exc}",
        }
        (out / "native-blocked.json").write_text(json.dumps(blocker, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        return blocker
    if build.returncode != 0:
        blocker = {
            "version": 1,
            "case_id": Path(case_dir).name,
            "status": "blocked",
            "client": "classicuo",
            "step": "dotnet build",
            "command": " ".join(build_cmd),
            "reason": "NATIVE_BUILD_FAILED",
            "returncode": build.returncode,
            "detail": ((build.stderr or "") + (build.stdout or ""))[-4000:],
        }
        (out / "native-blocked.json").write_text(json.dumps(blocker, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        return blocker
    exe = ROOT / "reference/ClassicUO/bin" / "Debug" / "net10.0" / "cuo.dll"
    if not exe.is_file():
        blocker = {
            "version": 1,
            "case_id": Path(case_dir).name,
            "status": "blocked",
            "client": "classicuo",
            "step": "locate built harness",
            "command": " ".join(build_cmd),
            "reason": "NATIVE_BINARY_MISSING",
            "detail": f"expected executable at {exe}",
        }
        (out / "native-blocked.json").write_text(json.dumps(blocker, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        return blocker
    bundle = load_bundle(case_dir, require_complete=True)
    digest = bundle["fixture_digest"]
    compatibility = bundle["manifest"]["compatibility"]
    assets = compatibility["assets"]
    data_dir = data_dir or default_data_dir()
    if not data_dir or not Path(data_dir).is_dir():
        blocker = {"version": 1, "case_id": Path(case_dir).name, "client": "classicuo",
                   "status": "blocked", "step": "locate UO assets", "reason": "MISSING_DATA_DIR",
                   "detail": "Set BLOODUO_DATA_DIR to your local Ultima Online installation"}
        (out / "native-blocked.json").write_text(json.dumps(blocker, indent=2) + "\n")
        return blocker
    # Only accept observations produced by this invocation.
    for name in ("metadata.json", "observations.jsonl", "native-blocked.json"):
        (out / name).unlink(missing_ok=True)
    run_cmd = [
        dotnet, str(exe),
        "-uopath", str(Path(data_dir).resolve()),
        "-clientversion", compatibility["client_version"],
        "--blooduo-diff",
        str(Path(case_dir).resolve()),
        "--output",
        str(out.resolve()),
        "--fixture-digest",
        digest,
        "--source-revision",
        git_revision(),
        "--assets",
        str(assets),
    ]
    try:
        with tempfile.TemporaryDirectory(prefix="classicuo-diff-") as profile:
            run_cmd.extend(["-settings", str(Path(profile) / "settings.json"),
                            "-profilespath", str(Path(profile) / "profiles")])
            run = subprocess.run(run_cmd, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
    except Exception as exc:
        blocker = {
            "version": 1,
            "case_id": Path(case_dir).name,
            "status": "blocked",
            "client": "classicuo",
            "step": "run test-only harness",
            "command": " ".join(run_cmd),
            "reason": "NATIVE_RUN_FAILED",
            "detail": f"{type(exc).__name__}: {exc}",
        }
        (out / "native-blocked.json").write_text(json.dumps(blocker, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        return blocker
    if run.returncode != 0 or not all((out / name).is_file() for name in ("metadata.json", "observations.jsonl")):
        diagnostic = out / "native-blocked.json"
        detail = (run.stderr or "") + (run.stdout or "")
        if diagnostic.is_file():
            detail = diagnostic.read_text(encoding="utf-8")

        blocker = {
            "version": 1,
            "case_id": Path(case_dir).name,
            "status": "blocked",
            "client": "classicuo",
            "step": "run test-only harness",
            "command": " ".join(run_cmd),
            "reason": "NATIVE_RUN_FAILED",
            "returncode": run.returncode,
            "detail": detail[-4000:],
        }
        (out / "native-blocked.json").write_text(json.dumps(blocker, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        return blocker
    return {
        "version": 1,
        "case_id": Path(case_dir).name,
        "status": "completed",
        "client": "classicuo",
        "command": " ".join(run_cmd),
        "stream": str(out),
        "output": str(out),
    }


def _initial_scene(manifest: dict, start_state: dict) -> dict:
    player = start_state.get("player") or {}
    entities = start_state.get("entities") or []
    aliases = sorted(
        e.get("alias") for e in entities if isinstance(e, dict) and e.get("alias")
    )
    return {
        "fixture": manifest.get("fixture"),
        "map": (start_state.get("view") or {}).get("map"),
        "player": {
            k: player.get(k)
            for k in ("alias", "x", "y", "z", "direction", "graphic", "hits", "max_hits")
        },
        "entities": aliases,
    }


def _observed_initial_pick(bundle: dict, results: list[dict]):
    for check in bundle.get("checks") or []:
        if check.get("checkpoint") == "start" and check.get("op") == "pick":
            for row in results:
                if row.get("checkpoint") == "start" and row.get("check") == check.get("check"):
                    if row.get("status") == "pass":
                        return check.get("expected")
                    return "pick_failed"
            return "pick_missing"
    return None


def blood_metadata(bundle: dict, checkpoints: list[dict], results: list[dict], *, source_revision: str, assets: str) -> dict:
    manifest = bundle["manifest"]
    start = next((cp for cp in checkpoints if cp["checkpoint"] == "start"), None)
    start_state = (start or {}).get("state") or {}
    return {
        "case_id": bundle["case_id"],
        "client": "blood",
        "label": "real",
        "assets": assets,
        "protocol": manifest["compatibility"]["protocol"],
        "viewport": {"width": manifest["width"], "height": manifest["height"]},
        "scale": manifest["backing_scale"],
        "zoom": manifest["zoom"],
        "animation_phase": 0,
        "initial_scene": _initial_scene(manifest, start_state),
        "initial_pick": _observed_initial_pick(bundle, results),
        "source_revision": source_revision,
        "fixture_digest": bundle["fixture_digest"],
        "setup": "ok",
    }


def run_blood_case(case_dir, out_dir, *, data_dir=None, source_revision=None, assets=None, timeout: int = 120) -> dict:
    from replay import run_bundle  # canonical offline Blood driver

    bundle = load_bundle(case_dir, require_complete=True)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    if data_dir is None:
        data_dir = default_data_dir()
    try:
        result = run_bundle(case_dir, out, data_dir=data_dir, timeout=timeout)
    except Exception as exc:
        return {
            "version": 1,
            "case_id": bundle["case_id"],
            "status": "blocked",
            "client": "blood",
            "reason": getattr(exc, "data", {}).get("code", type(exc).__name__),
            "detail": str(exc),
        }
    if result.status == "blocked" and not result.checkpoints:
        first = result.summary.get("first_failure") or {}
        return {
            "version": 1,
            "case_id": bundle["case_id"],
            "status": "blocked",
            "client": "blood",
            "reason": first.get("reason") or first.get("check") or "BLOOD_REPLAY_BLOCKED",
            "detail": json.dumps(first, sort_keys=True),
            "output": str(out),
        }
    if not result.checkpoints:
        return {
            "version": 1,
            "case_id": bundle["case_id"],
            "status": "blocked",
            "client": "blood",
            "reason": "MISSING_BLOOD_OBSERVATIONS",
            "detail": result.status,
            "output": str(out),
        }
    stream_checkpoints = []
    start_evidence = out / "evidence" / "start" / "observation.json"
    if start_evidence.is_file():
        try:
            start_record = json.loads(start_evidence.read_text(encoding="utf-8"))
            stream_checkpoints.append(
                {
                    "checkpoint": "start",
                    "state": start_record.get("state") or {},
                    "actions": start_record.get("actions") or [],
                }
            )
        except (json.JSONDecodeError, OSError):
            pass
    for cp in result.checkpoints:
        stream_checkpoints.append(
            {
                "checkpoint": cp["checkpoint"],
                "state": cp.get("state") or {},
                "actions": cp.get("actions") or [],
            }
        )
    meta = blood_metadata(
        bundle,
        stream_checkpoints,
        result.results,
        source_revision=source_revision or git_revision(),
        assets=assets or bundle["manifest"]["compatibility"]["assets"],
    )
    stream = Stream(
        client="blood",
        label="real",
        metadata=meta,
        checkpoints=stream_checkpoints,
        results=result.results,
        source=str(out),
    )
    write_stream(out / "stream", stream)
    return {
        "version": 1,
        "case_id": bundle["case_id"],
        "status": "completed",
        "client": "blood",
        "replay_status": result.status,
        "stream": str(out / "stream"),
        "checkpoints": len(result.checkpoints),
        "checks_summary": result.summary.get("checks"),
        "output": str(out),
    }


def run_case(
    case_dir,
    output_dir,
    *,
    data_dir=None,
    runs: int = 1,
    reference_revision: str | None = None,
    exceptions: list[dict] | None = None,
    tolerances: list[dict] | None = None,
    crops: list[dict] | None = None,
    timeout: int = 120,
    blood_runner=run_blood_case,
    native_runner=run_native_case,
    source_revision: str | None = None,
    assets: str | None = None,
) -> dict:
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    try:
        bundle = load_bundle(case_dir, require_complete=True)
    except Blocked as exc:
        report = {
            "version": 1,
            "case_id": Path(case_dir).name,
            "status": "blocked",
            "label": "real",
            "parity_established": False,
            "blockers": [{"reason": exc.data["code"], "detail": json.dumps(exc.data), "check": "validation"}],
        }
        (out / "report.json").write_text(json.dumps(report, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        return report
    case_id = bundle["case_id"]
    blockers: list[dict] = []
    blood_runs: list[dict] = []
    native_runs: list[dict] = []
    for index in range(runs):
        blood_runs.append(
            blood_runner(
                case_dir,
                out / f"blood-run-{index:02d}",
                data_dir=data_dir,
                source_revision=source_revision or git_revision(),
                assets=assets or bundle["manifest"]["compatibility"]["assets"],
                timeout=timeout,
            )
        )
        native_runs.append(
            native_runner(case_dir, out / f"classicuo-run-{index:02d}", data_dir=data_dir, timeout=300)
        )

    def load_completed(entry: dict) -> Stream | None:
        if entry.get("status") != "completed":
            return None
        stream_path = entry.get("stream")
        if stream_path and Path(stream_path).is_dir():
            return load_stream(stream_path)
        return None

    blood_streams = [load_completed(e) for e in blood_runs]
    native_streams = [load_completed(e) for e in native_runs]
    if not all(blood_streams):
        for e in blood_runs:
            if e.get("status") != "completed":
                blockers.append(
                    {
                        "client": "blood",
                        "check": "setup",
                        "checkpoint": "run",
                        "reason": e.get("reason", "BLOOD_RUN_BLOCKED"),
                        "detail": e.get("detail"),
                    }
                )
    if not all(native_streams):
        for e in native_runs:
            if e.get("status") != "completed":
                blockers.append(
                    {
                        "client": "classicuo",
                        "check": "reference",
                        "checkpoint": "run",
                        "reason": e.get("reason", "NATIVE_REFERENCE_UNAVAILABLE"),
                        "detail": e.get("detail") or e.get("command"),
                        "step": e.get("step"),
                        "command": e.get("command"),
                    }
                )

    # Same-client repeatability before cross-client comparison.
    repeatability = {"blood": {}, "classicuo": {}}
    unstable_fields: list[dict] = []
    for side, streams in (("blood", blood_streams), ("classicuo", native_streams)):
        if len(streams) >= 2 and all(streams):
            first, second = streams[0], streams[1]
            first_real = Stream(first.client, "real", first.metadata, first.checkpoints, first.results, first.source)
            second_real = Stream(second.client, "real", second.metadata, second.checkpoints, second.results, second.source)
            rep = compare_streams(
                first_real,
                second_real,
                case_id=case_id,
                checkpoint_order=bundle["checkpoint_order"],
            )
            unstable = [
                {"checkpoint": d["checkpoint"], "path": d["path"], "left": d["left"], "right": d["right"]}
                for d in rep["differences"]
            ]
            repeatability[side] = {
                "runs": len(streams),
                "repeatable": not unstable,
                "unstable_fields": unstable,
            }
            if unstable:
                unstable_fields.extend({"client": side, **row} for row in unstable)
                blockers.append(
                    {
                        "client": side,
                        "check": "repeatability",
                        "checkpoint": sides_blocked(unstable),
                        "reason": "UNSTABLE_CLIENT_FIELDS",
                        "detail": f"{len(unstable)} unstable fields between runs 0 and 1",
                    }
                )
        elif len(streams) >= 1 and streams and streams[0]:
            repeatability[side] = {"runs": 1, "repeatable": None, "unstable_fields": []}

    equivalence = None
    comparison = None
    left_stream = blood_streams[0] if all(blood_streams) and blood_streams else None
    right_stream = native_streams[0] if all(native_streams) and native_streams else None
    if left_stream and right_stream:
        equivalence = verify_equivalence(
            left_stream.metadata,
            right_stream.metadata,
            bundle,
            reference_revision=reference_revision,
        )
        if not equivalence["equivalent"]:
            blockers.append(
                {
                    "client": "both",
                    "check": "equivalence",
                    "checkpoint": "start",
                    "reason": equivalence["reason"],
                    "detail": "; ".join(f"{i['code']}:{i['field']}" for i in equivalence["issues"]),
                }
            )
        comparison = compare_streams(
            left_stream,
            right_stream,
            case_id=case_id,
            tolerances=tolerances,
            exceptions=exceptions,
            checkpoint_order=bundle["checkpoint_order"],
        )
    else:
        # No cross-client comparison possible; emit blocked comparison rows.
        comparison = {
            "version": 1,
            "case_id": case_id,
            "status": "blocked",
            "mock": False,
            "label": "real",
            "parity_established": False,
            "left": {"client": "blood", "label": "real"},
            "right": {"client": "classicuo", "label": "real"},
            "first_mismatch": None,
            "differences": [],
            "checkpoints": [{"checkpoint": cp, "match": False, "differences": []} for cp in bundle["checkpoint_order"]],
            "label_note": "Comparison blocked: missing client observation stream.",
        }
        if not blockers:
            blockers.append({"reason": "MISSING_STREAM", "detail": "one or both streams unavailable", "check": "comparison"})

    extra_results = []
    for index, entry in enumerate(blood_runs):
        if entry.get("status") == "completed":
            q = Path(entry["stream"]) / "results.jsonl"
            if q.is_file():
                for line in q.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        row = json.loads(line)
                        row["client"] = "blood"
                        row["run"] = index
                        extra_results.append(row)

    report = write_report(
        out,
        comparison,
        bundle=bundle,
        equivalence=equivalence,
        left_stream=left_stream,
        right_stream=right_stream,
        crops=crops,
        extra_results=extra_results,
        blockers=blockers,
    )
    report["repeatability"] = repeatability
    report["unstable_fields"] = unstable_fields
    report["runs"] = {"blood": blood_runs, "classicuo": native_runs}
    report["native_probe"] = probe_native()
    report["reference_revision"] = reference_revision
    (out / "report.json").write_text(json.dumps(report, sort_keys=True, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


def sides_blocked(unstable: list[dict]) -> list[str]:
    seen = []
    for row in unstable:
        if row["checkpoint"] not in seen:
            seen.append(row["checkpoint"])
    return seen


def run_mock_case(case_id, output_dir, *, cases_root=None, mutation: str | None = None) -> dict:
    """Write a mock-labelled comparison report (never parity)."""
    cases_root = Path(cases_root or Path(__file__).resolve().parent / "cases")
    case_dir = cases_root / case_id
    bundle = load_bundle(case_dir, require_complete=True)
    docs = mock_streams(case_id, fixture_digest=bundle["fixture_digest"])
    left = load_stream_doc(docs["blood"], label="mock")
    right = load_stream_doc(docs["classicuo"], label="mock")
    if mutation == "missing-bar":
        for row in right.checkpoints:
            if row["checkpoint"] in ("above_threshold", "released"):
                al = (row["state"].get("ui") or {})
                al["player_bar_count"] = 0
                al["player_bar"] = None
                al["health_bar_count"] = 0
    elif mutation == "extra-pickup":
        for row in right.checkpoints:
            if row["checkpoint"] == "released":
                row["actions"] = list(row["actions"]) + [
                    {
                        "action": "pick_up",
                        "entity": "player",
                        "amount": 1,
                    }
                ]
    elif mutation == "wrong-target":
        for row in right.checkpoints:
            for action in row["actions"]:
                if action.get("action") == "target_object":
                    action["entity"] = "mobile-near"
    elif mutation == "duplicate-reply":
        for row in right.checkpoints:
            acts = row["actions"]
            for i in range(len(acts) - 1, -1, -1):
                if acts[i].get("action") == "target_object":
                    acts.insert(i, json.loads(json.dumps(acts[i])))
                    break
    equivalence = verify_equivalence(left.metadata, right.metadata, bundle)
    blockers = []
    if not equivalence["equivalent"]:
        blockers.append(
            {
                "check": "equivalence",
                "checkpoint": "start",
                "reason": equivalence["reason"],
                "detail": "; ".join(f"{i['code']}:{i['field']}" for i in equivalence["issues"]),
            }
        )
    comparison = compare_streams(left, right, case_id=case_id, checkpoint_order=bundle["checkpoint_order"])
    return write_report(
        output_dir,
        comparison,
        bundle=bundle,
        equivalence=equivalence,
        left_stream=left,
        right_stream=right,
        blockers=blockers,
    )


def load_stream_doc(doc: dict, *, label: str | None = None) -> Stream:
    return Stream(
        client=doc["client"],
        label=label or doc.get("label", "mock"),
        metadata=doc.get("metadata") or {},
        checkpoints=doc.get("checkpoints") or [],
        results=doc.get("results") or [],
        source="mock",
    )
