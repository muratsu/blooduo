"""Unit tests for the native UI state parity harness helpers."""

import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image
import support  # noqa: F401
import ui_parity


class UiParityTests(unittest.TestCase):
    def test_builtin_cases_validate_and_cover_skills_states(self):
        cases = ui_parity.load_cases(ui_parity.DEFAULT_CASES)
        self.assertIn("skills-default", cases)
        self.assertIn("skills-trade-expanded", cases)
        self.assertIn("skills-trade-expanded-scrolled", cases)
        for case_id, case in cases.items():
            validated = ui_parity.validate_case(case_id, case)
            self.assertTrue(validated["gump"])

    def test_validate_case_rejects_bad_ids_and_unknown_fields(self):
        with self.assertRaises(ValueError):
            ui_parity.validate_case("../escape", {"gump": "OptionsGump"})
        with self.assertRaises(ValueError):
            ui_parity.validate_case("bad", {"gump": "OptionsGump", "extra": 1})
        with self.assertRaises(ValueError):
            ui_parity.validate_case("bad", {"gump": "OptionsGump", "x": -1})
        with self.assertRaises(ValueError):
            ui_parity.validate_case(
                "bad", {"gump": "OptionsGump", "setup": [{"op": "unknown"}]}
            )
        with self.assertRaises(ValueError):
            ui_parity.validate_case(
                "bad",
                {
                    "gump": "OptionsGump",
                    "setup": [{"op": "scroll_gump", "dx": 1, "dy": 1, "button": "x"}],
                },
            )
        with self.assertRaises(ValueError):
            ui_parity.validate_case(
                "bad", {"gump": "OptionsGump", "classic_packets": ["zz"]}
            )
        with self.assertRaises(ValueError):
            ui_parity.validate_case(
                "bad", {"gump": "OptionsGump", "masks": [[0, 0, 0, 10]]}
            )

    def test_load_cases_supports_list_and_rejects_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cases.json"
            path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "cases": [
                            {"id": "one", "gump": "OptionsGump", "description": "first"},
                            {"id": "two", "gump": "StatusGump", "x": 10, "y": 20},
                        ],
                    }
                )
            )
            cases = ui_parity.load_cases(path)
            self.assertEqual(list(cases), ["one", "two"])
            self.assertEqual(cases["two"]["x"], 10)
            path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "cases": [
                            {"id": "dup", "gump": "OptionsGump"},
                            {"id": "dup", "gump": "StatusGump"},
                        ],
                    }
                )
            )
            with self.assertRaises(ValueError):
                ui_parity.load_cases(path)

    def test_classic_frames_emit_packets_open_command_and_input_rows(self):
        case = ui_parity.validate_case(
            "skills-expanded-scrolled",
            {
                "gump": "StandardSkillsGump",
                "x": 120,
                "y": 100,
                "classic_packets": [ui_parity.SKILLS_DEFINITIONS_PACKET],
                "classic_commands": ["demo_player"],
                "setup": [
                    {"op": "click_gump", "dx": 31, "dy": 108},
                    {
                        "op": "scroll_gump",
                        "dx": 172,
                        "dy": 78,
                        "button": "down",
                        "count": 2,
                    },
                ],
            },
        )
        frames = ui_parity.classic_frames(case)
        self.assertEqual([row["index"] for row in frames], list(range(len(frames))))
        self.assertEqual(frames[0]["events"][0]["packet"], ui_parity.ENTER_WORLD.hex())
        commands = [e for e in frames[1]["events"] if "command" in e]
        self.assertEqual(
            [e["command"] for e in commands],
            ["hide_world_hud", "demo_player", "open_gump"],
        )
        self.assertEqual((commands[-1]["x"], commands[-1]["y"]), (120, 100))
        neutral = [
            e for e in frames[1]["events"] if e.get("op") == "pointer_move"
        ]
        self.assertEqual(
            neutral, [{"step": 0, "op": "pointer_move", "x": 0, "y": 0, "button": "left"}]
        )
        pointer_rows = [
            row
            for row in frames
            if any(e.get("op") == "pointer_down" for e in row["events"])
        ]
        self.assertEqual(len(pointer_rows), 1)
        self.assertEqual(
            (pointer_rows[0]["events"][0]["x"], pointer_rows[0]["events"][0]["y"]),
            (151, 208),
        )
        scrolls = [
            row["events"][0]
            for row in frames
            if row["events"] and row["events"][0].get("op") == "scroll"
        ]
        self.assertEqual(len(scrolls), 2)
        self.assertEqual((scrolls[0]["x"], scrolls[0]["y"]), (292, 178))
        self.assertEqual(scrolls[0]["button"], "down")
        self.assertTrue(frames[-1]["image"])

    def test_setup_point_resolves_gump_relative_and_absolute(self):
        case = {"x": 120, "y": 100}
        self.assertEqual(
            ui_parity.setup_point(case, {"op": "click_gump", "dx": 31, "dy": 108}),
            (151, 208),
        )
        self.assertEqual(
            ui_parity.setup_point(case, {"op": "click", "x": 5, "y": 6}),
            (5, 6),
        )

    def test_select_blood_gump_prefers_type_and_position(self):
        nodes = [
            {"kind": "Gump", "gump_type": "SkillMenu", "x": 100, "y": 100, "w": 345, "h": 294, "visible": True},
            {"kind": "Gump", "gump_type": "SkillMenu", "x": 120, "y": 100, "w": 345, "h": 294, "visible": True},
            {"kind": "Gump", "gump_type": "None", "x": 0, "y": 0, "w": 640, "h": 480, "visible": False},
        ]
        case = {"gump": "StandardSkillsGump", "x": 120, "y": 100}
        selected = ui_parity._select_blood_gump(nodes, case, {})
        self.assertEqual(selected["x"], 120)
        with self.assertRaises(RuntimeError):
            ui_parity._select_blood_gump(
                [
                    {"kind": "Gump", "gump_type": "None", "x": 10, "y": 10, "w": 20, "h": 20, "visible": True},
                    {"kind": "Gump", "gump_type": "None", "x": 30, "y": 30, "w": 20, "h": 20, "visible": True},
                ],
                {"gump": "Custom", "x": 0, "y": 0},
                {},
            )

    def test_analyze_case_passes_identical_images_and_reports_bounds_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            case = ui_parity.validate_case(
                "sample",
                {"gump": "OptionsGump", "x": 10, "y": 20, "margin": 2, "threshold": 0},
            )
            case_dir = out / "sample"
            case_dir.mkdir()
            classic = Image.new("RGBA", (80, 80), (0, 0, 0, 0))
            classic.paste((255, 0, 0, 255), (10, 20, 50, 60))
            blood = classic.copy()
            classic_path = case_dir / "classic_full.png"
            blood_path = case_dir / "blood_full.png"
            classic.save(classic_path)
            blood.save(blood_path)
            row = ui_parity.analyze_case(
                case,
                {"ui": classic_path, "gump": [10, 20, 40, 40], "type": "OptionsGump", "gump_type": "None"},
                {"ui": blood_path, "gump": [10, 20, 40, 40], "type": "Gump", "gump_type": "None"},
                out,
            )
            self.assertEqual(row["status"], "pass")
            self.assertTrue(row["bounds_match"])
            self.assertEqual(row["changed_pixels"], 0)
            self.assertEqual(row["crop"], [8, 18, 52, 62])

            # Move the Blood gump two pixels right: bounds mismatch must fail.
            blood2 = Image.new("RGBA", (80, 80), (0, 0, 0, 0))
            blood2.paste((255, 0, 0, 255), (12, 20, 52, 60))
            blood2.save(blood_path)
            row2 = ui_parity.analyze_case(
                case,
                {"ui": classic_path, "gump": [10, 20, 40, 40], "type": "OptionsGump", "gump_type": "None"},
                {"ui": blood_path, "gump": [12, 20, 40, 40], "type": "Gump", "gump_type": "None"},
                out,
            )
            self.assertEqual(row2["status"], "fail")
            self.assertFalse(row2["bounds_match"])
            self.assertIn("gump_bounds_mismatch", row2["reasons"])

    def test_analyze_case_applies_viewport_masks(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            case = ui_parity.validate_case(
                "masked",
                {
                    "gump": "OptionsGump",
                    "x": 10,
                    "y": 20,
                    "margin": 0,
                    "threshold": 0,
                    "masks": [[20, 25, 10, 10]],
                },
            )
            case_dir = out / "masked"
            case_dir.mkdir()
            classic = Image.new("RGBA", (60, 80), (0, 0, 0, 0))
            classic.paste((255, 0, 0, 255), (10, 20, 50, 60))
            blood = Image.new("RGBA", (60, 80), (0, 0, 0, 0))
            blood.paste((0, 255, 0, 255), (10, 20, 50, 60))
            classic.save(case_dir / "c.png")
            blood.save(case_dir / "b.png")
            row = ui_parity.analyze_case(
                case,
                {"ui": case_dir / "c.png", "gump": [10, 20, 40, 40], "type": "OptionsGump", "gump_type": "None"},
                {"ui": case_dir / "b.png", "gump": [10, 20, 40, 40], "type": "Gump", "gump_type": "None"},
                out,
            )
            self.assertEqual(row["crop_pixels"], 1600)
            self.assertEqual(row["changed_pixels"], 1500)
            self.assertEqual(row["masks"], [[20, 25, 10, 10]])

    def test_report_escapes_html_and_records_blocked_cases(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            passed = {
                "case": "ok",
                "description": "<script>alert(1)</script>",
                "status": "pass",
                "passed": True,
                "changed_pixels": 0,
                "crop_pixels": 4,
                "changed_percent": 0.0,
                "bounds_match": True,
                "classic_gump": [0, 0, 2, 2],
                "blood_gump": [0, 0, 2, 2],
                "images": {},
            }
            blocked = ui_parity.blocked_result(
                {"id": "<bad>", "description": "blocked", "gump": "X", "x": 0, "y": 0, "setup": []},
                RuntimeError("boom <tag>"),
            )
            ui_parity.write_report(
                [passed, blocked], out, Path("/uo/assets"), "7.0.118.46", 640, 480
            )
            report = json.loads((out / "report.json").read_text())
            self.assertFalse(report["passed"])
            self.assertEqual(report["counts"], {"pass": 1, "fail": 0, "blocked": 1})
            html = (out / "report.html").read_text()
            self.assertNotIn("<script>alert(1)</script>", html)
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
            self.assertIn("boom &lt;tag&gt;", html)
            rows = [json.loads(line) for line in (out / "results.jsonl").read_text().splitlines() if line]
            self.assertEqual([r["status"] for r in rows], ["pass", "blocked"])


if __name__ == "__main__":
    unittest.main()
