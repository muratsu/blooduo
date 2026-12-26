"""Visual checkpoints, trigger evidence, crops, and image-check machinery."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

import support  # noqa: F401
import lab
import observations
import visual


def make_state(
    *,
    pointer=(80, 60),
    hits=100,
    max_hits=100,
    graphic=400,
    hue=0,
    sheep=True,
    sheep_graphic=0xD0,
    sheep_hue=0,
    item_parent="player",
    width=160,
    height=120,
):
    px, py = pointer
    mobiles = [
        {
            "role": "player",
            "serial": 1,
            "graphic": graphic,
            "hue": hue,
            "hits": hits,
            "max_hits": max_hits,
            "dead": False,
            "x": 1000,
            "y": 1000,
            "z": 0,
            "direction": 0,
        }
    ]
    if sheep:
        mobiles.append(
            {
                "role": "sheep-a",
                "serial": 2,
                "graphic": sheep_graphic,
                "hue": sheep_hue,
                "hits": 20,
                "max_hits": 20,
                "dead": False,
                "x": 1001,
                "y": 1000,
                "z": 0,
                "direction": 2,
            }
        )
    return {
        "schema": 2,
        "serial": 1,
        "x": 1000,
        "y": 1000,
        "z": 0,
        "graphic": graphic,
        "direction": 0,
        "hits": hits,
        "max_hits": max_hits,
        "map": 0,
        "targeting": False,
        "health_bars": 0,
        "held": False,
        "view": {"width": width, "height": height, "pointer_x": px, "pointer_y": py},
        "player": copy.deepcopy(mobiles[0]),
        "mobiles": mobiles,
        "items": [
            {
                "role": "bandage",
                "serial": 3,
                "graphic": 0xE75,
                "hue": 0,
                "amount": 1,
                "parent": item_parent,
                "layer": 0,
                "x": 1000,
                "y": 1000,
                "z": 0,
            }
        ],
        "gumps": [],
        "held_item": None,
        "target": {"active": False, "cursor": None, "selected": None, "last_target": None},
    }


def capture_rows(states, manual=None, *, decorate=True):
    manual = manual or {}
    rows = []
    previous = None
    for i, state in enumerate(states):
        triggers = visual.detect_triggers(previous, state, manual.get(i, []))
        row = {
            "index": i,
            "delta": 0 if i == 0 else 16,
            "steps": [0] if i == 0 else [16],
            "events": [],
            "image": True,
            "active": True,
            "actions": [],
            "state": copy.deepcopy(state),
            "triggers": [t["trigger"] for t in triggers],
            "trigger_evidence": triggers,
        }
        if manual.get(i):
            row["manual_triggers"] = list(manual[i])
        rows.append(row)
        previous = state
    if decorate:
        visual.annotate_visual_rows(rows)
    return rows


def write_images(folder, indices, size=(160, 120)):
    folder.mkdir(parents=True, exist_ok=True)
    for i in indices:
        color = (10 + i * 20, 40 + i * 10, 90 + i * 5, 255)
        image = Image.new("RGBA", size, color)
        # Add a stable pattern so crops have visible structure.
        for x in range(0, size[0], 8):
            for y in range(0, size[1], 8):
                if (x // 8 + y // 8 + i) % 3 == 0:
                    image.putpixel((x, y), (255, 255, 255, 255))
        image.save(folder / f"{i}.png")


class VisualCheckpointTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "capture"
        self.output = self.root / "result"

    def health_rows(self):
        states = [
            make_state(hits=100, max_hits=100),
            make_state(hits=55, max_hits=100),
            make_state(hits=55, max_hits=100),
        ]
        return capture_rows(states)

    def prepare(self, rows, indices=None):
        indices = indices if indices is not None else [r["index"] for r in rows if r["image"]]
        write_images(self.source, indices)
        write_images(self.output, indices)

    def report(self, rows, actual_rows, **kwargs):
        self.prepare(rows)
        kwargs.setdefault("required_fields", observations.DEFAULT_REQUIRED_FIELDS)
        kwargs.setdefault("observation_format", observations.OBSERVATION_FORMAT)
        result = lab.report(self.source, self.output, rows, actual_rows, reference=True, **kwargs)
        doc = json.loads((self.output / "report.json").read_text())
        return result, doc

    def test_triggers_detect_health_body_disappear_parent_and_explicit_without_mouse(self):
        base = make_state()
        health = [t for t in visual.detect_triggers(base, make_state(hits=42)) if t["trigger"] == "health_update"]
        self.assertEqual(len(health), 1)
        self.assertEqual(health[0]["entities"], ["player"])
        self.assertEqual(health[0]["evidence"]["changes"][0]["from"], {"hits": 100, "max_hits": 100})
        self.assertEqual(health[0]["evidence"]["changes"][0]["to"], {"hits": 42, "max_hits": 100})

        body = [t for t in visual.detect_triggers(base, make_state(sheep_graphic=0x2, sheep_hue=0x497)) if t["trigger"] == "body_changed"]
        self.assertEqual(len(body), 1)
        self.assertEqual(body[0]["entities"], ["sheep-a"])
        self.assertEqual(body[0]["evidence"]["changes"][0]["to"], {"graphic": 2, "hue": 0x497})

        vanish = [t for t in visual.detect_triggers(base, make_state(sheep=False)) if t["trigger"] == "object_disappeared"]
        self.assertEqual(vanish[0]["entities"], ["sheep-a"])
        self.assertEqual(vanish[0]["evidence"]["removed"][0]["kind"], "mobile")

        parent = [t for t in visual.detect_triggers(base, make_state(item_parent="sheep-a")) if t["trigger"] == "item_parent_changed"]
        self.assertEqual(parent[0]["entities"], ["bandage"])
        self.assertEqual(parent[0]["evidence"]["changes"][0]["from"]["parent"], "player")
        self.assertEqual(parent[0]["evidence"]["changes"][0]["to"]["parent"], "sheep-a")

        explicit = visual.detect_triggers(base, base, ["explicit"])
        self.assertEqual(explicit[0]["trigger"], "explicit")
        self.assertTrue(explicit[0]["evidence"]["manual"])

        # A state sequence with no pointer/input events still produces trigger frames.
        rows = capture_rows([base, make_state(hits=55), make_state(hits=55)])
        self.assertEqual(rows[1]["triggers"], ["health_update"])
        self.assertTrue(all(not row["events"] for row in rows))
        self.assertEqual(rows[0]["visual"]["phase"], "before")
        self.assertEqual(rows[1]["visual"]["phase"], "during")
        self.assertEqual(rows[2]["visual"]["phase"], "after")
        self.assertEqual(rows[0]["visual"]["id"], rows[1]["visual"]["id"])
        self.assertEqual(rows[1]["visual"]["id"], rows[2]["visual"]["id"])
        self.assertEqual(rows[1]["visual"]["entities"], ["player"])
        self.assertEqual(rows[1]["visual"]["evidence"][0]["trigger"], "health_update")
        self.assertEqual(visual.validate_visual_capture(rows), [])

    def test_replay_reproduces_same_trigger_frames_without_extra_input(self):
        expected = self.health_rows()
        actual = capture_rows([copy.deepcopy(r["state"]) for r in expected])
        self.assertEqual([r["triggers"] for r in expected], [r["triggers"] for r in actual])
        self.assertEqual(
            [r.get("visual", {}).get("phase") for r in expected],
            [r.get("visual", {}).get("phase") for r in actual],
        )
        diffs = lab.compare_frames(
            expected,
            actual,
            reference=True,
            required_fields=observations.DEFAULT_REQUIRED_FIELDS,
        )
        self.assertEqual(diffs, [])

        # Explicit checkpoint trigger is replayed from recorded manual metadata.
        states = [make_state(), make_state(), make_state()]
        manual_rows = capture_rows(states, manual={1: ["explicit"]})
        self.assertEqual(manual_rows[1]["triggers"], ["explicit"])
        self.assertEqual(manual_rows[1]["manual_triggers"], ["explicit"])
        replay_rows = capture_rows(
            [copy.deepcopy(r["state"]) for r in manual_rows],
            manual={1: list(r["manual_triggers"]) for r in manual_rows if "manual_triggers" in r},
        )
        self.assertEqual(
            [r["triggers"] for r in manual_rows],
            [r["triggers"] for r in replay_rows],
        )

    def test_report_pairs_before_during_after_with_crops_pointer_evidence_and_pixels(self):
        rows = self.health_rows()
        actual = copy.deepcopy(rows)
        result, doc = self.report(
            rows,
            actual,
            visual_checks=[{"id": "health-visual", "trigger": "health_update", "max_changed_pixels": 0}],
        )
        self.assertTrue(result)
        self.assertEqual(doc["status"], "match")
        self.assertEqual(doc["differences"], [])
        self.assertEqual(doc["visual_status"], "certified")
        self.assertTrue(doc["visual_parity_certified"])
        self.assertFalse(doc["state_match_certifies_visual"])
        self.assertEqual(doc["trigger_names"], ["health_update"])
        self.assertEqual(doc["triggers_fired"][0]["index"], 1)
        self.assertEqual(doc["triggers_fired"][0]["entities"], ["player"])
        group = doc["visual_checkpoints"][0]
        self.assertEqual(group["id"], "trigger-1-health_update")
        for phase in ("before", "during", "after"):
            entry = group["phases"][phase]
            self.assertIsNotNone(entry)
            self.assertEqual(entry["phase"], phase)
            self.assertEqual(entry["trigger"], "health_update")
            self.assertEqual(entry["entities"], ["player"])
            self.assertEqual(entry["pointer"], [80, 60])
            crop = entry["crop"]
            self.assertEqual(len(crop), 4)
            self.assertGreaterEqual(crop[0], 0)
            self.assertGreaterEqual(crop[1], 0)
            self.assertLessEqual(crop[0] + crop[2], 160)
            self.assertLessEqual(crop[1] + crop[3], 120)
            self.assertEqual(entry["changed_pixels"], 0)
            self.assertEqual(entry["crop_changed_pixels"], 0)
            self.assertTrue((self.output / entry["expected_crop"]).is_file())
            self.assertTrue((self.output / entry["actual_crop"]).is_file())
            self.assertTrue(entry["trigger_evidence"])
        html = (self.output / "report.html").read_text()
        for needle in ("Visual trigger", "before", "during", "after", "pointer", "crop changed pixels", "Relevant crop"):
            self.assertIn(needle, html)

    def test_stale_image_with_correct_state_is_flagged(self):
        rows = self.health_rows()
        actual = copy.deepcopy(rows)
        self.prepare(rows)
        # Corrupt only the replayed "during" image; state and actions still match.
        Image.new("RGBA", (160, 120), (0, 0, 0, 255)).save(self.output / "1.png")
        result = lab.report(
            self.source,
            self.output,
            rows,
            actual,
            reference=True,
            required_fields=observations.DEFAULT_REQUIRED_FIELDS,
            visual_checks=[{"id": "health-visual", "trigger": "health_update", "max_changed_pixels": 0}],
            observation_format=observations.OBSERVATION_FORMAT,
        )
        doc = json.loads((self.output / "report.json").read_text())
        self.assertFalse(result)
        self.assertEqual(doc["differences"], [])  # state match
        self.assertEqual(doc["status"], "mismatch")
        self.assertEqual(doc["visual_status"], "flagged")
        self.assertFalse(doc["visual_parity_certified"])
        check = doc["visual_checks"][0]
        self.assertEqual(check["status"], "flagged")
        self.assertIn(1, check["flagged_indices"])
        self.assertGreater(doc["visual_review"][1]["changed_pixels"], 0)

    def test_missing_baseline_or_image_blocks(self):
        rows = self.health_rows()
        actual = copy.deepcopy(rows)
        self.prepare(rows)
        (self.source / "0.png").unlink()
        result = lab.report(
            self.source,
            self.output,
            rows,
            actual,
            reference=True,
            required_fields=observations.DEFAULT_REQUIRED_FIELDS,
            visual_checks=[{"id": "health-visual", "trigger": "health_update", "max_changed_pixels": 0}],
            observation_format=observations.OBSERVATION_FORMAT,
        )
        doc = json.loads((self.output / "report.json").read_text())
        self.assertFalse(result)
        self.assertEqual(doc["status"], "blocked")
        self.assertEqual(doc["visual_status"], "blocked")
        self.assertTrue(any(i["reason"] == "missing_baseline_image" for i in doc["visual_issues"]))
        self.assertTrue(any(c["status"] == "blocked" for c in doc["visual_checks"]))

        write_images(self.source, [0])
        (self.output / "1.png").unlink()
        result = lab.report(
            self.source,
            self.output,
            rows,
            actual,
            reference=True,
            required_fields=observations.DEFAULT_REQUIRED_FIELDS,
            visual_checks=[{"id": "health-visual", "trigger": "health_update", "max_changed_pixels": 0}],
            observation_format=observations.OBSERVATION_FORMAT,
        )
        doc = json.loads((self.output / "report.json").read_text())
        self.assertFalse(result)
        self.assertEqual(doc["status"], "blocked")
        self.assertTrue(any(i["reason"] == "missing_actual_image" for i in doc["visual_issues"]))

    def test_unautomated_visual_judgment_is_review_required_not_certified(self):
        rows = self.health_rows()
        actual = copy.deepcopy(rows)
        result, doc = self.report(rows, actual, expected_triggers=["health_update"])
        self.assertTrue(result)
        self.assertEqual(doc["status"], "match")
        self.assertEqual(doc["visual_status"], "review_required")
        self.assertFalse(doc["certified"])
        self.assertFalse(doc["visual_parity_certified"])
        self.assertFalse(doc["state_match_certifies_visual"])
        self.assertEqual(doc["review_required"], [0, 1, 2])
        self.assertTrue(all(entry["review_required"] for entry in doc["visual_review"]))
        html = (self.output / "report.html").read_text()
        self.assertIn("Review required (not certified)", html)
        self.assertIn("visual parity certified: false", html)

    def test_trigger_fired_and_not_fired_evidence(self):
        idle_states = [make_state(), make_state(), make_state()]
        idle = capture_rows(idle_states)
        actual = copy.deepcopy(idle)
        self.prepare(idle)
        lab.report(
            self.source,
            self.output,
            idle,
            actual,
            reference=True,
            required_fields=observations.DEFAULT_REQUIRED_FIELDS,
            expected_triggers=["health_update"],
            observation_format=observations.OBSERVATION_FORMAT,
        )
        doc = json.loads((self.output / "report.json").read_text())
        self.assertEqual(doc["status"], "blocked")
        self.assertEqual(doc["missing_expected_triggers"], ["health_update"])
        self.assertTrue(any(i["reason"] == "expected_trigger_not_fired" for i in doc["visual_issues"]))
        self.assertEqual(doc["triggers_fired"], [])

        # A replay that loses the recorded trigger is caught by comparison too.
        expected = self.health_rows()
        replayed = copy.deepcopy(expected)
        replayed[1]["triggers"] = []
        replayed[1]["trigger_evidence"] = []
        diffs = lab.compare_frames(
            expected,
            replayed,
            reference=True,
            required_fields=observations.DEFAULT_REQUIRED_FIELDS,
        )
        self.assertEqual(diffs[0]["index"], 1)
        self.assertEqual(diffs[0]["field"], "triggers")

    def test_crop_bounds_and_pointer_metadata(self):
        self.assertEqual(visual.crop_bounds(0, 0, 160, 120), [0, 0, 96, 96])
        self.assertEqual(visual.crop_bounds(159, 119, 160, 120), [64, 24, 96, 96])
        self.assertEqual(visual.crop_bounds(-10, -5, 160, 120), [0, 0, 96, 96])
        self.assertEqual(visual.crop_bounds(500, 500, 160, 120), [64, 24, 96, 96])
        row = {
            "index": 0,
            "state": make_state(pointer=(0, 119), width=160, height=120),
            "triggers": [],
        }
        self.assertEqual(visual.row_pointer(row), [0, 119])
        rows = capture_rows(
            [
                make_state(pointer=(2, 2), hits=100),
                make_state(pointer=(2, 2), hits=50),
                make_state(pointer=(2, 2), hits=50, width=999),
            ]
        )
        self.assertEqual(rows[1]["visual"]["pointer"], [2, 2])
        self.assertEqual(rows[1]["visual"]["crop"], [0, 0, 96, 96])
        self.assertEqual(rows[1]["visual"]["viewport"], [160, 120])
        self.assertEqual(visual.validate_visual_capture(rows), [])

    def test_capture_validation_accepts_new_schema_and_rejects_truncated_trigger_group(self):
        rows = self.health_rows()
        rows[0]["events"] = [{"step": 0, "packet": "1B00"}]
        rows[0]["delta"] = 0
        rows[0]["steps"] = [0]
        rows[1]["delta"] = 16
        rows[1]["steps"] = [16]
        rows[2]["delta"] = 16
        rows[2]["steps"] = [16]
        folder = self.root / "frames"
        folder.mkdir(parents=True)
        (folder / "frames.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        captured = lab.read_capture(folder)
        self.assertEqual(captured[1]["triggers"], ["health_update"])
        # Removing the after frame metadata makes the trigger group incomplete.
        rows[2].pop("visual")
        (folder / "frames.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        with self.assertRaisesRegex(ValueError, "Invalid visual checkpoint"):
            lab.read_capture(folder)


if __name__ == "__main__":
    unittest.main()
