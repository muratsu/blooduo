#!/usr/bin/env python3
"""Standalone local recording/replay command (no shared CLI edits required)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
TOOLS = HERE.parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from schema import (  # noqa: E402
    RecordingError,
    validate_bundle_files,
    dump_jsonl,
)
from replay import run_bundle, repeat_bundle  # noqa: E402


def sanitized_inspect(bundle) -> dict:
    manifest = dict(bundle.manifest)
    boot = bundle.bootstrap
    summary = {
        "version": 1,
        "case_id": bundle.case_id,
        "source": manifest["source"],
        "fixture": manifest["fixture"],
        "viewport": {
            "width": manifest["width"],
            "height": manifest["height"],
            "backing_scale": manifest["backing_scale"],
            "zoom": manifest["zoom"],
        },
        "complete": manifest["complete"],
        "incomplete_reason": manifest.get("incomplete_reason"),
        "compatibility": manifest.get("compatibility"),
        "event_coverage": manifest.get("event_coverage"),
        "recording": manifest.get("recording"),
        "checkpoints": bundle.checkpoints,
        "timeline_rows": len(bundle.timeline),
        "kinds": {},
        "checks": [
            {
                "checkpoint": row["checkpoint"],
                "check": row["check"],
                "op": row.get("op", "equals"),
                "required": row.get("required", True),
            }
            for row in bundle.checks
        ],
        "expected_actions": [
            {k: v for k, v in row.items() if k != "checkpoint"}
            for row in bundle.actions
        ],
        "bootstrap": None,
        "note": "Bundle output is sanitized. Coordinates, inventory and local aliases remain private; review before export.",
    }
    for row in bundle.timeline:
        summary["kinds"][row["kind"]] = summary["kinds"].get(row["kind"], 0) + 1
    if boot is not None:
        summary["bootstrap"] = {
            "fixture": boot["fixture"],
            "viewport": [boot["width"], boot["height"]],
            "player_entity": boot["player"].get("alias"),
            "alias_count": len(boot.get("aliases", {})),
            "entity_count": len(boot.get("entities", [])),
            "ui_node_count": len(boot.get("ui", [])),
            "timing": boot.get("timing", {}),
        }
    return summary


def cmd_validate(args) -> int:
    try:
        bundle = validate_bundle_files(Path(args.bundle), require_complete=not args.allow_incomplete)
    except RecordingError as exc:
        print(json.dumps({"valid": False, **exc.data}, sort_keys=True, indent=2))
        return 1
    result = {
        "valid": True,
        "case_id": bundle.case_id,
        "complete": bundle.manifest["complete"],
        "incomplete_reason": bundle.manifest.get("incomplete_reason"),
        "checkpoints": bundle.checkpoints,
        "timeline_rows": len(bundle.timeline),
        "checks": len(bundle.checks),
        "expected_actions": len(bundle.actions),
        "bootstrap": bundle.bootstrap is not None,
    }
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0 if (bundle.manifest["complete"] or args.allow_incomplete) else 1


def cmd_inspect(args) -> int:
    try:
        bundle = validate_bundle_files(Path(args.bundle), require_complete=False)
    except RecordingError as exc:
        print(json.dumps({"valid": False, **exc.data}, sort_keys=True, indent=2))
        return 1
    print(json.dumps(sanitized_inspect(bundle), sort_keys=True, indent=2))
    return 0


def cmd_replay(args) -> int:
    result = run_bundle(
        Path(args.bundle),
        Path(args.output),
        data_dir=args.data_dir,
    )
    print(
        json.dumps(
            {
                "status": result.status,
                "case_id": result.case_id,
                "exit_code": result.exit_code,
                "output": result.output,
                "first_failure": result.summary.get("first_failure"),
                "checks": result.summary.get("checks"),
            },
            sort_keys=True,
            indent=2,
        )
    )
    return result.exit_code


def cmd_repeat(args) -> int:
    report = repeat_bundle(
        Path(args.bundle),
        Path(args.output),
        count=args.count,
        data_dir=args.data_dir,
    )
    print(json.dumps(report, sort_keys=True, indent=2))
    return 0 if report.get("status") == "pass" else 1


def cmd_capture_demo(args) -> int:
    from capture import capture_drag

    bundle, replay = capture_drag(
        Path(args.output),
        data_dir=args.data_dir,
        report_dir=Path(args.report) if args.report else None,
    )
    out = {
        "bundle": str(bundle),
        "replay_status": replay.status if replay else None,
        "replay_exit_code": replay.exit_code if replay else None,
    }
    print(json.dumps(out, sort_keys=True, indent=2))
    if replay is not None and replay.exit_code != 0:
        return replay.exit_code
    return 0


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)

    v = sub.add_parser("validate", help="validate a v1 bundle without launching a client")
    v.add_argument("bundle", type=Path)
    v.add_argument("--allow-incomplete", action="store_true")

    i = sub.add_parser("inspect", help="print a sanitized bundle summary before sharing")
    i.add_argument("bundle", type=Path)

    r = sub.add_parser("replay", help="replay offline and write results/summary/evidence")
    r.add_argument("bundle", type=Path)
    r.add_argument("--output", type=Path, required=True)
    r.add_argument("--data-dir")

    rep = sub.add_parser("repeat", help="replay N times in fresh sessions and compare")
    rep.add_argument("bundle", type=Path)
    rep.add_argument("--output", type=Path, required=True)
    rep.add_argument("--count", type=int, default=10)
    rep.add_argument("--data-dir")

    c = sub.add_parser("capture-demo", help="controlled post-login capture + restore check")
    c.add_argument("--output", type=Path, required=True)
    c.add_argument("--report", type=Path)
    c.add_argument("--data-dir")
    return p


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    return {
        "validate": cmd_validate,
        "inspect": cmd_inspect,
        "replay": cmd_replay,
        "repeat": cmd_repeat,
        "capture-demo": cmd_capture_demo,
    }[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
