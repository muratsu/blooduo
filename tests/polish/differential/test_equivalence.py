"""Equivalence preconditions: metadata, fixture digest, reference revision, setup."""

from __future__ import annotations

import copy
import unittest

from support import make_stream_from_doc
from cases import materialize_cases, mock_streams
from bundle import load_bundle, compute_fixture_digest
from equivalence import verify_equivalence
from support import temp_dir


class EquivalenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = temp_dir(cls)
        cls.cases = materialize_cases(cls._tmp / "cases")
        cls.bundles = {cid: load_bundle(p, require_complete=True) for cid, p in cls.cases.items()}

    def _docs(self, case_id="drag-threshold"):
        bundle = self.bundles[case_id]
        docs = mock_streams(case_id, fixture_digest=bundle["fixture_digest"])
        docs["blood"]["metadata"]["source_revision"] = "blood-rev-1"
        docs["classicuo"]["metadata"]["source_revision"] = "cuo-rev-1"
        return bundle, docs

    def test_matching_metadata_is_equivalent(self):
        bundle, docs = self._docs()
        result = verify_equivalence(
            docs["blood"]["metadata"], docs["classicuo"]["metadata"], bundle,
            reference_revision="cuo-rev-1",
        )
        self.assertTrue(result["equivalent"])
        self.assertEqual(result["issues"], [])
        self.assertEqual(result["blocked_checks"], [])

    def test_missing_reference_metadata_blocks(self):
        bundle, docs = self._docs()
        result = verify_equivalence(docs["blood"]["metadata"], None, bundle)
        self.assertFalse(result["equivalent"])
        self.assertEqual(result["issues"][0]["code"], "MISSING_REFERENCE_METADATA")
        self.assertIn("*", result["blocked_checks"])

    def test_stale_fixture_blocks(self):
        bundle, docs = self._docs()
        docs["classicuo"]["metadata"]["fixture_digest"] = "0" * 64
        result = verify_equivalence(docs["blood"]["metadata"], docs["classicuo"]["metadata"], bundle)
        self.assertFalse(result["equivalent"])
        self.assertTrue(any(i["code"] == "STALE_FIXTURE" and i["class"] == "fixture" for i in result["issues"]))

    def test_stale_reference_revision_blocks(self):
        bundle, docs = self._docs()
        result = verify_equivalence(
            docs["blood"]["metadata"], docs["classicuo"]["metadata"], bundle,
            reference_revision="cuo-rev-2",
        )
        self.assertFalse(result["equivalent"])
        issue = next(i for i in result["issues"] if i["code"] == "STALE_REFERENCE")
        self.assertEqual(issue["class"], "reference")

    def test_failed_setup_never_equivalent(self):
        bundle, docs = self._docs()
        docs["blood"]["metadata"]["setup"] = "failed:fixture-load"
        result = verify_equivalence(docs["blood"]["metadata"], docs["classicuo"]["metadata"], bundle)
        self.assertFalse(result["equivalent"])
        self.assertTrue(any(i["code"] == "SETUP_FAILED" for i in result["issues"]))

    def test_metadata_mismatches_classified_fixture_vs_timing(self):
        bundle, docs = self._docs()
        right = copy.deepcopy(docs["classicuo"]["metadata"])
        right["assets"] = "other-assets"
        right["animation_phase"] = 1
        result = verify_equivalence(docs["blood"]["metadata"], right, bundle)
        self.assertFalse(result["equivalent"])
        by_code = {i["code"]: i for i in result["issues"]}
        self.assertEqual(by_code["METADATA_MISMATCH"]["class"], "fixture")
        self.assertEqual(by_code["TIMING_MISMATCH"]["class"], "timing")
        self.assertEqual(by_code["TIMING_MISMATCH"]["blocks"], "timing")

    def test_viewport_scale_zoom_against_manifest(self):
        bundle, docs = self._docs()
        right = copy.deepcopy(docs["classicuo"]["metadata"])
        right["viewport"] = {"width": 800, "height": 600}
        right["zoom"] = 2
        result = verify_equivalence(docs["blood"]["metadata"], right, bundle)
        codes = {i["code"] for i in result["issues"]}
        self.assertIn("VIEWPORT_MISMATCH", codes)
        self.assertIn("METADATA_MISMATCH", codes)
        self.assertIn("ZOOM_MISMATCH", codes)

    def test_initial_pick_must_match_start_precondition(self):
        bundle, docs = self._docs()
        right = copy.deepcopy(docs["classicuo"]["metadata"])
        right["initial_pick"] = "mobile-near"
        result = verify_equivalence(docs["blood"]["metadata"], right, bundle)
        self.assertTrue(any(i["code"] == "INITIAL_PICK_MISMATCH" for i in result["issues"]))

    def test_missing_required_metadata_field_blocks(self):
        bundle, docs = self._docs()
        right = copy.deepcopy(docs["classicuo"]["metadata"])
        del right["animation_phase"]
        result = verify_equivalence(docs["blood"]["metadata"], right, bundle)
        self.assertFalse(result["equivalent"])
        self.assertTrue(any(i["code"] == "MISSING_REFERENCE_METADATA" and i["field"] == "animation_phase" for i in result["issues"]))


if __name__ == "__main__":
    unittest.main()
