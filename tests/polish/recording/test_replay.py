import json
import unittest
from pathlib import Path

from support import (
    EXAMPLES,
    copy_bundle,
    temp_dir,
    write_jsonl,
    read_jsonl,
)

from schema import RecordingError, validate_bundle_files
from replay import repeat_bundle, run_bundle


class ReplayTests(unittest.TestCase):
    def test_synthetic_examples_repeat_ten_fresh_generations(self):
        for name in ("drag-player", "health-target", "movement-correction"):
            with self.subTest(name=name):
                root = temp_dir(self)
                report = repeat_bundle(
                    EXAMPLES / name, root / "repeat", count=10
                )
                self.assertEqual(report["status"], "pass", report)
                self.assertEqual(report["identical_runs"], 10)
                self.assertIsNone(report["first_divergence"])
                run0 = json.loads(
                    (root / "repeat/run-00/summary.json").read_text()
                )
                self.assertEqual(run0["status"], "pass")
                self.assertEqual(run0["checks"]["fail"], 0)
                # Every run has normalized checkpoint state and ordered actions.
                normalized = read_jsonl(root / "repeat/run-09/checkpoints.jsonl")
                self.assertEqual(
                    [row["checkpoint"] for row in normalized],
                    report["checkpoints"],
                )
                self.assertTrue(all("state" in row and "actions" in row for row in normalized))

    def test_mutated_health_update_reports_first_affected_checkpoint_field_and_event(self):
        root = temp_dir(self)
        bundle = copy_bundle(EXAMPLES / "health-target", root / "mutated")
        rows = read_jsonl(bundle / "timeline.jsonl")
        health = next(row for row in rows if row.get("event") == "health")
        health["hits"] = 7
        write_jsonl(bundle / "timeline.jsonl", rows)
        result = run_bundle(bundle, root / "report")
        self.assertEqual(result.status, "fail")
        self.assertEqual(result.exit_code, 1)
        failure = result.summary["first_failure"]
        self.assertEqual(failure["checkpoint"], "after_health")
        self.assertEqual(failure["field"], "player.hits")
        self.assertEqual(failure["expected"], 42)
        self.assertEqual(failure["actual"], 7)
        divergence = json.loads((root / "report/divergence.json").read_text())
        self.assertEqual(divergence["checkpoint"], "after_health")
        self.assertEqual(divergence["field"], "player.hits")
        events = divergence["preceding_events"]
        self.assertTrue(
            any(
                row.get("kind") == "server_event"
                and row.get("event") == "health"
                and row.get("hits") == 7
                for row in events
            ),
            events,
        )
        prefix = read_jsonl(root / "report/prefix.jsonl")
        self.assertEqual(prefix[-1]["kind"], "checkpoint")
        self.assertEqual(prefix[-1]["id"], "after_health")
        self.assertFalse(any(row["tick"] > 1 for row in prefix))
        failing = [
            row for row in result.results if row["status"] == "fail"
        ]
        self.assertEqual(failing[0]["check"], "hits")
        self.assertEqual(failing[0]["field"], "player.hits")
        self.assertTrue(any(row.get("event") == "health" for row in failing[0]["events"]))

    def test_removed_row_prevents_pass(self):
        root = temp_dir(self)
        # Removing a row breaks the tick sequence: validation blocks before replay.
        bundle = copy_bundle(EXAMPLES / "health-target", root / "missing-row")
        rows = read_jsonl(bundle / "timeline.jsonl")
        rows = [row for row in rows if row.get("event") != "health"]
        write_jsonl(bundle / "timeline.jsonl", rows)
        result = run_bundle(bundle, root / "report-missing-row")
        self.assertEqual(result.status, "blocked")
        self.assertNotEqual(result.exit_code, 0)
        self.assertEqual(result.summary["first_failure"]["reason"], "DISORDERED_SEQ")

        # Removing the checkpoint row is structurally valid but its checks block.
        bundle2 = copy_bundle(EXAMPLES / "health-target", root / "missing-checkpoint")
        rows = read_jsonl(bundle2 / "timeline.jsonl")
        rows = [
            row
            for row in rows
            if not (row["kind"] == "checkpoint" and row.get("id") == "targeted")
        ]
        write_jsonl(bundle2 / "timeline.jsonl", rows)
        result2 = run_bundle(bundle2, root / "report-missing-checkpoint")
        self.assertEqual(result2.status, "blocked")
        self.assertNotEqual(result2.exit_code, 0)
        self.assertIn(
            result2.summary["first_failure"]["reason"],
            ("UNKNOWN_CHECKPOINT", "MISSING_CHECKPOINT"),
        )
        self.assertTrue(
            any(row["status"] == "blocked" for row in result2.results)
        )

    def test_unknown_protocol_and_asset_compatibility_block(self):
        root = temp_dir(self)
        bundle = copy_bundle(EXAMPLES / "health-target", root / "bad-protocol")
        manifest = json.loads((bundle / "manifest.json").read_text())
        manifest["compatibility"]["protocol"] = 99
        (bundle / "manifest.json").write_text(json.dumps(manifest))
        result = run_bundle(bundle, root / "report-protocol")
        self.assertEqual(result.status, "blocked")
        self.assertEqual(result.summary["first_failure"]["reason"], "INCOMPATIBLE_PROTOCOL")

        bundle2 = copy_bundle(EXAMPLES / "health-target", root / "bad-assets")
        manifest = json.loads((bundle2 / "manifest.json").read_text())
        manifest["compatibility"]["assets"] = "0000000000000000"
        (bundle2 / "manifest.json").write_text(json.dumps(manifest))
        result2 = run_bundle(bundle2, root / "report-assets")
        self.assertEqual(result2.status, "blocked")
        self.assertEqual(result2.summary["first_failure"]["reason"], "INCOMPATIBLE_ASSET")

    def test_incomplete_manifest_blocks_without_launch(self):
        root = temp_dir(self)
        bundle = copy_bundle(EXAMPLES / "drag-player", root / "incomplete")
        manifest = json.loads((bundle / "manifest.json").read_text())
        manifest["complete"] = False
        manifest["incomplete_reason"] = "QUEUE_OVERFLOW"
        manifest["event_coverage"] = {"observed": {}, "unsupported": 0}
        (bundle / "manifest.json").write_text(json.dumps(manifest))
        result = run_bundle(bundle, root / "report")
        self.assertEqual(result.status, "blocked")
        self.assertNotEqual(result.exit_code, 0)
        self.assertEqual(result.summary["incomplete_reason"], "QUEUE_OVERFLOW")
        self.assertEqual(result.results[0]["reason"], "QUEUE_OVERFLOW")


if __name__ == "__main__":
    unittest.main()
