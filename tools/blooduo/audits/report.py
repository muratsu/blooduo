"""Local HTML report index grouped by scenario and display configuration."""

from __future__ import annotations

import html
import os
from collections import defaultdict
from pathlib import Path


def _esc(value) -> str:
    return html.escape(str(value), quote=True)


def _rel(target: str | Path, root: Path) -> str:
    return os.path.relpath(str(target), str(root)).replace(os.sep, "/")


def _status_class(status: str) -> str:
    return {
        "pass": "pass",
        "fail": "fail",
        "blocked": "blocked",
        "skipped": "skipped",
    }.get(status, "unknown")


def _render_findings(findings: list[dict], root: Path) -> str:
    if not findings:
        return "<p>No required failures or blocked checks.</p>"
    rows = []
    for index, finding in enumerate(findings, 1):
        links = []
        for evidence in finding.get("evidence", [])[:8]:
            href = _rel(Path(finding["run_dir"]) / evidence, root)
            links.append(f'<a href="{_esc(href)}">{_esc(evidence)}</a>')
        rows.append(
            "<tr>"
            f"<td>{index}</td>"
            f"<td>{_esc(finding.get('impact', 'medium'))}</td>"
            f"<td>{_esc(finding.get('reproducibility', 'deterministic'))}</td>"
            f"<td>{_esc(finding['case_id'])}</td>"
            f"<td>{_esc(finding['checkpoint'])}</td>"
            f"<td>{_esc(finding['check'])}</td>"
            f"<td class='{_status_class(finding['status'])}'>{_esc(finding['status'])}</td>"
            f"<td>{_esc(finding.get('description') or finding.get('detail') or finding.get('reason') or '')}</td>"
            f"<td>{' '.join(links)}</td>"
            "</tr>"
        )
    return (
        "<table><thead><tr><th>#</th><th>Impact</th><th>Repro</th><th>Case</th>"
        "<th>Checkpoint</th><th>Check</th><th>Status</th><th>Detail</th><th>Evidence</th>"
        "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
    )


