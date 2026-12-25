#!/usr/bin/env python3
"""Local CLI for differential comparator, cases, mock reports and runners."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from cases import CASE_BUILDERS, materialize_cases, write_mock_examples
from comparator import compare_streams, load_stream
from bundle import Blocked, load_bundle
from reports import write_report
from runner import probe_native, run_case, run_mock_case


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    mat = sub.add_parser("materialize", help="write canonical v1 case bundles and mock examples")
    mat.add_argument("--cases", type=Path, default=HERE / "cases")
    mat.add_argument("--examples", type=Path, default=HERE / "examples/mock")

    val = sub.add_parser("validate", help="validate a canonical v1 bundle via recording.schema")
    val.add_argument("bundle", type=Path)

    sub.add_parser("probe-native", help="check dotnet / ClassicUO test harness availability")

    run = sub.add_parser("run", help="run one case on both clients (or record blocker)")
    run.add_argument("bundle", type=Path)
    run.add_argument("--output", type=Path, required=True)
    run.add_argument("--runs", type=int, default=1)
    run.add_argument("--data-dir", default=None)
    run.add_argument("--reference-revision", default=None)
    run.add_argument("--timeout", type=int, default=120)

    cmp_p = sub.add_parser("compare", help="compare two observation streams")
    cmp_p.add_argument("left")
    cmp_p.add_argument("right")
    cmp_p.add_argument("--case-id", default=None)
    cmp_p.add_argument("--output", type=Path, required=True)

    mock = sub.add_parser("mock-report", help="write a mock-labelled report for a case")
    mock.add_argument("case_id", choices=sorted(CASE_BUILDERS))
    mock.add_argument("--output", type=Path, required=True)
    mock.add_argument(
        "--mutation",
        choices=["missing-bar", "extra-pickup", "wrong-target", "duplicate-reply"],
        default=None,
    )
    mock.add_argument("--cases", type=Path, default=HERE / "cases")

    args = parser.parse_args(argv)
    if args.command == "materialize":
        paths = materialize_cases(args.cases)
        examples = write_mock_examples(args.examples, args.cases)
        print(json.dumps({"cases": sorted(paths), "mock_examples": len(examples)}, sort_keys=True))
        return 0
    if args.command == "validate":
        try:
            bundle = load_bundle(args.bundle, require_complete=True)
        except Blocked as exc:
            print(json.dumps({"status": "blocked", **exc.data}, sort_keys=True))
            return 1
        print(
            json.dumps(
                {
                    "status": "valid",
                    "case_id": bundle["case_id"],
                    "fixture_digest": bundle["fixture_digest"],
                    "checkpoints": bundle["checkpoint_order"],
                },
                sort_keys=True,
            )
        )
        return 0
    if args.command == "probe-native":
        probe = probe_native()
        print(json.dumps(probe, sort_keys=True, indent=2))
        return 0 if probe.get("available") else 2
    if args.command == "run":
        report = run_case(
            args.bundle,
            args.output,
            data_dir=args.data_dir,
            runs=args.runs,
            reference_revision=args.reference_revision,
            timeout=args.timeout,
        )
        print(
            json.dumps(
                {
                    "status": report.get("status"),
                    "parity_established": report.get("parity_established"),
                    "first_changed_checkpoint": report.get("first_changed_checkpoint"),
                    "blockers": [b.get("reason") for b in report.get("blockers", [])],
                    "output": str(args.output),
                },
                sort_keys=True,
            )
        )
        return 0 if report.get("parity_established") else 1
    if args.command == "compare":
        left = load_stream(args.left)
        right = load_stream(args.right)
        comparison = compare_streams(left, right, case_id=args.case_id)
        report = write_report(
            args.output, comparison, left_stream=left, right_stream=right,
            blockers=[] if not comparison["mock"] else [],
        )
        print(
            json.dumps(
                {
                    "status": report.get("status"),
                    "parity_established": report.get("parity_established"),
                    "first_changed_checkpoint": report.get("first_changed_checkpoint"),
                    "differences": report.get("comparison", {}).get("difference_count"),
                },
                sort_keys=True,
            )
        )
        return 0 if comparison["status"] in ("match", "match_with_exceptions") else 1
    if args.command == "mock-report":
        report = run_mock_case(
            args.case_id, args.output, cases_root=args.cases, mutation=args.mutation
        )
        print(
            json.dumps(
                {
                    "status": report.get("status"),
                    "parity_established": report.get("parity_established"),
                    "label": report.get("label"),
                    "first_changed_checkpoint": report.get("first_changed_checkpoint"),
                },
                sort_keys=True,
            )
        )
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
