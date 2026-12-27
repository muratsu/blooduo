"""Unit tests for the synthetic gump parity harness helpers."""

import json
import struct
import tempfile
import unittest
from pathlib import Path

from PIL import Image
import support  # noqa: F401
import gump_parity


class GumpParityTests(unittest.TestCase):
    def test_cases_use_classic_layout_and_existing_commands(self):
        self.assertIn("basic-panel", gump_parity.CASES)
        for name, case in gump_parity.CASES.items():
            validated = gump_parity.validate_case(name, case)
            self.assertTrue(validated["layout"], name)
            layout = gump_parity.classic_layout(validated["layout"])
            self.assertTrue(layout.startswith("{ ") and layout.endswith(" }"), name)
            packet = gump_parity.gump_packet(
                layout, validated["lines"], validated["x"], validated["y"]
            )
            self.assertEqual(packet[0], 0xB0)
            # The UO variable-length field includes the 3-byte header.
            self.assertEqual(struct.unpack(">H", packet[1:3])[0], len(packet))
            sender, serial, x, y, cmd_len = struct.unpack(">IIIIH", packet[3:21])
            self.assertEqual(
                (sender, serial, x, y),
                (34, 7, validated["x"], validated["y"]),
            )
            self.assertEqual(packet[21:21 + cmd_len].decode("ascii"), layout)

    def test_gump_packet_encodes_utf16be_lines_and_serial(self):
        layout = gump_parity.classic_layout(["resizepic 0 0 5054 100 80"])
        packet = gump_parity.gump_packet(layout, ["Hi"], 12, 34, sender=99, serial=42)
        sender, serial, x, y, cmd_len = struct.unpack(">IIIIH", packet[3:21])
        self.assertEqual((sender, serial, x, y), (99, 42, 12, 34))
        offset = 21 + cmd_len
        self.assertEqual(struct.unpack(">H", packet[offset:offset + 2])[0], 1)
        length = struct.unpack(">H", packet[offset + 2:offset + 4])[0]
        self.assertEqual(length, 2)
        self.assertEqual(packet[offset + 4:offset + 8], "Hi".encode("utf-16be"))

    def test_layout_file_single_case_and_mapping(self):
        with tempfile.TemporaryDirectory() as tmp:
            single = Path(tmp) / "one.json"
            single.write_text(
                json.dumps(
                    {
                        "name": "custom-one",
                        "description": "custom",
                        "x": 20,
                        "y": 30,
                        "sender": 12,
                        "serial": 99,
                        "layout": ["resizepic 0 0 5054 120 90"],
                        "lines": ["A"],
                    }
                )
            )
            cases = gump_parity.load_layout_file(single)
            self.assertEqual(list(cases), ["custom-one"])
            case = cases["custom-one"]
            self.assertEqual((case["x"], case["y"], case["sender"], case["serial"]), (20, 30, 12, 99))
            self.assertEqual(case["layout"], ["resizepic 0 0 5054 120 90"])

            mapping = Path(tmp) / "many.json"
            mapping.write_text(
                json.dumps(
                    {
                        "cases": {
                            "custom-two": {
                                "layout": ["resizepic 0 0 5054 60 40"],
                            }
                        }
                    }
                )
            )
            merged = gump_parity.load_layout_file(mapping, {"builtin": gump_parity.validate_case("builtin", gump_parity.CASES["basic-panel"])})
            self.assertIn("builtin", merged)
            self.assertIn("custom-two", merged)
            self.assertEqual(merged["custom-two"]["serial"], 7)
            self.assertEqual(merged["custom-two"]["lines"], [])

    def test_layout_file_rejects_invalid_cases(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.json"
            bad.write_text(json.dumps({"cases": {"broken": {"layout": []}}}))
            with self.assertRaises(ValueError):
                gump_parity.load_layout_file(bad)

    def test_diff_threshold_ignores_single_level_alpha_rounding(self):
        a = Image.new("RGBA", (2, 1))
        a.putdata([(4, 2, 2, 191), (200, 40, 20, 255)])
        b = Image.new("RGBA", (2, 1))
        b.putdata([(4, 2, 2, 192), (200, 60, 20, 255)])
        _, changed0 = gump_parity.diff_image(a, b, 0)
        _, changed1 = gump_parity.diff_image(a, b, 1)
        _, changed20 = gump_parity.diff_image(a, b, 20)
        self.assertEqual(changed0, 2)
        self.assertEqual(changed1, 1)
        self.assertEqual(changed20, 0)

    def test_clamp_rect_expands_and_clips_to_viewport(self):
        self.assertEqual(
            gump_parity.clamp_rect((40, 40, 300, 200), 640, 480),
            (36, 36, 344, 244),
        )
        self.assertEqual(
            gump_parity.clamp_rect((0, 0, 10, 10), 640, 480),
            (0, 0, 14, 14),
        )


if __name__ == "__main__":
    unittest.main()
