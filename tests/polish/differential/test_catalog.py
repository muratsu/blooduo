"""Tests for the differential scenario catalog and coverage tracker."""

from __future__ import annotations

import hashlib
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import support  # noqa: F401
import catalog


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def _capture_frames():
    return [
        {
            "index": 0,
            "delta": 0,
            "steps": [0],
            "events": [],
            "active": True,
            "image": False,
            "actions": [],
            "state": {},
        },
        {
            "index": 1,
            "delta": 30,
            "steps": [30],
            "events": [],
            "active": True,
            "image": False,
            "actions": [],
            "state": {},
        },
    ]


def _blood_frames():
    return [
        {"index": 0, "active": True, "state": {"x": 1}, "actions": []},
        {"index": 1, "active": True, "state": {"x": 1}, "actions": []},
    ]


def make_capture(
    root,
    name,
    scenario_id,
    variant,
    *,
    status="match",
    blood_runs=2,
    include_validation=True,
    include_case=True,
    include_checks=True,
    classification=None,
    trigger_override=None,
    visual_status="accepted",
    measured_status="passed",
    setup_verified=True,
    setup_revision=None,
    triggers_fired=None,
):
    """Create a synthetic private capture artifact tree."""
    folder = Path(root) / name
    capture = folder / "capture"
    capture.mkdir(parents=True)
    frames = _capture_frames()
    (capture / "frames.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in frames)
    )
    manifest = {
        "format": "modernuo-local-v1",
        "client_version": "7.0.118.46",
        "viewport": [640, 480],
        "files": {"frames.jsonl": _digest(capture / "frames.jsonl")},
        "scenario_id": scenario_id,
        "variant": variant,
    }
    _write_json(folder / "manifest.json", manifest)
    reference = folder / "reference-1"
    _write_json(
        reference / "report.json",
        {
            "status": "match",
            "checkpoints": len(frames),
            "differences": [],
            "visual_review": [],
        },
    )
    if include_validation:
        _write_json(
            folder / "validated.json",
            {
                "manifest": _digest(folder / "manifest.json"),
                "report": "reference-1",
            },
        )

    scenario = catalog.SCENARIOS_BY_ID[scenario_id]
    variant_doc = next(item for item in scenario["variants"] if item["name"] == variant)
    spec = catalog.required_branch_spec(scenario, variant_doc)

    differences = (
        []
        if status == "match"
        else [{"index": 1, "field": "x", "expected": 1, "actual": 2}]
    )
    for index in range(blood_runs):
        run = folder / f"blood-{index}"
        _write_json(
            run / "report.json",
            {
                "status": status,
                "checkpoints": len(frames),
                "differences": differences,
                "visual_review": [],
            },
        )
        (run / "frames.jsonl").write_text(
            "".join(json.dumps(row) + "\n" for row in _blood_frames())
        )

    if include_case:
        _write_json(
            folder / "case.json",
            {
                "scenario_id": scenario_id,
                "variant": variant,
                "setup_revision": (
                    scenario["setup"]["revision"]
                    if setup_revision is None
                    else setup_revision
                ),
                "setup_verified": setup_verified,
                "triggers_fired": (
                    list(spec["triggers"])
                    if triggers_fired is None
                    else list(triggers_fired)
                ),
            },
        )
    if include_checks:
        checks = {}
        for check_id in spec["measured"]:
            checks[check_id] = {"status": measured_status}
        for check_id in spec["visual"]:
            checks[check_id] = {"status": visual_status}
        _write_json(folder / "checks.json", {"checks": checks})
    if classification is not None:
        _write_json(
            folder / "classification.json",
            {"classification": classification, "summary": "synthetic finding"},
        )
    return folder


def scenario_record(report, scenario_id):
    matches = [item for item in report["scenarios"] if item["id"] == scenario_id]
    assert len(matches) == 1, f"scenario {scenario_id} listed {len(matches)} times"
    return matches[0]


