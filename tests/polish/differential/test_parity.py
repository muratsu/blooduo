"""Regression tests for noise-aware visual reporting."""

import json
import tempfile
import unittest
from pathlib import Path

import support  # noqa: F401
from PIL import Image

# isort: split
import catalog
import parity


class ParityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.delta = Image.new("L", (640, 480))
        self.noise = self.delta.copy()

    def test_self_replay_noise_is_spatial(self):
        self.delta.paste(16, (0, 0, 320, 28))
        self.noise.paste(99, (0, 0, 320, 28))
        result = parity.score(self.delta, self.noise, {}, {})
        self.assertEqual(result["frame"]["extra"], 0)
        self.assertEqual(result["toolbar"]["severity"], "review")
        self.noise = self.noise.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        result = parity.score(self.delta, self.noise, {}, {})
        self.assertEqual(result["toolbar"]["severity"], "critical")
        self.assertEqual(result["toolbar"]["extra"], 320 * 28)

    def test_local_failure_even_with_low_frame_score(self):
        entry = {"crop": [100, 100, 96, 96]}
        state = {
            "gumps": [{"serial": "backpack", "x": 100, "y": 100, "w": 100, "h": 100}]
        }
        self.delta.paste(255, (100, 100, 150, 130))
        result = parity.score(self.delta, self.noise, entry, state)
        self.assertEqual(result["frame"]["severity"], "low")
        self.assertEqual(result["pointer"]["severity"], "major")
        self.assertEqual(result["backpack"]["severity"], "major")

    def analyze(self):
        doc = {
            "images": [{"index": 0, "status": "compared", "diff_image": "diff-0.png"}],
            "issues": [],
            "review_required": [],
            "visual_status": "certified",
            "certified": True,
            "visual_parity_certified": True,
        }
        self.delta.save(self.root / "diff-0.png")
        parity.analyze(doc, [{"state": {}}], self.root, self.root / "self")
        return doc

    def test_missing_baseline_blocks_and_identical_passes(self):
        self.assertEqual(self.analyze()["visual_status"], "blocked")
        (self.root / "self").mkdir()
        self.noise.save(self.root / "self/diff-0.png")
        self.assertEqual(self.analyze()["visual_status"], "certified")
        self.delta.paste(255, (0, 0, 640, 480))
        doc = self.analyze()
        self.assertEqual(doc["visual_status"], "flagged")
        self.assertFalse(doc["visual_parity_certified"])

    def test_recurring_across_cases_and_visual_only_catalog_mismatch(self):
        groups = parity.summarize(
            [
                {
                    "index": i,
                    "regions": {"frame": {"fraction": i / 10, "severity": "major"}},
                }
                for i in (2, 3, 4)
            ]
        )
        self.assertEqual(groups["frame"]["worst"], 4)
        self.assertTrue(groups["frame"]["recurring"])
        for case in ("one", "two"):
            run = self.root / case / "blood-1"
            run.mkdir(parents=True)
            (run / "report.json").write_text(
                json.dumps(
                    {
                        "status": "mismatch",
                        "differences": [],
                        "visual_status": "flagged",
                        "visual_analysis": {"groups": groups},
                    }
                )
            )
            (run / "frames.jsonl").write_text(
                json.dumps({"index": 0, "state": {}, "active": True, "actions": []})
            )
            self.assertEqual(catalog._parse_blood_run(run)["status"], "mismatch")
        self.assertEqual(len(parity.recurring(self.root)["frame"]), 2)
