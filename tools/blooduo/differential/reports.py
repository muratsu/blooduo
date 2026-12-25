"""Machine-readable and local HTML differential reports with evidence."""

from __future__ import annotations

import html
import json
import shutil
from pathlib import Path

from bundle import canonical_json
from comparator import Stream

# Reuse the existing image comparator for same-size paired crops.
import sys

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "tools/blooduo"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))


def _atomic(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _results_rows(comparison: dict) -> list[dict]:
    rows = []
    for cp in comparison.get("checkpoints") or []:
        diffs = cp.get("differences") or []
        if not diffs:
            rows.append(
                {
                    "version": 1,
                    "case_id": comparison["case_id"],
                    "checkpoint": cp["checkpoint"],
                    "check": "differential_state_and_actions",
                    "status": "pass",
                    "expected": "match",
                    "actual": "match",
                    "evidence": [f"evidence/{cp['checkpoint']}/observation.json"],
                }
            )
            continue
        for diff in diffs:
            if diff.get("accepted"):
                status = "pass"
            else:
                status = "fail"
            row = {
                "version": 1,
                "case_id": comparison["case_id"],
                "checkpoint": cp["checkpoint"],
                "check": diff["path"],
                "status": status,
                "expected": diff.get("right"),
                "actual": diff.get("left"),
                "difference": {
                    "kind": diff.get("kind"),
                    "delta": diff.get("delta"),
                    "tolerance": diff.get("tolerance"),
                    "classification": diff.get("classification", "unresolved"),
                },
                "evidence": [f"evidence/{cp['checkpoint']}/observation.json"],
            }
            if diff.get("exception"):
                row["exception"] = diff["exception"]
            rows.append(row)
    return rows


def _preceding_inputs(timeline: list[dict], checkpoint: str | None) -> list[dict]:
    if not checkpoint or not timeline:
        return []
    rows = []
    for row in timeline:
        if row.get("kind") == "checkpoint" and row.get("id") == checkpoint:
            break
        if row.get("kind") in ("input", "server_event", "advance"):
            rows.append(row)
    return rows[-64:]


def compare_crops(first: str | Path, second: str | Path, destination: Path) -> dict:
    """Compare paired crops via tools/blooduo/commands.py compare()."""
    try:
        from commands import Error as CommandError, compare as image_compare
    except Exception as exc:  # pragma: no cover
        return {"status": "blocked", "reason": "IMAGE_COMPARATOR_UNAVAILABLE", "detail": str(exc)}
    a, b = Path(first), Path(second)
    if not a.is_file() or not b.is_file():
        return {"status": "blocked", "reason": "MISSING_CROP", "left": str(a), "right": str(b)}
    try:
        result = image_compare(a, b, destination)
        return {"status": "compared", **result, "left": str(a), "right": str(b)}
    except CommandError as exc:
        code = getattr(exc, "data", {}).get("code", str(exc))
        return {"status": "blocked", "reason": code, "left": str(a), "right": str(b)}
    except Exception as exc:
        return {"status": "blocked", "reason": type(exc).__name__, "detail": str(exc)}


def write_report(
    output_dir,
    comparison: dict,
    *,
    bundle: dict | None = None,
    equivalence: dict | None = None,
    left_stream: Stream | None = None,
    right_stream: Stream | None = None,
    crops: list[dict] | None = None,
    extra_results: list[dict] | None = None,
    blockers: list[dict] | None = None,
) -> dict:
    """Write report.json, report.html, results.jsonl and evidence/."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    # Evidence per checkpoint (never overwrites inputs).
    evidence = {}
    for side, stream in (("left", left_stream), ("right", right_stream)):
        if stream is None:
            continue
        for row in stream.checkpoints:
            cp = row["checkpoint"]
            rel = f"evidence/{cp}/{stream.client}.json"
            _atomic(
                out / rel,
                json.dumps(
                    {
                        "client": stream.client,
                        "label": stream.label,
                        "checkpoint": cp,
                        "state": row.get("state") or {},
                        "actions": row.get("actions") or [],
                    },
                    sort_keys=True,
                    indent=2,
                    ensure_ascii=False,
                )
                + "\n",
            )
            evidence.setdefault(cp, []).append(rel)

    results = _results_rows(comparison)
    for row in extra_results or []:
        results.append(row)
    for blocker in blockers or []:
        results.append(
            {
                "version": 1,
                "case_id": comparison.get("case_id", "unknown"),
                "checkpoint": blocker.get("checkpoint", "run"),
                "check": blocker.get("check", "precondition"),
                "status": blocker.get("status", "blocked"),
                "expected": blocker.get("expected", "available reference"),
                "actual": blocker.get("actual"),
                "reason": blocker.get("reason"),
                "detail": blocker.get("detail"),
                "evidence": [],
            }
        )
    with (out / "results.jsonl").open("w", encoding="utf-8") as handle:
        for row in results:
            handle.write(canonical_json(row) + "\n")

    crop_results = []
    for crop in crops or []:
        dest = out / "crops" / f"{crop['checkpoint']}-diff.png"
        dest.parent.mkdir(parents=True, exist_ok=True)
        result = compare_crops(crop["left_path"], crop["right_path"], dest)
        crop_results.append(
            {
                "checkpoint": crop["checkpoint"],
                "left": str(crop["left_path"]),
                "right": str(crop["right_path"]),
                "diff": f"crops/{dest.name}",
                **result,
            }
        )

    status = comparison.get("status", "mismatch")
    if blockers:
        status = "mock_blocked" if comparison.get("mock") else "blocked"
    if equivalence is not None and not equivalence.get("equivalent"):
        status = "blocked"
    first = comparison.get("first_mismatch")
    inputs = _preceding_inputs(bundle.get("timeline") if bundle else [], first.get("checkpoint") if first else None)
    report = {
        "version": 1,
        "case_id": comparison.get("case_id"),
        "status": status,
        "label": comparison.get("label"),
        "label_note": comparison.get("label_note"),
        "parity_established": bool(comparison.get("parity_established")) and not blockers and (equivalence is None or equivalence.get("equivalent")),
        "mock": comparison.get("mock"),
        "equivalence": equivalence,
        "blockers": blockers or [],
        "first_mismatch": first,
        "first_changed_checkpoint": comparison.get("first_changed_checkpoint"),
        "inputs": inputs,
        "differences": comparison.get("differences") or [],
        "later_differences": (comparison.get("differences") or [])[1:],
        "checkpoints": comparison.get("checkpoints") or [],
        "crops": crop_results,
        "results": results,
        "evidence": evidence,
        "comparison": comparison,
        "bundle_digest": bundle.get("fixture_digest") if bundle else None,
        "baseline_refreshed": False,
    }
    _atomic(out / "report.json", json.dumps(report, sort_keys=True, indent=2, ensure_ascii=False) + "\n")
    _atomic(out / "report.html", _render_html(report, comparison, left_stream, right_stream))
    return report


def _esc(value) -> str:
    if isinstance(value, str):
        return html.escape(value)
    return html.escape(json.dumps(value, sort_keys=True, ensure_ascii=False))


def _render_html(report: dict, comparison: dict, left: Stream | None, right: Stream | None) -> str:
    title = f"Differential report · {report.get('case_id')}"
    first = report.get("first_mismatch")
    status = report.get("status")
    parts = [
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>",
        f"<title>{_esc(title)}</title>",
        "<style>body{font:14px system-ui,sans-serif;margin:24px;max-width:1100px}"
        "table{border-collapse:collapse;width:100%;margin:12px 0}"
        "td,th{border:1px solid #ccc;padding:4px 8px;text-align:left;vertical-align:top}"
        "code{background:#f3f3f3;padding:1px 4px}.fail{color:#a00}.pass{color:#070}"
        ".banner{padding:8px 12px;background:#fff3cd;border:1px solid #d4a72c;margin:8px 0}"
        ".blocked{background:#f8d7da;border-color:#b02a37}</style></head><body>",
        f"<h1>{_esc(title)}</h1>",
        f"<p><strong>Status:</strong> <span class='{_esc(status)}'>{_esc(status)}</span> "
        f"&middot; <strong>Parity established:</strong> {report.get('parity_established')} "
        f"&middot; <strong>Label:</strong> {_esc(report.get('label'))}</p>",
    ]
    if report.get("mock"):
        parts.append(f"<div class='banner'>{_esc(report.get('label_note'))}</div>")
    if report.get("blockers"):
        parts.append("<div class='banner blocked'><strong>Blocked:</strong><ul>")
        for blocker in report["blockers"]:
            parts.append(f"<li>{_esc(blocker.get('reason'))}: {_esc(blocker.get('detail') or blocker.get('actual'))}</li>")
        parts.append("</ul></div>")
    if report.get("equivalence") and not report["equivalence"].get("equivalent"):
        parts.append("<div class='banner blocked'><strong>Equivalence failed:</strong><ul>")
        for issue in report["equivalence"].get("issues", []):
            parts.append(
                f"<li>{_esc(issue['code'])} ({_esc(issue['class'])}) field <code>{_esc(issue['field'])}</code>: "
                f"{_esc(issue.get('left'))} vs {_esc(issue.get('right'))} {_esc(issue.get('detail') or '')}</li>"
            )
        parts.append("</ul></div>")
    if first:
        parts.append("<h2>First mismatch</h2>")
        parts.append(
            f"<p>Checkpoint <code>{_esc(first.get('checkpoint'))}</code>, field "
            f"<code>{_esc(first.get('path'))}</code>, kind <code>{_esc(first.get('kind'))}</code>, "
            f"classification <code>{_esc(first.get('classification'))}</code></p>"
        )
        parts.append("<table><tr><th>Client</th><th>Value</th></tr>")
        parts.append(f"<tr><td>{_esc(comparison.get('left', {}).get('client'))}</td><td><code>{_esc(first.get('left'))}</code></td></tr>")
        parts.append(f"<tr><td>{_esc(comparison.get('right', {}).get('client'))}</td><td><code>{_esc(first.get('right'))}</code></td></tr>")
        parts.append("</table>")
        if first.get("delta") is not None:
            parts.append(
                f"<p>Raw delta <code>{_esc(first.get('delta'))}</code>; tolerance "
                f"<code>{_esc(first.get('tolerance'))}</code>; justification "
                f"<code>{_esc(first.get('justification'))}</code></p>"
            )
    else:
        parts.append("<h2>No mismatch</h2>")
    parts.append("<h2>Inputs before first mismatch</h2>")
    if report.get("inputs"):
        parts.append("<table><tr><th>Tick</th><th>Seq</th><th>Row</th></tr>")
        for row in report["inputs"]:
            parts.append(f"<tr><td>{_esc(row.get('tick'))}</td><td>{_esc(row.get('seq'))}</td><td><code>{_esc(row)}</code></td></tr>")
        parts.append("</table>")
    else:
        parts.append("<p>None recorded.</p>")
    parts.append("<h2>Checkpoint-by-checkpoint</h2>")
    parts.append("<table><tr><th>Checkpoint</th><th>Match</th><th>Differences</th></tr>")
    for cp in comparison.get("checkpoints") or []:
        parts.append(
            f"<tr><td>{_esc(cp['checkpoint'])}</td><td class='{'pass' if cp['match'] else 'fail'}'>{cp['match']}</td>"
            f"<td>{len(cp.get('differences') or [])}</td></tr>"
        )
    parts.append("</table>")
    parts.append("<h2>All differences (later differences kept)</h2>")
    if comparison.get("differences"):
        parts.append(
            "<table><tr><th>#</th><th>Checkpoint</th><th>Field</th><th>Kind</th>"
            "<th>Left</th><th>Right</th><th>Delta</th><th>Class</th></tr>"
        )
        for diff in comparison["differences"]:
            parts.append(
                f"<tr><td>{_esc(diff.get('order'))}</td><td>{_esc(diff.get('checkpoint'))}</td>"
                f"<td><code>{_esc(diff.get('path'))}</code></td><td>{_esc(diff.get('kind'))}</td>"
                f"<td><code>{_esc(diff.get('left'))}</code></td><td><code>{_esc(diff.get('right'))}</code></td>"
                f"<td>{_esc(diff.get('delta'))}</td><td>{_esc(diff.get('classification'))}</td></tr>"
            )
        parts.append("</table>")
    else:
        parts.append("<p>No differences.</p>")
    parts.append("<h2>Paired crops (renderer review separate)</h2>")
    if report.get("crops"):
        for crop in report["crops"]:
            parts.append(
                f"<p><code>{_esc(crop['checkpoint'])}</code>: {_esc(crop.get('status'))} "
                f"{_esc(crop.get('reason') or '')} changed={_esc(crop.get('changed'))} "
                f"bounds={_esc(crop.get('bounds'))}</p>"
            )
    else:
        parts.append("<p>No paired crops supplied.</p>")
    parts.append("<h2>Side observations</h2>")
    for side, stream in (("Left", left), ("Right", right)):
        if stream is None:
            continue
        parts.append(f"<h3>{_esc(side)}: {_esc(stream.client)} ({_esc(stream.label)})</h3><table>")
        parts.append("<tr><th>Checkpoint</th><th>State</th><th>Actions</th></tr>")
        for row in stream.checkpoints:
            parts.append(
                f"<tr><td>{_esc(row['checkpoint'])}</td><td><code>{_esc(row.get('state'))}</code></td>"
                f"<td><code>{_esc(row.get('actions'))}</code></td></tr>"
            )
        parts.append("</table>")
    parts.append("</body></html>")
    return "\n".join(parts) + "\n"
