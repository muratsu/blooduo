"""Canonical bundle integration, cases, cadence, reports, HTML, paired crops."""

from __future__ import annotations

import json
import shutil
import unittest
from pathlib import Path

from support import DIFF, ROOT, make_stream_from_doc, temp_dir
from cases import CASE_BUILDERS, materialize_cases, write_mock_examples
from bundle import Blocked, compute_fixture_digest, load_bundle
from comparator import compare_streams, load_stream
from runner import run_mock_case
from reports import compare_crops, write_report
from cases import mock_streams


class BundleReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = temp_dir(cls)
        cls.cases_root = cls._tmp / "cases"
        cls.cases = materialize_cases(cls.cases_root)
        cls.bundles = {cid: load_bundle(p, require_complete=True) for cid, p in cls.cases.items()}

    def test_committed_cases_match_materialized_and_validate(self):
        committed = DIFF / "cases"
        self.assertTrue(committed.is_dir())
        for case_id in CASE_BUILDERS:
            with self.subTest(case=case_id):
                bundle = load_bundle(committed / case_id, require_complete=True)
                self.assertEqual(bundle["case_id"], case_id)
                self.assertTrue(bundle["checkpoint_order"])
                # Committed bundle matches freshly materialized fixture digest.
                self.assertEqual(bundle["fixture_digest"], self.bundles[case_id]["fixture_digest"])
                self.assertGreater(len(bundle["timeline"]), 0)

    def test_cadence_cases_equal_simulated_duration(self):
        durations = {}
        for cid in ("drag-threshold-30", "drag-threshold-60", "drag-threshold-120"):
            bundle = self.bundles[cid]
            total = sum(r["delta_us"] for r in bundle["timeline"] if r["kind"] == "advance")
            durations[cid] = total
        self.assertLessEqual(max(durations.values()) - min(durations.values()), 20)
        # Frequencies encoded in manifest compatibility.
        self.assertEqual(self.bundles["drag-threshold-30"]["manifest"]["compatibility"]["settings"]["fps"], 30)
        self.assertEqual(self.bundles["drag-threshold-60"]["manifest"]["compatibility"]["settings"]["fps"], 60)
        self.assertEqual(self.bundles["drag-threshold-120"]["manifest"]["compatibility"]["settings"]["fps"], 120)

    def test_bundle_validation_blocks_incomplete_and_invalid(self):
        broken = self._tmp / "broken"
        shutil.copytree(self.cases["drag-threshold"], broken)
        manifest = json.loads((broken / "manifest.json").read_text())
        manifest["complete"] = False
        manifest["incomplete_reason"] = "INCOMPLETE"
        (broken / "manifest.json").write_text(json.dumps(manifest))
        with self.assertRaises(Blocked) as caught:
            load_bundle(broken, require_complete=True)
        self.assertEqual(caught.exception.data["code"], "INCOMPLETE_RECORDING")

    def test_fixture_digest_changes_when_fixture_changes_not_when_report_written(self):
        copy = self._tmp / "digest-case"
        shutil.copytree(self.cases["drag-threshold"], copy)
        before = compute_fixture_digest(copy)
        (copy / "results.jsonl").write_text('{"status":"pass"}\n')
        (copy / "report.json").write_text('{"status":"pass"}\n')
        self.assertEqual(compute_fixture_digest(copy), before)
        timeline = copy / "timeline.jsonl"
        timeline.write_text(timeline.read_text().replace('"x":322', '"x":323'))
        self.assertNotEqual(compute_fixture_digest(copy), before)

    def test_mock_report_contents_html_evidence_and_results(self):
        out = self._tmp / "report-drag"
        report = run_mock_case("drag-threshold", out, cases_root=self.cases_root)
        self.assertEqual(report["status"], "mock_match")
        self.assertEqual(report["label"], "mock")
        self.assertFalse(report["parity_established"])
        self.assertFalse(report["baseline_refreshed"])
        self.assertTrue((out / "report.json").is_file())
        self.assertTrue((out / "report.html").is_file())
        self.assertTrue((out / "results.jsonl").is_file())
        evidence = out / "evidence" / "released" / "blood.json"
        self.assertTrue(evidence.is_file())
        html_text = (out / "report.html").read_text()
        self.assertIn("MOCK COMPARISON", html_text)
        self.assertIn("Checkpoint-by-checkpoint", html_text)
        results = [json.loads(l) for l in (out / "results.jsonl").read_text().splitlines() if l.strip()]
        self.assertTrue(all(r["status"] in ("pass", "fail", "blocked", "skipped") for r in results))

    def test_mismatch_report_first_mismatch_inputs_later_differences(self):
        out = self._tmp / "report-missing-bar"
        report = run_mock_case("drag-threshold", out, cases_root=self.cases_root, mutation="missing-bar")
        self.assertEqual(report["status"], "mock_mismatch")
        self.assertEqual(report["first_changed_checkpoint"], "above_threshold")
        self.assertTrue(report["later_differences"])
        self.assertTrue(report["inputs"])
        html_text = (out / "report.html").read_text()
        self.assertIn("First mismatch", html_text)
        self.assertIn("above_threshold", html_text)
        self.assertIn("All differences", html_text)
        results = [json.loads(l) for l in (out / "results.jsonl").read_text().splitlines() if l.strip()]
        self.assertTrue(any(r["status"] == "fail" for r in results))

    def test_compare_streams_via_cli_style_load_stream_and_report(self):
        docs = mock_streams("cancel-then-click", fixture_digest=self.bundles["cancel-then-click"]["fixture_digest"])
        left_dir = self._tmp / "left-stream"
        right_dir = self._tmp / "right-stream"
        from comparator import write_stream
        from support import make_stream_from_doc

        write_stream(left_dir, make_stream_from_doc(docs["blood"]))
        write_stream(right_dir, make_stream_from_doc(docs["classicuo"]))
        left = load_stream(left_dir)
        right = load_stream(right_dir)
        comparison = compare_streams(left, right, case_id="cancel-then-click")
        out = self._tmp / "cmp-report"
        report = write_report(out, comparison, left_stream=left, right_stream=right)
        self.assertEqual(report["status"], "mock_match")
        self.assertFalse(report["parity_established"])

    def test_paired_crops_use_existing_image_comparator(self):
        from PIL import Image

        left = self._tmp / "crop-left.png"
        right = self._tmp / "crop-right.png"
        Image.new("RGBA", (32, 24), (10, 20, 30, 255)).save(left)
        Image.new("RGBA", (32, 24), (10, 20, 30, 255)).save(right)
        out = self._tmp / "crop-diff.png"
        result = compare_crops(left, right, out)
        self.assertEqual(result["status"], "compared")
        self.assertEqual(result["changed"], 0)
        self.assertTrue(result["passed"])
        self.assertTrue(out.is_file())
        # Different pixel detected.
        Image.new("RGBA", (32, 24), (11, 20, 30, 255)).save(right)
        result2 = compare_crops(left, right, out)
        self.assertEqual(result2["changed"], 32 * 24)
        # Size mismatch blocks rather than crashing.
        small = self._tmp / "crop-small.png"
        Image.new("RGBA", (16, 24), (0, 0, 0, 255)).save(small)
        result3 = compare_crops(left, small, out)
        self.assertEqual(result3["status"], "blocked")
        self.assertEqual(result3["reason"], "DIMENSION_MISMATCH")

    def test_report_includes_crop_blocker_on_missing_crop(self):
        bundle = self.bundles["drag-threshold"]
        docs = mock_streams("drag-threshold", fixture_digest=bundle["fixture_digest"])
        left = make_stream_from_doc(docs["blood"])
        right = make_stream_from_doc(docs["classicuo"])
        comparison = compare_streams(left, right, case_id="drag-threshold")
        out = self._tmp / "crop-report"
        report = write_report(
            out,
            comparison,
            bundle=bundle,
            left_stream=left,
            right_stream=right,
            crops=[{"checkpoint": "released", "left_path": self._tmp / "nope-a.png", "right_path": self._tmp / "nope-b.png"}],
        )
        self.assertEqual(report["crops"][0]["reason"], "MISSING_CROP")


if __name__ == "__main__":
    unittest.main()
