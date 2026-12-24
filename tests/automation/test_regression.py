"""Visual baselines and failure evidence against an offline client."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

TOOLS = Path(__file__).resolve().parents[2] / "tools/blooduo"
sys.path.insert(0, str(TOOLS))
from client import Error
from commands import compare
from scenario import run


class Regression(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.baseline = self.root / "baseline.png"
        self.actual = self.root / "actual.png"
        self.diff = self.root / "diff.png"
        self.spec = self.root / "scenario.json"

    def test_rgba_threshold_masks_and_budget(self):
        image = Image.new("RGBA", (4, 2))
        image.save(self.baseline)
        image.putpixel((0, 0), (255, 0, 0, 0))
        image.putpixel((1, 0), (0, 7, 0, 0))
        image.putpixel((2, 1), (0, 0, 0, 8))
        image.save(self.actual)

        def check(**kwargs):
            return compare(self.baseline, self.actual, self.diff, **kwargs)

        self.assertEqual(check()["changed"], 3)
        result = check(masks=[[0, 0, 1, 1]], threshold=7, allow_pixels=1)
        self.assertTrue(result["passed"])
        self.assertEqual(result["bounds"], (2, 1, 3, 2))
        self.assertEqual(result["maximum"], 8)
        with Image.open(self.diff) as delta:
            self.assertEqual(list(delta.getdata()), [0, 0, 0, 0, 0, 0, 8, 0])
        for masks in ([[0, 0, 0, 1]], [[0, 0, 5, 1]], [[0, 0, 2, 2], [2, 0, 2, 2]]):
            with self.assertRaises(Error):
                check(masks=masks)
        with self.assertRaisesRegex(Error, "WOULD_OVERWRITE_INPUT"):
            compare(self.baseline, self.actual, self.baseline)

    def test_scenario_baseline_and_synchronized_failure(self):
        Image.new("RGBA", (2, 2), (255, 0, 255, 255)).save(self.baseline)
        step = {
            "method": "screenshot",
            "params": {"region": [0, 0, 2, 2]},
            "baseline": "baseline.png",
            "masks": [[0, 0, 1, 2]],
            "threshold": 1,
            "allow_pixels": 2,
        }

        def play():
            self.spec.write_text(
                json.dumps({"version": 1, "fixture": "container", "steps": [step]})
            )
            return run(self.spec)

        self.assertTrue(play()["steps"][0]["passed"])
        step["allow_pixels"] = 0
        with self.assertRaisesRegex(Error, "SCENARIO_FAILED") as caught:
            play()
        failure = caught.exception.data
        self.assertEqual(failure["error"]["code"], "VISUAL_DIFFERENCE")
        data = json.loads(Path(failure["evidence"]).read_text())
        self.assertEqual(data["tick"], failure["steps"][0]["tick"])
        self.assertEqual(data["events"]["cursor"], data["event_count"])
        self.assertTrue(data["entities"] and data["nodes"] and data["player"])
        self.assertEqual(data["requests"][-1]["frame"], data["frame"])
        self.assertTrue(Path(data["image"]).is_file())
        step["threshold"] = 256
        with self.assertRaisesRegex(Error, "INVALID_THRESHOLD"):
            play()


if __name__ == "__main__":
    unittest.main()