def write_index(out_dir: Path, summary: dict, runs: list[dict]) -> Path:
    out_dir = Path(out_dir)
    grouped: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for run in runs:
        grouped[(run["case_id"], run["variant"])].append(run)
    parts = [
        "<!doctype html><html><head><meta charset='utf-8'>",
        "<title>BloodUO visual interaction audit report</title>",
        "<style>",
        "body{font:14px/1.45 -apple-system,BlinkMacSystemFont,sans-serif;margin:24px;color:#1e2328;background:#f7f8fa}",
        "h1,h2,h3{margin:1.2em 0 .4em} code{background:#eef1f4;padding:1px 4px;border-radius:3px}",
        "table{border-collapse:collapse;width:100%;background:white;margin:.6em 0 1.4em}",
        "th,td{border:1px solid #d9dee3;padding:6px 8px;text-align:left;vertical-align:top;font-size:13px}",
        "th{background:#eef1f4} .pass{color:#147a3a;font-weight:600}.fail{color:#b42318;font-weight:600}",
        ".blocked{color:#9a6700;font-weight:600}.skipped{color:#57606a;font-weight:600}",
        ".badge{display:inline-block;padding:2px 7px;border-radius:10px;background:#eef1f4;margin-right:6px}",
        ".meta{color:#57606a}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px}",
        ".card{background:white;border:1px solid #d9dee3;border-radius:6px;padding:10px}",
        "</style></head><body>",
        "<h1>BloodUO visible gameplay &amp; pointer interaction audits</h1>",
        f"<p class='meta'>Generated: {_esc(summary.get('generated_at', ''))} · Report root: <code>{_esc(out_dir)}</code></p>",
        f"<p>Overall required result: <span class='{_status_class('pass' if summary.get('passed') else 'fail')}'>"
        f"{'PASS' if summary.get('passed') else 'FAIL / BLOCKED'}</span></p>",
        "<p>Primary run command: <code>python3 tools/blooduo/audits/run --suite offline --repeat 5</code>. "
        "See <code>tools/blooduo/audits/README.md</code> for case definitions, baseline review and native coverage.</p>",
    ]

    counts = summary.get("counts", {})
    parts.append("<div class='grid'>")
    for key in ("pass", "fail", "blocked", "skipped"):
        parts.append(f"<div class='card'><div class='meta'>{_esc(key)}</div><div style='font-size:24px'>{_esc(counts.get(key, 0))}</div></div>")
    parts.append("</div>")

    parts.append("<h2>Ranked findings (required failures / blocked checks)</h2>")
    parts.append(_render_findings(summary.get("findings", []), out_dir))

    gaps = summary.get("observation_gaps", [])
    parts.append("<h2>Observation gaps (explicitly blocked, non-required)</h2>")
    if gaps:
        parts.append(_render_findings(gaps, out_dir))
    else:
        parts.append("<p>None.</p>")

    parts.append("<h2>Native / display coverage</h2>")
    coverage = summary.get("coverage", {})
    parts.append(
        f"<p>Host display backing scale: <code>{_esc(coverage.get('host_backing_scale'))}</code> "
        f"(source: {_esc(coverage.get('backing_scale_source', 'unavailable'))}). "
        "Headless runs are not counted as native coverage and never infer native scaling.</p>"
    )
    if coverage.get("configs"):
        parts.append("<table><thead><tr><th>Config</th><th>Mode</th><th>Requested logical</th><th>Initial observed</th><th>Post-resize observed</th><th>Requested mismatch flagged</th><th>Backing scale</th><th>Backend</th><th>Note</th></tr></thead><tbody>")
        for row in coverage["configs"]:
            parts.append(
                "<tr>"
                f"<td>{_esc(row.get('variant'))}</td><td>{_esc(row.get('mode'))}</td>"
                f"<td>{_esc(row.get('requested'))}</td><td>{_esc(row.get('initial_observed'))}</td>"
                f"<td>{_esc(row.get('post_resize_observed'))}</td><td>{_esc(row.get('requested_viewport_mismatch_flagged'))}</td>"
                f"<td>{_esc(row.get('backing_scale'))}</td><td>{_esc(row.get('backend'))}</td><td>{_esc(row.get('note'))}</td>"
                "</tr>"
            )
        parts.append("</tbody></table>")
    if coverage.get("blocked_configs"):
        parts.append("<h3>Blocked configurations</h3><ul>")
        for row in coverage["blocked_configs"]:
            parts.append(f"<li><code>{_esc(row.get('config'))}</code>: {_esc(row.get('reason'))}</li>")
        parts.append("</ul>")
    if coverage.get("native_observation_gaps"):
        parts.append("<ul>")
        for gap in coverage["native_observation_gaps"]:
            parts.append(f"<li>{_esc(gap)}</li>")
        parts.append("</ul>")

    parts.append("<h2>Repeat noise measurement</h2>")
    noise = summary.get("repeat_noise", {})
    if noise:
        parts.append("<table><thead><tr><th>Case</th><th>Config</th><th>Repeats</th><th>Max changed pixels</th><th>Intermittent checks</th></tr></thead><tbody>")
        for key, row in noise.items():
            parts.append(
                f"<tr><td>{_esc(row.get('case_id'))}</td><td>{_esc(row.get('variant'))}</td>"
                f"<td>{_esc(row.get('repeats'))}</td><td>{_esc(row.get('max_changed'))}</td>"
                f"<td>{_esc(', '.join(row.get('intermittent_checks', [])) or 'none')}</td></tr>"
            )
        parts.append("</tbody></table>")
    else:
        parts.append("<p>No repeated captures.</p>")

    parts.append("<h2>Scenarios and display configurations</h2>")
    for (case_id, variant), group in sorted(grouped.items()):
        group = sorted(group, key=lambda r: r["repeat"])
        latest = group[-1]
        parts.append(f"<h3 id='{_esc(case_id)}-{_esc(variant)}'>{_esc(case_id)} · <code>{_esc(variant)}</code></h3>")
        meta = latest.get("config", {})
        parts.append(
            f"<p class='meta'>Requested {_esc(meta.get('requested'))}; "
            f"observed at start {_esc(meta.get('start_observed'))}; "
            f"backend {_esc(meta.get('backend'))}; "
            f"validator {_esc(latest.get('validator'))}; "
            f"requested/observed mismatch flagged: {_esc(meta.get('requested_viewport_mismatch'))}</p>"
        )
        # Per config aggregate across repeats; show latest run per check with intermittent markers.
        combined = {}
        for run in group:
            for row in run["results"]:
                key = (row["checkpoint"], row["check"])
                combined.setdefault(key, {"row": row, "statuses": [], "runs": []})
                combined[key]["statuses"].append(row["status"])
                combined[key]["runs"].append(run)
                combined[key]["row"] = row
        has_failure = any(
            entry["row"].get("required", True) and entry["row"]["status"] in ("fail", "blocked")
            for entry in combined.values()
        )
        parts.append(f"<p><a href='{_esc(_rel(Path(latest['run_dir']) / 'results.jsonl', out_dir))}'>results.jsonl</a> · "
                     f"<a href='{_esc(_rel(Path(latest['run_dir']) / 'start' / 'observation.json', out_dir))}'>start observation</a>"
                     + (" · <span class='fail'>FAIL / BLOCKED</span>" if has_failure else " · <span class='pass'>PASS</span>")
                     + "</p>")
        parts.append("<table><thead><tr><th>Checkpoint</th><th>Check</th><th>Status</th><th>Required</th><th>Impact</th><th>Expected</th><th>Actual</th><th>Detail</th><th>Evidence</th></tr></thead><tbody>")
        for (checkpoint, check), entry in sorted(combined.items()):
            row = entry["row"]
            statuses = sorted(set(entry["statuses"]))
            status_display = row["status"]
            if len(statuses) > 1:
                status_display += f" (intermittent: {','.join(entry['statuses'])})"
            run_dir = Path(entry["runs"][-1]["run_dir"])
            links = []
            for evidence in row.get("evidence", []):
                href = _rel(run_dir / evidence, out_dir)
                links.append(f'<a href="{_esc(href)}">{_esc(Path(evidence).name)}</a>')
            parts.append(
                "<tr>"
                f"<td>{_esc(checkpoint)}</td><td>{_esc(check)}</td>"
                f"<td class='{_status_class(row['status'])}'>{_esc(status_display)}</td>"
                f"<td>{_esc(row.get('required', True))}</td><td>{_esc(row.get('impact', ''))}</td>"
                f"<td><code>{_esc(str(row.get('expected'))[:240])}</code></td>"
                f"<td><code>{_esc(str(row.get('actual'))[:240])}</code></td>"
                f"<td>{_esc(row.get('detail') or row.get('reason') or '')}</td>"
                f"<td>{' '.join(links)}</td>"
                "</tr>"
            )
        parts.append("</tbody></table>")
        # Failure links quick list
        failures = [
            (checkpoint, check, row)
            for (checkpoint, check), entry in combined.items()
            for row in [entry["row"]]
            if row["status"] in ("fail", "blocked")
        ]
        if failures:
            parts.append("<h4>Failures / blocked evidence</h4><ul>")
            for checkpoint, check, row in failures:
                run_dir = Path(latest["run_dir"])
                links = []
                for evidence in row.get("evidence", [])[:6]:
                    links.append(f'<a href="{_esc(_rel(run_dir / evidence, out_dir))}">{_esc(evidence)}</a>')
                parts.append(f"<li><code>{_esc(checkpoint)}/{_esc(check)}</code> ({_esc(row['status'])}): {' · '.join(links)}</li>")
            parts.append("</ul>")

    if summary.get("shared_example_validation"):
        parts.append("<h2>Shared example validation</h2>")
        parts.append(f"<pre>{_esc(summary['shared_example_validation'])}</pre>")
    if summary.get("seeds"):
        parts.append("<h2>Seeded detector checks</h2>")
        parts.append(_seed_html(summary["seeds"], out_dir))

    parts.append("</body></html>")
    index = out_dir / "index.html"
    index.write_text("\n".join(parts), encoding="utf-8")
    return index


def _seed_html(seeds: dict, out_dir: Path) -> str:
    rows = []
    for seed in seeds.get("seeds", []):
        links = []
        for evidence in seed.get("evidence", []):
            links.append(f'<a href="{_esc(_rel(Path(seeds["root"]) / evidence, out_dir))}">{_esc(evidence)}</a>')
        rows.append(
            "<tr>"
            f"<td>{_esc(seed['name'])}</td><td>{_esc(seed['case_id'])}</td>"
            f"<td class='{_status_class(seed['control_status'])}'>{_esc(seed['control_status'])}</td>"
            f"<td class='{_status_class(seed['seeded_status'])}'>{_esc(seed['seeded_status'])}</td>"
            f"<td>{_esc(seed['state_assertions_status'])}</td>"
            f"<td>{' '.join(links)}</td>"
            "<td>" + _esc(seed.get("detail", "")) + "</td>"
            "</tr>"
        )
    return (
        "<table><thead><tr><th>Seed</th><th>Case</th><th>Unchanged control</th><th>Seeded detector</th>"
        "<th>State assertions</th><th>Evidence</th><th>Detail</th></tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table>"
    )
