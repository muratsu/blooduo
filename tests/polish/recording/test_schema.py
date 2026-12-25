import json
import unittest
from pathlib import Path

from support import EXAMPLES, RECORDING, copy_bundle, temp_dir, write_jsonl, read_jsonl

from schema import RecordingError, validate_bundle_files, validate_bootstrap, strict_loads


class SchemaTests(unittest.TestCase):
    def test_canonical_examples_and_schema_file_validate(self):
        schema = json.loads((RECORDING / "schema/v1.json").read_text())
        self.assertEqual(schema["$id"], "blooduo-recording-v1")
        for name in ("drag-player", "health-target", "movement-correction"):
            with self.subTest(name=name):
                bundle = validate_bundle_files(EXAMPLES / name, require_complete=True)
                self.assertEqual(bundle.manifest["version"], 1)
                self.assertTrue(bundle.checkpoints)
                self.assertTrue(bundle.checks)
                self.assertEqual(bundle.manifest["source"], "synthetic")

    def test_unknown_version_disordered_rows_and_unresolved_refs_reject(self):
        root = temp_dir(self)
        bundle = copy_bundle(EXAMPLES / "drag-player", root / "bundle")
        manifest = json.loads((bundle / "manifest.json").read_text())
        manifest["version"] = 2
        (bundle / "manifest.json").write_text(json.dumps(manifest))
        with self.assertRaises(RecordingError) as caught:
            validate_bundle_files(bundle)
        self.assertEqual(caught.exception.data["code"], "UNKNOWN_VERSION")

        bundle2 = copy_bundle(EXAMPLES / "drag-player", root / "bundle2")
        rows = read_jsonl(bundle2 / "timeline.jsonl")
        rows[1]["seq"] = 9
        write_jsonl(bundle2 / "timeline.jsonl", rows)
        with self.assertRaises(RecordingError) as caught:
            validate_bundle_files(bundle2)
        self.assertEqual(caught.exception.data["code"], "DISORDERED_SEQ")

        bundle3 = copy_bundle(EXAMPLES / "health-target", root / "bundle3")
        rows = read_jsonl(bundle3 / "timeline.jsonl")
        rows[1]["entity"] = "missing-alias"
        write_jsonl(bundle3 / "timeline.jsonl", rows)
        with self.assertRaises(RecordingError) as caught:
            validate_bundle_files(bundle3)
        self.assertEqual(caught.exception.data["code"], "UNRESOLVED_ENTITY")

        bundle4 = copy_bundle(EXAMPLES / "health-target", root / "bundle4")
        actions = read_jsonl(bundle4 / "expected/actions.jsonl")
        actions[0]["entity"] = "missing-alias"
        write_jsonl(bundle4 / "expected/actions.jsonl", actions)
        with self.assertRaises(RecordingError) as caught:
            validate_bundle_files(bundle4)
        self.assertEqual(caught.exception.data["code"], "UNRESOLVED_ENTITY")

    def test_incomplete_and_incompatible_manifest_rejected(self):
        root = temp_dir(self)
        bundle = copy_bundle(EXAMPLES / "drag-player", root / "bundle")
        manifest = json.loads((bundle / "manifest.json").read_text())
        manifest["complete"] = False
        (bundle / "manifest.json").write_text(json.dumps(manifest))
        with self.assertRaises(RecordingError) as caught:
            validate_bundle_files(bundle)
        self.assertEqual(caught.exception.data["code"], "MISSING_FIELD")
        self.assertEqual(caught.exception.data["field"], "incomplete_reason")

        manifest["incomplete_reason"] = "QUEUE_OVERFLOW"
        (bundle / "manifest.json").write_text(json.dumps(manifest))
        loaded = validate_bundle_files(bundle, require_complete=False)
        self.assertFalse(loaded.manifest["complete"])
        with self.assertRaises(RecordingError) as caught:
            validate_bundle_files(bundle, require_complete=True)
        self.assertEqual(caught.exception.data["code"], "INCOMPLETE_RECORDING")

        manifest["complete"] = True
        manifest["incomplete_reason"] = "QUEUE_OVERFLOW"
        (bundle / "manifest.json").write_text(json.dumps(manifest))
        with self.assertRaises(RecordingError) as caught:
            validate_bundle_files(bundle, require_complete=False)
        self.assertEqual(caught.exception.data["code"], "INCONSISTENT_COMPLETENESS")

    def test_bootstrap_compatibility_and_duplicate_json(self):
        manifest = {
            "version": 1,
            "case_id": "boot",
            "source": "synthetic",
            "fixture": "world",
            "width": 640,
            "height": 480,
            "backing_scale": 1,
            "zoom": 1,
            "complete": True,
            "bootstrap": "bootstrap.json",
        }
        boot = {
            "version": 1,
            "fixture": "world",
            "width": 640,
            "height": 480,
            "aliases": {"player": 287454020},
            "view": {"screen": "in-game", "map": 0, "width": 640, "height": 480},
            "player": {"alias": "player", "x": 1000, "y": 1000},
            "entities": [],
            "ui": [],
        }
        validate_bootstrap(boot, manifest)
        bad = dict(boot)
        bad["fixture"] = "gump"
        with self.assertRaises(RecordingError) as caught:
            validate_bootstrap(bad, manifest)
        self.assertEqual(caught.exception.data["code"], "INCOMPATIBLE_STATE")

        with self.assertRaises(RecordingError) as caught:
            strict_loads('{"version":1,"version":1}')
        self.assertEqual(caught.exception.data["code"], "DUPLICATE_FIELD")

    def test_checkpoint_and_sequence_order_requirements(self):
        root = temp_dir(self)
        bundle = copy_bundle(EXAMPLES / "drag-player", root / "bundle")
        rows = read_jsonl(bundle / "timeline.jsonl")
        # Put the checkpoint before its flush while keeping sequence numbers valid.
        checkpoint = rows.pop()
        rows.insert(len(rows) - 1, checkpoint)
        per_tick = {}
        for row in rows:
            seq = per_tick.get(row["tick"], 0)
            row["seq"] = seq
            per_tick[row["tick"]] = seq + 1
        write_jsonl(bundle / "timeline.jsonl", rows)
        with self.assertRaises(RecordingError) as caught:
            validate_bundle_files(bundle)
        self.assertEqual(caught.exception.data["code"], "CHECKPOINT_BEFORE_FLUSH")


if __name__ == "__main__":
    unittest.main()
