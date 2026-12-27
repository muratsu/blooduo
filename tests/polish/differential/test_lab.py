"""Server-independent checks for private differential testing."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import lab
import support  # noqa: F401


class LaboratoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "captures" / "probe" / "capture"
        self.source.mkdir(parents=True)
        self.rows = [
            {
                "index": 0,
                "delta": 0,
                "steps": [0],
                "events": [{"step": 0, "packet": "1B00"}],
                "active": True,
                "image": False,
                "actions": [],
                "state": {"serial": 1},
            },
            {
                "index": 1,
                "delta": 30,
                "steps": [13, 17],
                "events": [],
                "active": True,
                "image": True,
                "actions": [{"action": "single_click"}],
                "state": {"serial": 1},
            },
        ]
        self.save()
        (self.source / "1.png").write_bytes(b"example")
        (self.root / "tiledata.mul").write_bytes(b"local")

    def save(self):
        (self.source / "frames.jsonl").write_text(
            "".join(json.dumps(r) + "\n" for r in self.rows)
        )

    def test_script_input_captures_draw_before_trailing_zero_step(self):
        frames = [{"image": True}]
        self.assertTrue(lab.needs_pre_input_image(frames, 0, [149, 0], 1))
        self.assertFalse(lab.needs_pre_input_image(frames, 0, [149, 0], 0))
        self.assertFalse(lab.needs_pre_input_image(frames, 0, [149, 1], 1))
        frames[0]["image"] = False
        self.assertFalse(lab.needs_pre_input_image(frames, 0, [149, 0], 1))
        frames.append({"image": True, "steps": [0], "delta": 0, "events": []})
        self.assertTrue(lab.needs_pre_input_image(frames, 0, [149, 0], 1))
        frames[1]["events"] = [{"step": 0, "op": "pointer_move"}]
        self.assertFalse(lab.needs_pre_input_image(frames, 0, [149, 0], 1))

    def test_trace_rotation_stays_well_below_row_limit(self):
        self.assertLess(lab.TRACE_ROTATE_ROWS, lab.TRACE_ROW_LIMIT)
        self.assertLessEqual(lab.TRACE_ROTATE_ROWS, 1024)
        self.assertFalse(lab.trace_rotation_needed(0, 2000))
        self.assertFalse(lab.trace_rotation_needed(100))
        self.assertTrue(lab.trace_rotation_needed(lab.TRACE_ROTATE_ROWS))
        self.assertTrue(lab.trace_rotation_needed(400, 200))
        self.assertFalse(lab.trace_rotation_needed(400, 10))
        self.assertEqual(lab.trace_frame_projection([0, 1, 0], []), 2)
        self.assertEqual(
            lab.trace_frame_projection([13, 17], [{"op": "pointer_down"}]),
            8,
        )
        stable_state = {
            "held": False,
            "targeting": False,
            "target": {"active": False},
        }
        stable_obs = {"held_item": None, "dragging": None, "target_cursor": None}
        self.assertTrue(lab.trace_stable(stable_obs, stable_state))
        self.assertTrue(
            lab.trace_stable(
                stable_obs | {"target_cursor": 0}, stable_state
            )
        )
        for field, value in (
            ("held", True),
            ("targeting", True),
            ("target", {"active": True}),
        ):
            self.assertFalse(
                lab.trace_stable(stable_obs, stable_state | {field: value})
            )
        for field, value in (
            ("held_item", {"serial": 1}),
            ("dragging", 7),
            ("target_cursor", 3),
        ):
            self.assertFalse(
                lab.trace_stable(stable_obs | {field: value}, stable_state)
            )

    def test_reject_invalid_capture(self):
        for field, value in (
            ("steps", [1]),
            ("events", [{"step": 0, "packet": "9100"}]),
            ("index", 3),
            ("events", [{"step": 0, "op": "keydown", "key": 97}]),
            ("image", False),
        ):
            with self.subTest(field=field), patch.dict(self.rows[1], {field: value}):
                self.save()
                with self.assertRaises(ValueError):
                    lab.read_capture(self.source)

    def test_comparison_preserves_duplicates_and_state(self):
        actual = copy.deepcopy(self.rows)
        actual[1]["actions"] *= 2
        actual[1]["state"]["serial"] = 2
        diffs = lab.compare_frames(self.rows, actual, reference=False)
        self.assertEqual([d["field"] for d in diffs], ["serial", "actions"])
        with self.assertRaises(ValueError):
            lab.compare_frames(self.rows, actual[:-1], reference=True)


    def test_legacy_rows_remain_readable_and_visual_review_is_not_certified(self):
        from PIL import Image

        original = Image.new("RGBA", (32, 24), (10, 20, 30, 255))
        original.save(self.source / "1.png")
        output = self.root / "legacy-output"
        output.mkdir()
        original.save(output / "1.png")
        self.assertTrue(
            lab.report(
                self.source,
                output,
                self.rows,
                copy.deepcopy(self.rows),
                reference=True,
            )
        )
        doc = json.loads((output / "report.json").read_text())
        self.assertEqual(doc["status"], "match")
        self.assertEqual(doc["differences"], [])
        self.assertEqual(doc["observation_format"], "legacy-v1")
        self.assertEqual(doc["visual_status"], "review_required")
        self.assertFalse(doc["certified"])
        self.assertFalse(doc["visual_parity_certified"])
        self.assertFalse(doc["state_match_certifies_visual"])
        self.assertEqual(doc["review_required"], [1])

    def test_clean_removes_only_generated_capture_directories(self):
        home = self.root / "clean-home"
        captures = home / "captures"
        scenario = captures / "01-crossing"
        smoke = captures / "smoke-123"
        unrelated = home / "keep"
        for folder in (scenario, smoke, unrelated):
            folder.mkdir(parents=True)
        (scenario / "frames.jsonl").write_bytes(b"x" * 128)
        (smoke / "frames.jsonl").write_bytes(b"y" * 64)
        with patch.object(lab, "HOME", home):
            dry = lab.clean_captures(["01-crossing"], dry_run=True)
            self.assertEqual(dry[0]["name"], "01-crossing")
            self.assertEqual(dry[0]["bytes"], 128)
            self.assertTrue(scenario.exists())
            removed = lab.clean_captures(["01-crossing"])
            self.assertEqual(removed[0]["bytes"], 128)
            self.assertFalse(scenario.exists())
            self.assertTrue(smoke.exists() and unrelated.exists())
            with self.assertRaises(ValueError):
                lab.clean_captures(["../keep"])
            with self.assertRaises(ValueError):
                lab.clean_captures(["missing"])
            with self.assertRaises(ValueError):
                lab.clean_captures()
            all_removed = lab.clean_captures(all_captures=True)
            self.assertEqual([r["name"] for r in all_removed], ["smoke-123"])
            self.assertFalse(smoke.exists())
            self.assertTrue(unrelated.exists())

    def test_offline_test_needs_validation_but_no_server_or_classic(self):
        case = self.source.parent
        manifest = case / "manifest.json"
        lab.write(
            manifest,
            {
                "format": "modernuo-local-v1",
                "client_version": lab.VERSION,
                "files": lab.inventory(self.source, self.rows),
                "viewport": [640, 480],
                "tiledata": lab.digest(self.root / "tiledata.mul"),
            },
        )
        # Preserve the enclosing test process's file creation mode.
        with (
            patch.object(lab, "HOME", self.root),
            patch("lab.os.umask"),
            patch.dict("os.environ", BLOODUO_DATA_DIR=str(self.root)),
            patch("sys.argv", ["lab.py", "test", "probe"]),
            patch("lab.running", side_effect=AssertionError("unexpected server")),
            patch("lab.classic", side_effect=AssertionError("unexpected classic")),
            patch("lab.blood", return_value=self.rows) as blood,
            patch("lab.report", return_value=True),
        ):
            with self.assertRaisesRegex(ValueError, "validation"):
                lab.main()
            blood.assert_not_called()
            lab.write(case / "validated.json", {"manifest": lab.digest(manifest)})
            with self.assertRaisesRegex(ValueError, "validation directory"):
                lab.main()
            blood.assert_not_called()
            lab.write(
                case / "validated.json",
                {"manifest": lab.digest(manifest), "report": "reference-123"},
            )
            self.assertEqual(lab.main(), 0)
            blood.assert_called_once()
            (self.source / "1.png").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "modified"):
                lab.main()
