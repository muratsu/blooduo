"""Comparator proofs: matching, precise diffs, seeds, tolerances, mock labels."""

from __future__ import annotations

import copy
import json
import unittest

from support import ROOT, make_stream_from_doc  # noqa: F401
from cases import mock_streams
from comparator import (
    compare_streams,
    seed_duplicate_reply,
    seed_one_tick_delay,
    seed_wrong_target,
)
from bundle import Blocked


class ComparatorTests(unittest.TestCase):
    def _pair(self, case_id="drag-threshold"):
        docs = mock_streams(case_id, fixture_digest="d" * 64)
        return make_stream_from_doc(docs["blood"]), make_stream_from_doc(docs["classicuo"]), docs

    def test_matching_mock_streams_are_labelled_mock_and_never_parity(self):
        left, right, _ = self._pair()
        result = compare_streams(left, right)
        self.assertEqual(result["status"], "mock_match")
        self.assertTrue(result["mock"])
        self.assertEqual(result["label"], "mock")
        self.assertFalse(result["parity_established"])
        self.assertIn("MOCK COMPARISON", result["label_note"])
        self.assertEqual(result["difference_count"], 0)
        self.assertEqual(result["matching_checkpoints"], result["total_checkpoints"])

    def test_missing_bar_is_precise(self):
        left, right, _ = self._pair()
        for row in right.checkpoints:
            if row["checkpoint"] in ("above_threshold", "released"):
                row["state"]["ui"]["player_bar_count"] = 0
                row["state"]["ui"]["health_bar_count"] = 0
        result = compare_streams(left, right)
        self.assertEqual(result["status"], "mock_mismatch")
        first = result["first_mismatch"]
        self.assertEqual(first["checkpoint"], "above_threshold")
        self.assertIn("bar_count", first["path"])
        self.assertEqual(first["right"], 0)
        self.assertEqual(first["left"], 1)
        self.assertTrue(first["earliest"])
        # Later differences are kept.
        self.assertTrue(any(d["checkpoint"] == "released" for d in result["differences"]))
        self.assertEqual(result["first_changed_checkpoint"], "above_threshold")

    def test_extra_pickup_is_precise_action_diff(self):
        left, right, _ = self._pair()
        for row in right.checkpoints:
            if row["checkpoint"] == "released":
                row["actions"] = row["actions"] + [
                    {"action": "pick_up", "entity": "player", "amount": 1}
                ]
        result = compare_streams(left, right)
        first = result["first_mismatch"]
        self.assertEqual(first["checkpoint"], "released")
        self.assertEqual(first["path"], "actions[0]")
        self.assertEqual(first["kind"], "action_extra")
        self.assertEqual(first["right"]["action"], "pick_up")

    def test_wrong_target_is_precise_and_ordered(self):
        left, right, _ = self._pair("target-bar-world")
        for row in right.checkpoints:
            for action in row["actions"]:
                if action.get("action") == "target_object":
                    action["entity"] = "mobile-near"
        result = compare_streams(left, right)
        first = result["first_mismatch"]
        self.assertEqual(first["checkpoint"], "bar_selected")
        self.assertEqual(first["path"], "actions[0].entity")
        self.assertEqual(first["left"], "player")
        self.assertEqual(first["right"], "mobile-near")
        # Both accepted replies retained later.
        self.assertTrue(any(d["checkpoint"] == "world_selected" for d in result["differences"]))

    def test_duplicate_reply_detected_in_order(self):
        left, right, _ = self._pair("target-bar-world")
        right = seed_duplicate_reply(right)
        result = compare_streams(left, right)
        first = result["first_mismatch"]
        self.assertEqual(first["checkpoint"], "bar_selected")
        self.assertIn(first["kind"], ("action_extra", "action_missing", "action_value"))
        # Target request is duplicated -> extra action at index 1.
        self.assertEqual(first["path"], "actions[1]")
        self.assertEqual(first["kind"], "action_extra")

    def test_seed_wrong_target_helper(self):
        left, right, _ = self._pair("target-bar-world")
        mutated = seed_wrong_target(right)
        result = compare_streams(left, mutated)
        self.assertEqual(result["first_mismatch"]["path"], "actions[0].entity")
        self.assertEqual(result["first_mismatch"]["checkpoint"], "bar_selected")

    def test_one_tick_delay_reports_earliest_changed_checkpoint(self):
        left, right, _ = self._pair("drag-threshold")
        delayed = seed_one_tick_delay(right, checkpoint="below_threshold")
        result = compare_streams(left, delayed, checkpoint_order=["start", "pressed", "below_threshold", "above_threshold", "released"])
        first = result["first_mismatch"]
        self.assertEqual(first["checkpoint"], "below_threshold")
        self.assertIn(first["kind"], ("value", "timing"))
        self.assertTrue(first["earliest"])

    def test_ignore_framing_memory_wall_time(self):
        left, right, _ = self._pair()
        for row in right.checkpoints:
            row["state"]["framing"] = {"socket": 3, "packet_len": 99}
            row["state"]["memory_address"] = "0xdeadbeef"
            row["state"]["wall_ms"] = 1234
            row["state"]["timestamp"] = 999
        result = compare_streams(left, right)
        self.assertEqual(result["difference_count"], 0)

    def test_tolerance_requires_rationale_and_reports_raw_delta(self):
        left, right, _ = self._pair()
        for row in right.checkpoints:
            if row["checkpoint"] == "released":
                row["state"]["player"]["x"] = 3311  # delta 1
        with self.assertRaises(ValueError):
            compare_streams(left, right, tolerances=[{"field": "state.player.x", "tolerance": 2}])
        result = compare_streams(
            left,
            right,
            tolerances=[
                {
                    "field": "state.player.x",
                    "tolerance": 2,
                    "rationale": "one-tile prediction tolerance",
                }
            ],
        )
        self.assertEqual(result["difference_count"], 0)
        # Exceeding tolerance keeps raw delta and justification.
        for row in right.checkpoints:
            if row["checkpoint"] == "released":
                row["state"]["player"]["x"] = 3320
        result2 = compare_streams(
            left,
            right,
            tolerances=[
                {
                    "field": "state.player.x",
                    "tolerance": 2,
                    "rationale": "one-tile prediction tolerance",
                }
            ],
        )
        diff = result2["first_mismatch"]
        self.assertEqual(diff["delta"], 10)
        self.assertEqual(diff["tolerance"], 2)
        self.assertEqual(diff["justification"], "one-tile prediction tolerance")

    def test_exception_requires_case_field_rationale_revision(self):
        left, right, _ = self._pair()
        for row in right.checkpoints:
            if row["checkpoint"] == "released":
                row["state"]["ui"]["player_bar"]["offset_y"] = 19
        bad = [{"case_id": "drag-threshold", "field": "state.ui.player_bar.offset_y", "rationale": "x"}]
        with self.assertRaises(ValueError):
            compare_streams(left, right, exceptions=bad)
        narrow = [
            {
                "case_id": "drag-threshold",
                "field": "state.ui.player_bar.offset_y",
                "rationale": "known 1px anchor rounding difference reviewed",
                "review_revision": "review-2026-12",
                "classification": "intended_divergence",
            }
        ]
        result = compare_streams(left, right, exceptions=narrow)
        self.assertEqual(result["status"], "mock_match_with_exceptions")
        self.assertEqual(result["accepted_count"], 1)
        self.assertEqual(result["differences"][0]["classification"], "intended_divergence")
        self.assertEqual(result["differences"][0]["exception"]["review_revision"], "review-2026-12")
        # Exception for another case does not apply.
        other = [{**narrow[0], "case_id": "other-case"}]
        result_other = compare_streams(left, right, exceptions=other)
        self.assertEqual(result_other["status"], "mock_mismatch")

    def test_case_mismatch_and_order_diffs_block_or_report(self):
        left, right, _ = self._pair()
        right.metadata["case_id"] = "other-case"
        with self.assertRaises(Blocked) as caught:
            compare_streams(left, right)
        self.assertEqual(caught.exception.data["code"], "CASE_MISMATCH")

    def test_canonical_aliases_remap_numeric_serials(self):
        left, right, _ = self._pair("target-overlap")
        left.metadata["aliases"] = {"static-raised": 999}
        right.metadata["aliases"] = {"static-raised": 1000}
        for row in left.checkpoints:
            if row["state"]["input"].get("selected_target") == "static-raised":
                row["state"]["input"]["selected_target"] = "static-raised"
        result = compare_streams(left, right)
        self.assertEqual(result["difference_count"], 0)


if __name__ == "__main__":
    unittest.main()
