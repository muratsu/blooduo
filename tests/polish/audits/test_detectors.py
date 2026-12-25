"""Automated detector, baseline/mask and scenario-validation tests (no client)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[3]
for path in (
    ROOT / "tools/blooduo/audits",
    ROOT / "tools/blooduo",
    ROOT / "tests/polish/audits",
):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from adapter import Blocked, load_jsonl, validate_bundle_dir  # noqa: E402
from detectors import (  # noqa: E402
    DetectorError,
    badge_rect,
    check_probe_expectations,
    compare_exact,
    detect_chat_caret,
    detect_chat_cleared,
    detect_chat_glyphs,
    detect_health_fill,
    detect_item_preview,
    detect_target_crosshair,
    measure_health_fill,
    measure_noise,
    shift_probe_map,
)


class HealthFillTests(unittest.TestCase):
    def _track_image(self, blue_columns, start=3, inset=3, width=109):
        image = Image.new("RGBA", (150, 24), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        track = (10, 6, width, 8)
        draw.rectangle((track[0], track[1], track[0] + width - 1, track[1] + 7), fill=(140, 32, 24, 255))
        for col in blue_columns:
            draw.rectangle((track[0] + col, track[1], track[0] + col, track[1] + 7), fill=(49, 98, 156, 255))
        return image, list(track)

    def test_full_half_zero_exact_measurement(self):
        for hits, expected_cols in ((1000, 103), (500, 51), (0, 0)):
            image, track = self._track_image(range(3, 3 + expected_cols))
            outcome = detect_health_fill(image, track, 1000, hits)
            self.assertEqual(outcome.status, "pass", (hits, outcome.actual))
            self.assertEqual(outcome.actual["columns"], expected_cols)
            measured = measure_health_fill(image, track)
            self.assertEqual(measured["interior_rect"], [13, 6, 103, 8])
            self.assertEqual(measured["inset"], 3)

    def test_direction_clipping_and_stale_fill_fail(self):
        # Right-aligned fill fails the left-to-right direction rule.
        image, track = self._track_image(range(106 - 51, 106))
        outcome = detect_health_fill(image, track, 1000, 500)
        self.assertEqual(outcome.status, "fail")
        self.assertIn("wrong_direction", outcome.actual["problems"])
        # Fill in the transparent texture margin is not clipped.
        image, track = self._track_image(range(0, 103))
        outcome = detect_health_fill(image, track, 1000, 1000)
        self.assertEqual(outcome.status, "fail")
        self.assertIn("not_clipped", outcome.actual["problems"])
        # Stale fill at zero HP fails even though the state can be zero.
        image, track = self._track_image(range(3, 54))
        outcome = detect_health_fill(image, track, 1000, 0)
        self.assertEqual(outcome.status, "fail")
        self.assertIn("old_fill_remains", outcome.actual["problems"])
        # Off-by-one columns default to exact failing comparison (no tolerance).
        image, track = self._track_image(range(3, 53))
        self.assertEqual(detect_health_fill(image, track, 1000, 500).status, "fail")
        self.assertEqual(detect_health_fill(image, track, 1000, 500, tolerance=1).status, "pass")


class ItemPreviewTests(unittest.TestCase):
    def _image(self, pointer=(50, 50), item=True, badge=True):
        image = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        px, py = pointer
        if item:
            draw.rectangle((px - 1, py - 2, px + 2, py), fill=(222, 222, 74, 255))
        if badge:
            bx, by, bw, bh = badge_rect(pointer)
            draw.rectangle((bx, by, bx + bw - 1, by + bh - 1), fill=(139, 232, 105, 255))
        return image

    def test_badge_excluded_and_badge_only_fails(self):
        pointer = (50, 50)
        control = detect_item_preview(self._image(pointer, item=True, badge=True), pointer)
        self.assertEqual(control.status, "pass")
        self.assertGreaterEqual(control.actual["pixels"], 4)
        badge_only = detect_item_preview(self._image(pointer, item=False, badge=True), pointer)
        self.assertEqual(badge_only.status, "fail")
        self.assertIn("item_graphic_missing", badge_only.actual["problems"])
        # Badge rectangle pixels are excluded from the item pixel count.
        badge_image = self._image(pointer, item=False, badge=True)
        measured = detect_item_preview(badge_image, pointer)
        self.assertEqual(measured.actual["pixels"], 0)
        self.assertGreater(measured.actual["badge_pixels"], 0)


class ChatDetectorTests(unittest.TestCase):
    RECT = [3, 6, 120, 18]

    def _image(self, glyphs=False, caret=False, cleared=False):
        image = Image.new("RGBA", (140, 40), (0, 0, 0, 0))
        if cleared:
            return image
        draw = ImageDraw.Draw(image)
        x, y, w, h = self.RECT
        draw.rectangle((x, y, x + w - 1, y + h - 1), fill=(0, 0, 0, 128))
        if glyphs:
            for i in range(30):
                draw.point((x + 6 + i, y + 4 + (i % 8)), fill=(139, 180, 189, 255))
        if caret:
            draw.line((x + 4, y + 3, x + 4, y + 14), fill=(245, 245, 245, 255), width=1)
        return image

    def test_glyph_visibility_and_invisible_glyph_seed(self):
        focused = self._image(caret=True)
        typed = self._image(glyphs=True, caret=True)
        control = detect_chat_glyphs(typed, focused, self.RECT)
        self.assertEqual(control.status, "pass", control.actual)
        invisible = self._image(glyphs=False, caret=True)
        seeded = detect_chat_glyphs(invisible, focused, self.RECT)
        self.assertEqual(seeded.status, "fail")
        self.assertIn("glyphs_not_visible", seeded.actual["problems"])
        self.assertIn("glyph_change_missing", seeded.actual["problems"])
        self.assertEqual(detect_chat_caret(typed, self.RECT).status, "pass")
        self.assertEqual(detect_chat_caret(self._image(cleared=True), self.RECT).status, "fail")
        self.assertEqual(detect_chat_cleared(self._image(cleared=True), self.RECT).status, "pass")
        self.assertEqual(detect_chat_cleared(typed, self.RECT).status, "fail")


class TargetDetectorTests(unittest.TestCase):
    def test_crosshair_presence_and_absence(self):
        image = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        px, py = 50, 50
        for dx, dy, w, h in [(-16, -1, 7, 2), (10, -1, 7, 2), (-1, -16, 2, 7), (-1, 10, 2, 7)]:
            draw.rectangle((px + dx, py + dy, px + dx + w - 1, py + dy + h - 1), fill=(156, 233, 255, 255))
        self.assertEqual(detect_target_crosshair(image, (px, py), True).status, "pass")
        self.assertEqual(detect_target_crosshair(image, (px, py), False).status, "fail")
        blank = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
        self.assertEqual(detect_target_crosshair(blank, (px, py), False).status, "pass")
        self.assertEqual(detect_target_crosshair(blank, (px, py), True).status, "fail")

    def test_probe_expectations_and_shifted_hit_region(self):
        probes = [
            {"x": 10, "y": 10, "ui_key": "gump.7.34.image.0", "world_serial": 65, "ui_alpha": 255},
            {"x": 20, "y": 20, "ui_key": None, "world_serial": 66, "ui_alpha": 0},
        ]
        expectations = [
            {"x": 10, "y": 10, "ui_key_prefix": "gump.7.34", "world_serial": 65, "ui_alpha_min": 255},
            {"x": 20, "y": 20, "ui_none": True, "world_serial": 66, "ui_alpha_max": 0},
        ]
        self.assertEqual(check_probe_expectations(probes, expectations).status, "pass")
        wrong = [dict(probes[0], world_serial=0), dict(probes[1])]
        seeded = check_probe_expectations(wrong, expectations)
        self.assertEqual(seeded.status, "fail")
        self.assertIn("wrong_world_recipient", seeded.actual["mismatches"][0]["problems"])
        shifted = shift_probe_map(probes, 12)
        self.assertEqual(check_probe_expectations(shifted, expectations).status, "fail")


class BaselineAndMaskTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.baseline = self.root / "baseline.png"
        self.actual = self.root / "actual.png"
        self.diff = self.root / "diff.png"

    def test_exact_compare_threshold_allowance_and_noise(self):
        base = Image.new("RGBA", (8, 8), (10, 20, 30, 255))
        base.save(self.baseline)
        self.assertEqual(compare_exact(base, self.baseline, diff_path=self.diff).status, "pass")
        changed = base.copy()
        changed.putpixel((0, 0), (255, 0, 0, 255))
        changed.putpixel((1, 0), (150, 0, 0, 255))
        changed.save(self.actual)
        exact = compare_exact(changed, self.baseline, diff_path=self.diff)
        self.assertEqual(exact.status, "fail")
        self.assertEqual(exact.actual["changed"], 2)
        self.assertTrue(self.diff.is_file())
        allowed = compare_exact(changed, self.baseline, allow_pixels=1)
        self.assertEqual(allowed.status, "fail")
        self.assertEqual(compare_exact(changed, self.baseline, allow_pixels=2).status, "pass")
        # Masking the subject is rejected; masking an unrelated area is allowed.
        with self.assertRaises(DetectorError) as caught:
            compare_exact(changed, self.baseline, subject_rect=[0, 0, 4, 4], masks=[[0, 0, 2, 2]])
        self.assertEqual(caught.exception.data["code"], "MASK_COVERS_SUBJECT")
        allowed_mask = compare_exact(
            changed,
            self.baseline,
            subject_rect=[4, 4, 4, 4],
            masks=[[0, 0, 1, 1]],
        )
        self.assertEqual(allowed_mask.status, "fail")  # one remaining changed pixel
        self.assertEqual(allowed_mask.actual["changed"], 1)
        with self.assertRaises(DetectorError):
            compare_exact(changed, self.baseline, masks=[[7, 7, 2, 2]])
        with self.assertRaises(DetectorError):
            compare_exact(changed, self.baseline, masks=[[0, 0, 8, 8]])
        noise = measure_noise([base, base.copy(), changed])
        self.assertEqual(noise["max_changed"], 2)
        self.assertEqual(noise["rows"][0]["changed"], 0)

    def test_missing_baseline_blocks_check(self):
        image = Image.new("RGBA", (4, 4), (0, 0, 0, 0))
        outcome = compare_exact(image, self.root / "missing.png")
        self.assertEqual(outcome.status, "blocked")
        self.assertEqual(outcome.reason, "missing_baseline")


class ScenarioValidationTests(unittest.TestCase):
    def test_shared_example_validates_locally_and_canonically(self):
        shared = ROOT / "tests/polish/audits/shared-example"
        spec = validate_bundle_dir(shared)
        self.assertEqual(spec.manifest["case_id"], "drag-player")
        self.assertEqual(len(spec.timeline), 10)
        self.assertIn(spec.validation.validator, ("recording.schema", "local"))
        if spec.validation.validator == "recording.schema":
            self.assertEqual(spec.validation.canonical, "passed")

    def test_incomplete_and_unsupported_events_cannot_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = {
                "version": 1,
                "case_id": "drag-player",
                "source": "synthetic",
                "fixture": "world",
                "width": 640,
                "height": 480,
                "backing_scale": 1,
                "zoom": 1,
                "complete": False,
                "incomplete_reason": "INCOMPLETE",
            }
            (root / "manifest.json").write_text(json.dumps(manifest))
            (root / "timeline.jsonl").write_text(
                '{"tick":1,"seq":0,"kind":"advance","delta_us":16000}\n'
                '{"tick":1,"seq":1,"kind":"flush"}\n'
                '{"tick":1,"seq":2,"kind":"checkpoint","id":"x"}\n'
            )
            with self.assertRaises(Blocked) as caught:
                validate_bundle_dir(root)
            self.assertEqual(caught.exception.data["code"], "INCOMPLETE_RECORDING")
            manifest["complete"] = True
            manifest.pop("incomplete_reason")
            (root / "manifest.json").write_text(json.dumps(manifest))
            (root / "timeline.jsonl").write_text(
                '{"tick":1,"seq":0,"kind":"advance","delta_us":16000}\n'
                '{"tick":1,"seq":1,"kind":"input","op":"bogus","x":1,"y":1}\n'
                '{"tick":1,"seq":2,"kind":"flush"}\n'
                '{"tick":1,"seq":3,"kind":"checkpoint","id":"x"}\n'
            )
            with self.assertRaises(Blocked) as caught:
                validate_bundle_dir(root)
            self.assertEqual(caught.exception.data["code"], "UNSUPPORTED_EVENT")
            # Ticks must start with advance and seq starts at zero.
            (root / "timeline.jsonl").write_text(
                '{"tick":1,"seq":0,"kind":"flush"}\n'
                '{"tick":1,"seq":1,"kind":"checkpoint","id":"x"}\n'
            )
            with self.assertRaises(Blocked) as caught:
                validate_bundle_dir(root)
            self.assertIn(caught.exception.data["code"], ("TICK_MUST_START_WITH_ADVANCE", "DISORDERED_SEQ"))


if __name__ == "__main__":
    unittest.main()
