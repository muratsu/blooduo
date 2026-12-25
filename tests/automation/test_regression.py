"""Visual baselines and failure evidence against an offline client."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

TOOLS = Path(__file__).resolve().parents[2] / "tools/blooduo"
sys.path.insert(0, str(TOOLS))
from client import Error
from commands import COMMANDS, compare
from suite import files
from scenario import run
from scenario_validation import RULES, read_scenario


class Regression(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.baseline = self.root / "baseline.png"
        self.actual = self.root / "actual.png"
        self.diff = self.root / "diff.png"
        self.spec = self.root / "scenario.json"

    def test_all_commands_have_scenario_policy(self):
        self.assertEqual(
            set(COMMANDS) - RULES.keys(), {"credentials", "stop", "resume", "batch"}
        )
        self.assertTrue(RULES.keys() <= set(COMMANDS))
        for file in files(Path(__file__).parent):
            self.assertTrue(read_scenario(file)["steps"])

    @patch("scenario.launch")
    def test_late_validation_error_never_launches(self, launch):
        invalid = [
            {"method": "click", "params": {"targte": "login.submit"}},
            {"method": "move", "params": {"target": "window", "to": [1, True]}},
            {"method": "step", "params": {"count": 6001}},
            {"method": "step", "params": {"count": True}},
            {"method": "wait", "params": {"target": "login.submit", "timeout": -1}},
            {"method": "expect", "params": {"path": "player.x"}},
            {"method": "scroll", "params": {"target": "list", "button": "left"}},
            {"method": "fill", "params": {"target": "field", "text": "é" * 2050}},
            {"method": "credentials"},
            {"method": "screenshot", "params": {"output": "ignored.png"}},
            {"method": "screenshot", "baseline": "missing.png"},
            {"method": "press", "params": {"key": "typo+X"}},
            {"method": "world", "params": {"limit": 513}},
            {
                "method": "hover",
                "params": {"target": {"ancestor": {"ancestor": "window"}}},
            },
        ]
        for step in invalid:
            with self.subTest(method=step["method"]):
                self.spec.write_text(
                    json.dumps({"version": 1, "steps": [{"method": "step"}, step]})
                )
                with self.assertRaises(Error) as err:
                    run(self.spec)
                self.assertEqual(err.exception.data["index"], 1)
        launch.assert_not_called()

    @patch("scenario.launch")
    def test_invalid_file_diagnostics(self, launch):
        for raw, code in [
            ('{"version":1,"steps":[}', "INVALID_JSON"),
            ('{"version":1,"steps":[],"steps":[]}', "DUPLICATE_FIELD"),
            ('{"version":1,"steps":[],"width":1e999}', "INVALID_NUMBER"),
            ('{"version":true,"steps":[]}', "INVALID_FIELD"),
            ('{"version":2,"steps":[]}', "INVALID_FIELD"),
            ('{"version":1,"steps":[],"fixture":"bad"}', "INVALID_FIELD"),
            ('{"version":1,"steps":[],"extra":true}', "UNKNOWN_FIELD"),
        ]:
            self.spec.write_text(raw)
            with self.assertRaisesRegex(Error, code):
                run(self.spec)
        launch.assert_not_called()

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

        passed = play()
        self.assertTrue(passed["steps"][0]["passed"])
        settings = Path(passed["directory"]) / "runtime" / "settings.json"
        self.assertTrue(settings.is_file())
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