def branch_record(report, scenario_id, variant):
    scenario = scenario_record(report, scenario_id)
    return next(item for item in scenario["branches"] if item["variant"] == variant)


class CatalogDataTests(unittest.TestCase):
    def test_all_24_scenarios_present_once_with_required_fields(self):
        document = catalog.catalog_document()
        self.assertEqual(document["schema"], catalog.SCHEMA)
        scenarios = document["scenarios"]
        self.assertEqual(len(scenarios), 24)
        ids = [item["id"] for item in scenarios]
        self.assertEqual(ids, [f"{number:02d}" for number in range(1, 25)])
        self.assertEqual(len(set(ids)), 24)
        self.assertEqual(document["conventions"]["first_six_order"], list(catalog.FIRST_SIX))

        for scenario in scenarios:
            with self.subTest(scenario=scenario["id"]):
                self.assertIn(scenario["phase"], catalog.PHASES)
                self.assertIn(scenario["rollout"], catalog.ROLLOUTS)
                for field in (
                    "title",
                    "situation",
                    "decisive_check",
                    "variants",
                    "setup",
                    "actors",
                    "expected_triggers",
                    "measured_checks",
                    "visual_checks",
                    "dependencies",
                    "extensions",
                ):
                    self.assertTrue(scenario[field], f"missing {field}")
                setup = scenario["setup"]
                self.assertIsInstance(setup["selector"], str)
                self.assertTrue(setup["selector"].startswith(scenario["id"] + "-"))
                self.assertIsInstance(setup["revision"], int)
                self.assertGreaterEqual(setup["revision"], 1)
                self.assertIn("player", [actor["role"] for actor in scenario["actors"]])

                variant_names = [variant["name"] for variant in scenario["variants"]]
                self.assertEqual(len(variant_names), len(set(variant_names)))
                trigger_ids = {item["id"] for item in scenario["expected_triggers"]}
                measured_ids = {item["id"] for item in scenario["measured_checks"]}
                visual_ids = {item["id"] for item in scenario["visual_checks"]}
                for variant in scenario["variants"]:
                    self.assertEqual(variant["name"], variant["name"].lower())
                    self.assertTrue(variant["description"])
                    self.assertLessEqual(
                        set(variant.get("required_triggers", trigger_ids)), trigger_ids
                    )
                    self.assertLessEqual(
                        set(variant.get("measured_checks", measured_ids)), measured_ids
                    )
                    self.assertLessEqual(
                        set(variant.get("visual_checks", visual_ids)), visual_ids
                    )
                for check in scenario["visual_checks"]:
                    self.assertTrue(check["review_required"])
                    self.assertFalse(check["automated"])

        first_six = [
            item["id"] for item in sorted(
                (s for s in scenarios if s["rollout"] == "first-six"),
                key=lambda item: item["first_six_order"],
            )
        ]
        self.assertEqual(first_six, ["01", "02", "06", "09", "13", "21"])
        self.assertEqual(
            [item["id"] for item in document["first_six"]],
            ["01", "02", "06", "09", "13", "21"],
        )
        roles_01 = [
            actor["role"] for actor in catalog.SCENARIOS_BY_ID["01"]["actors"]
        ]
        self.assertIn("sheep-a", roles_01)
        self.assertIn("sheep-b", roles_01)

    def test_catalog_cli_prints_json(self):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            self.assertEqual(catalog.main(["catalog"]), 0)
        parsed = json.loads(buffer.getvalue())
        self.assertEqual(len(parsed["scenarios"]), 24)


class CoverageTrackingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def report(self):
        return catalog.build_coverage_report([self.root])

    def test_empty_root_lists_24_unstarted_scenarios_once(self):
        report = self.report()
        self.assertEqual(len(report["scenarios"]), 24)
        self.assertEqual([item["id"] for item in report["scenarios"]],
                         [f"{n:02d}" for n in range(1, 25)])
        self.assertEqual(report["totals"]["scenarios"], 24)
        self.assertEqual(report["totals"]["scenarios_fully_covered"], 0)
        self.assertEqual(report["totals"]["validated_recordings"], 0)
        self.assertEqual(report["totals"]["blocked_cases"], 0)
        self.assertEqual(report["totals"]["outstanding_visual_reviews"], 0)
        self.assertTrue(all(item["status"] == "not_started" for item in report["scenarios"]))
        self.assertEqual(len(report["proposals"]), 24)

    def test_fully_covered_match_and_multiple_variants_count_once(self):
        make_capture(self.root, "01-crossing", "01", "crossing")
        # Scenario 02 has two required branches: both are needed for coverage.
        make_capture(self.root, "02-full-bag-rejected", "02", "full-bag-rejected")
        report = self.report()
        branch_01 = branch_record(report, "01", "crossing")
        self.assertEqual(branch_01["status"], "covered_match")
        self.assertTrue(branch_01["covered"])
        self.assertTrue(branch_01["validated_recording"])
        self.assertTrue(branch_01["repeatable"])
        self.assertEqual(report["totals"]["validated_recordings"], 2)
        self.assertEqual(report["totals"]["repeatable_matches"], 2)
        self.assertEqual(report["totals"]["scenarios_fully_covered"], 1)
        scenario_02 = scenario_record(report, "02")
        self.assertFalse(scenario_02["covered"])
        self.assertEqual(scenario_02["status"], "partial")
        self.assertEqual(len(scenario_02["branches"]), 2)
        empty = branch_record(report, "02", "empty-bag-success")
        self.assertEqual(empty["status"], "not_started")
        self.assertFalse(empty["covered"])

        make_capture(self.root, "02-empty-bag-success", "02", "empty-bag-success")
        report = self.report()
        self.assertEqual(len(report["scenarios"]), 24)
        self.assertEqual([item["id"] for item in report["scenarios"]].count("02"), 1)
        scenario_02 = scenario_record(report, "02")
        self.assertTrue(scenario_02["covered"])
        self.assertEqual(scenario_02["status"], "covered")
        self.assertEqual(scenario_02["validated_recordings"], 2)
        self.assertEqual(report["totals"]["scenarios_fully_covered"], 2)
        self.assertEqual(scenario_record(report, "01")["status"], "covered")

    def test_missing_validated_marker_not_covered(self):
        folder = make_capture(self.root, "01-crossing", "01", "crossing")
        (folder / "validated.json").unlink()
        report = self.report()
        branch = branch_record(report, "01", "crossing")
        self.assertFalse(branch["covered"])
        self.assertTrue(branch["blocked"])
        self.assertEqual(branch["status"], "blocked")
        self.assertFalse(branch["validated_recording"])
        self.assertTrue(any("missing_validated_marker" in reason for reason in branch["reasons"]))
        self.assertEqual(report["totals"]["validated_recordings"], 0)
        self.assertEqual(report["totals"]["blocked_cases"], 1)
        self.assertEqual(scenario_record(report, "01")["status"], "blocked")

    def test_stale_manifest_or_report_blocked(self):
        folder = make_capture(self.root, "01-crossing", "01", "crossing")
        manifest_path = folder / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        manifest["revision"] = "changed-after-validation"
        _write_json(manifest_path, manifest)
        report = self.report()
        branch = branch_record(report, "01", "crossing")
        self.assertTrue(branch["blocked"])
        self.assertFalse(branch["covered"])
        self.assertTrue(any("stale_manifest" in reason for reason in branch["reasons"]))

        # Fresh capture whose reference report is stale (checkpoint mismatch).
        folder = make_capture(self.root, "03-diagonal-door", "03", "diagonal-door")
        report_path = folder / "reference-1" / "report.json"
        ref = json.loads(report_path.read_text())
        ref["checkpoints"] = 99
        _write_json(report_path, ref)
        report = self.report()
        branch = branch_record(report, "03", "diagonal-door")
        self.assertTrue(branch["blocked"])
        self.assertTrue(
            any(
                code in reason
                for reason in branch["reasons"]
                for code in ("stale_reference_report", "reference_report_not_match")
            )
        )

    def test_single_run_is_not_repeatable(self):
        make_capture(self.root, "01-crossing", "01", "crossing", blood_runs=1)
        report = self.report()
        branch = branch_record(report, "01", "crossing")
        self.assertEqual(branch["status"], "partial")
        self.assertFalse(branch["covered"])
        self.assertFalse(branch["repeatable"])
        self.assertEqual(branch["blood_runs"], 1)
        self.assertTrue(any("single_run_not_repeatable" in r for r in branch["reasons"]))
        self.assertEqual(report["totals"]["validated_recordings"], 1)
        self.assertEqual(report["totals"]["repeatable_matches"], 0)

    def test_unstable_runs_are_not_repeatable(self):
        folder = make_capture(self.root, "01-crossing", "01", "crossing", blood_runs=2)
        second = folder / "blood-1" / "report.json"
        doc = json.loads(second.read_text())
        doc["status"] = "mismatch"
        doc["differences"] = [{"index": 1, "field": "x", "expected": 1, "actual": 3}]
        _write_json(second, doc)
        report = self.report()
        branch = branch_record(report, "01", "crossing")
        self.assertFalse(branch["repeatable"])
        self.assertFalse(branch["covered"])
        self.assertTrue(any("unstable_blood_runs" in r for r in branch["reasons"]))

    def test_reproducible_mismatch_requires_classification(self):
        make_capture(self.root, "01-crossing", "01", "crossing", status="mismatch")
        report = self.report()
        branch = branch_record(report, "01", "crossing")
        self.assertEqual(branch["result"], "mismatch")
        self.assertTrue(branch["repeatable"])
        self.assertTrue(branch["unclassified"])
        self.assertFalse(branch["reproducible_difference"])
        self.assertFalse(branch["covered"])
        self.assertEqual(branch["status"], "partial")
        self.assertEqual(report["totals"]["reproducible_differences"], 0)
        self.assertEqual(report["totals"]["unclassified_findings"], 1)
        self.assertEqual(len(report["unclassified_findings"]), 1)
        self.assertEqual(len(report["findings"]), 0)

        # Unknown classifications are rejected/reported, not counted.
        _write_json(
            self.root / "01-crossing" / "classification.json",
            {"classification": "not-a-category"},
        )
        report = self.report()
        branch = branch_record(report, "01", "crossing")
        self.assertFalse(branch["covered"])
        self.assertTrue(branch["unclassified"])
        self.assertEqual(report["totals"]["reproducible_differences"], 0)
        self.assertEqual(report["totals"]["unclassified_findings"], 1)

        for classification in catalog.CLASSIFICATIONS:
            with self.subTest(classification=classification):
                _write_json(
                    self.root / "01-crossing" / "classification.json",
                    {"classification": classification, "summary": "synthetic"},
                )
                report = self.report()
                branch = branch_record(report, "01", "crossing")
                self.assertTrue(branch["covered"])
                self.assertEqual(branch["status"], "covered_difference")
                self.assertTrue(branch["reproducible_difference"])
                self.assertEqual(branch["classification"], classification)
                self.assertFalse(branch["unclassified"])
                self.assertEqual(report["totals"]["reproducible_differences"], 1)
                self.assertEqual(report["totals"]["unclassified_findings"], 0)
                self.assertEqual(len(report["findings"]), 1)
                self.assertEqual(
                    report["findings"][0]["classification"], classification
                )

    def test_review_required_keeps_outstanding_review(self):
        folder = make_capture(
            self.root, "01-crossing", "01", "crossing", visual_status="review_required"
        )
        report = self.report()
        branch = branch_record(report, "01", "crossing")
        self.assertFalse(branch["covered"])
        self.assertEqual(branch["status"], "partial")
        self.assertEqual(report["totals"]["outstanding_visual_reviews"], 2)
        self.assertEqual(len(report["outstanding_visual_reviews"]), 2)
        self.assertTrue(
            all(item["status"] == "review_required" for item in branch["outstanding_visual_reviews"])
        )

        # Removing visual review entries also keeps reviews outstanding.
        checks_path = folder / "checks.json"
        checks = json.loads(checks_path.read_text())
        for check in catalog.SCENARIOS_BY_ID["01"]["visual_checks"]:
            checks["checks"].pop(check["id"])
        _write_json(checks_path, checks)
        report = self.report()
        branch = branch_record(report, "01", "crossing")
        self.assertEqual(report["totals"]["outstanding_visual_reviews"], 2)
        self.assertFalse(branch["covered"])

        # Accepting visual reviews resolves them and completes coverage.
        make_capture(self.root, "02-full-bag-rejected", "02", "full-bag-rejected")
        checks_path = self.root / "01-crossing" / "checks.json"
        for check in catalog.SCENARIOS_BY_ID["01"]["visual_checks"]:
            checks["checks"][check["id"]] = {"status": "accepted"}
        _write_json(checks_path, checks)
        report = self.report()
        branch = branch_record(report, "01", "crossing")
        self.assertTrue(branch["covered"])
        self.assertEqual(report["totals"]["outstanding_visual_reviews"], 0)

    def test_passing_match_without_checks_is_not_gameplay_coverage(self):
        make_capture(
            self.root, "01-crossing", "01", "crossing", include_checks=False
        )
        report = self.report()
        branch = branch_record(report, "01", "crossing")
        self.assertTrue(branch["validated_recording"])
        self.assertTrue(branch["repeatable"])
        self.assertEqual(branch["result"], "match")
        self.assertTrue(branch["repeatable_match"])
        self.assertFalse(branch["covered"])
        self.assertEqual(branch["status"], "partial")
        self.assertTrue(
            any("decisive_check_unavailable" in reason for reason in branch["reasons"])
        )
        self.assertEqual(report["totals"]["outstanding_visual_reviews"], 2)
        self.assertEqual(report["totals"]["scenarios_fully_covered"], 0)

    def test_setup_trigger_and_revision_verification(self):
        # Missing case.json leaves setup/trigger verification missing -> partial.
        make_capture(self.root, "01-crossing", "01", "crossing", include_case=False)
        report = self.report()
        branch = branch_record(report, "01", "crossing")
        self.assertFalse(branch["covered"])
        self.assertEqual(branch["setup"]["status"], "missing")
        self.assertEqual(branch["triggers"]["status"], "missing")
        self.assertTrue(any("setup_verification_missing" in r for r in branch["reasons"]))
        self.assertTrue(any("triggers_not_verified" in r for r in branch["reasons"]))

        # Explicit setup failure blocks.
        make_capture(
            self.root, "02-full-bag-rejected", "02", "full-bag-rejected",
            setup_verified=False,
        )
        report = self.report()
        branch = branch_record(report, "02", "full-bag-rejected")
        self.assertTrue(branch["blocked"])
        self.assertEqual(branch["setup"]["status"], "failed")
        self.assertTrue(any("setup_not_verified" in r for r in branch["reasons"]))

        # Setup revision mismatch blocks.
        make_capture(
            self.root, "03-diagonal-door", "03", "diagonal-door", setup_revision=99
        )
        report = self.report()
        branch = branch_record(report, "03", "diagonal-door")
        self.assertTrue(branch["blocked"])
        self.assertTrue(any("setup_revision_mismatch" in r for r in branch["reasons"]))

        # Missing expected trigger blocks and is reported.
        make_capture(
            self.root, "04-equip-conflict", "04", "equip-conflict", triggers_fired=[]
        )
        report = self.report()
        branch = branch_record(report, "04", "equip-conflict")
        self.assertTrue(branch["blocked"])
        self.assertEqual(branch["triggers"]["status"], "incomplete")
        self.assertTrue(branch["triggers"]["missing"])
        self.assertTrue(any("missing_triggers" in r for r in branch["reasons"]))

    def test_malformed_artifacts_blocked(self):
        cases = [
            ("manifest", "manifest.json", "{not-json"),
            ("reference", "reference-1/report.json", "[broken"),
            ("blood-report", "blood-0/report.json", "null"),
            ("blood-frames", "blood-0/frames.jsonl", "not json\n"),
            ("checks", "checks.json", "{"),
            ("case", "case.json", "{"),
            ("classification", "classification.json", "{"),
        ]
        for index, (label, relative, text) in enumerate(cases):
            with self.subTest(artifact=label):
                root = self.root / label
                folder = make_capture(root, "01-crossing", "01", "crossing")
                (folder / relative).write_text(text)
                report = catalog.build_coverage_report([root])
                branch = branch_record(report, "01", "crossing")
                self.assertTrue(branch["blocked"], f"{label} did not block")
                self.assertFalse(branch["covered"])
                self.assertEqual(branch["status"], "blocked")
                self.assertEqual(report["totals"]["blocked_cases"], 1)

        # Capture file digest mismatch (stale capture data) blocks.
        root = self.root / "capture-digest"
        folder = make_capture(root, "01-crossing", "01", "crossing")
        (folder / "capture" / "frames.jsonl").write_text(
            (folder / "capture" / "frames.jsonl").read_text() + "\n"
        )
        report = catalog.build_coverage_report([root])
        branch = branch_record(report, "01", "crossing")
        self.assertTrue(branch["blocked"])
        self.assertTrue(any("capture_file_mismatch" in r for r in branch["reasons"]))

    def test_smoke_not_counted_as_gameplay_coverage(self):
        # Even if a smoke directory contains plausible manifest/validation data,
        # it must be ignored as smoke plumbing and never bound to scenario 01.
        make_capture(self.root, "smoke-123456", "01", "crossing")
        make_capture(self.root, "01-crossing", "01", "crossing", include_checks=False)
        report = self.report()
        self.assertEqual(report["totals"]["smoke_captures_ignored"], 1)
        self.assertEqual(len(report["ignored_captures"]), 1)
        self.assertEqual(
            report["ignored_captures"][0]["reason"], "smoke_not_gameplay"
        )
        # The non-smoke capture is still partial because checks are absent.
        branch = branch_record(report, "01", "crossing")
        self.assertEqual(branch["capture"], "01-crossing")
        self.assertFalse(branch["covered"])
        self.assertEqual(report["totals"]["scenarios_fully_covered"], 0)

        # A smoke-only root counts no gameplay coverage at all.
        smoke_only = self.root / "smoke-only"
        make_capture(smoke_only, "smoke-999", "01", "crossing")
        report = catalog.build_coverage_report([smoke_only])
        self.assertEqual(report["totals"]["validated_recordings"], 0)
        self.assertEqual(report["totals"]["repeatable_matches"], 0)
        self.assertEqual(report["totals"]["smoke_captures_ignored"], 1)
        self.assertEqual(scenario_record(report, "01")["status"], "not_started")

    def test_per_phase_and_first_six_breakdown(self):
        make_capture(self.root, "01-crossing", "01", "crossing")
        make_capture(self.root, "13-lethal-then-resurrect", "13", "lethal-then-resurrect")
        report = self.report()
        self.assertEqual(report["per_phase"]["beginner"]["scenarios"], 6)
        self.assertEqual(report["per_phase"]["beginner"]["validated_recordings"], 1)
        self.assertEqual(report["per_phase"]["adventurer"]["scenarios"], 6)
        self.assertEqual(report["per_phase"]["veteran"]["scenarios"], 6)
        self.assertEqual(report["per_phase"]["veteran"]["validated_recordings"], 1)
        self.assertEqual(report["per_phase"]["endgame"]["scenarios"], 6)
        self.assertEqual(
            [item["id"] for item in report["first_six"]],
            ["01", "02", "06", "09", "13", "21"],
        )
        first_six = {item["id"]: item for item in report["first_six"]}
        self.assertEqual(first_six["01"]["status"], "covered")
        self.assertEqual(first_six["13"]["status"], "covered")
        self.assertEqual(first_six["02"]["status"], "not_started")


class ReportCliTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.captures = self.root / "captures"
        make_capture(self.captures, "01-crossing", "01", "crossing")
        make_capture(
            self.captures, "02-full-bag-rejected", "02", "full-bag-rejected",
            status="mismatch",
        )
        make_capture(self.captures, "03-diagonal-door", "03", "diagonal-door",
                     include_validation=False)
        self.outputs = self.root / "out"

    def test_cli_writes_json_markdown_html(self):
        json_path = self.outputs / "coverage.json"
        md_path = self.outputs / "coverage.md"
        html_path = self.outputs / "coverage.html"
        code = catalog.main(
            [
                "report",
                "--captures",
                str(self.captures),
                "--json",
                str(json_path),
                "--markdown",
                str(md_path),
                "--html",
                str(html_path),
            ]
        )
        self.assertEqual(code, 0)
        report = json.loads(json_path.read_text())
        self.assertEqual(report["schema"], catalog.REPORT_SCHEMA)
        self.assertEqual(len(report["scenarios"]), 24)
        self.assertEqual(report["totals"]["scenarios"], 24)
        self.assertEqual(report["totals"]["validated_recordings"], 2)
        self.assertEqual(report["totals"]["repeatable_matches"], 1)
        self.assertEqual(report["totals"]["blocked_cases"], 1)
        self.assertEqual(report["totals"]["unclassified_findings"], 1)
        self.assertEqual(report["totals"]["reproducible_differences"], 0)
        self.assertEqual(report["totals"]["outstanding_visual_reviews"], 0)

        markdown = md_path.read_text()
        for needle in (
            "# Differential coverage report",
            "Validated recordings (required branches)",
            "| 01 | beginner | first-six | Two identical sheep | covered |",
            "| 02 | beginner | first-six | The full backpack | partial |",
            "## Per-phase breakdown",
            "## First-six order",
            "## Proposals and gaps",
            "Unclassified findings",
            "Blocked cases",
            "The Harrower refuses to die",
        ):
            self.assertIn(needle, markdown)

        page = html_path.read_text()
        self.assertIn("<!doctype html>", page)
        self.assertIn("<table>", page)
        self.assertIn("Two identical sheep", page)
        self.assertIn("Per-phase breakdown", page)
        self.assertIn("Proposals and gaps", page)
        self.assertIn("Unclassified findings", page)

    def test_cli_default_prints_json_and_catalog_output(self):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            self.assertEqual(
                catalog.main(["report", "--captures", str(self.captures)]), 0
            )
        report = json.loads(buffer.getvalue())
        self.assertEqual(report["totals"]["validated_recordings"], 2)

        catalog_path = self.outputs / "catalog.json"
        self.assertEqual(
            catalog.main(["catalog", "--json", str(catalog_path)]), 0
        )
        doc = json.loads(catalog_path.read_text())
        self.assertEqual(len(doc["scenarios"]), 24)

        self.assertEqual(
            catalog.main(["report", "--captures", str(self.root / "missing")]), 2
        )

    def test_cli_markdown_only_and_no_writes_to_captures(self):
        before = {
            path.relative_to(self.captures).as_posix(): path.read_bytes()
            for path in self.captures.rglob("*")
            if path.is_file()
        }
        md_path = self.outputs / "only.md"
        self.assertEqual(
            catalog.main(
                [
                    "report",
                    "--captures",
                    str(self.captures),
                    "--markdown",
                    str(md_path),
                ]
            ),
            0,
        )
        after = {
            path.relative_to(self.captures).as_posix(): path.read_bytes()
            for path in self.captures.rglob("*")
            if path.is_file()
        }
        self.assertEqual(before, after)
        self.assertIn("Differential coverage report", md_path.read_text())
        # Output directories created outside capture roots only.
        self.assertFalse((self.captures / "out").exists())


if __name__ == "__main__":
    unittest.main()
