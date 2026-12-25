"""Integration test: six offline cases, repeat measurement and seeded detector proofs."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for path in (ROOT / "tools/blooduo/audits", ROOT / "tools/blooduo", ROOT / "tests/polish/audits"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))


class SeededDetectorTest(unittest.TestCase):
    def test_offline_suite_and_seeded_checks(self):
        data_dir = os.environ.get("BLOODUO_DATA_DIR", str(Path.home() / "Downloads/Ultima Online Classic"))
        if not Path(data_dir).exists():
            self.skipTest("local UO assets not available (set BLOODUO_DATA_DIR)")
        os.environ["BLOODUO_DATA_DIR"] = data_dir
        from runner import main

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            code = main(["--suite", "offline", "--repeat", "1", "--seeds", "--out", str(out)])
            summary = json.loads((out / "summary.json").read_text())
            self.assertEqual(code, 0, json.dumps(summary.get("findings"), indent=2))
            self.assertTrue(summary["passed"])
            self.assertEqual(summary["counts"]["fail"], 0)
            self.assertEqual(summary["counts"]["skipped"], 0)
            # All six cases ran and wrote their own results.jsonl.
            self.assertEqual(len(summary["runs"]), 6)
            for run in summary["runs"]:
                self.assertTrue((Path(run["run_dir"]) / "results.jsonl").is_file())
            # Seeded defects are caught while controls pass and state assertions stay pass.
            seeds = summary["seeds"]
            self.assertTrue(seeds["passed"])
            names = {seed["name"]: seed for seed in seeds["seeds"]}
            self.assertEqual(
                set(names),
                {"invisible_chat_glyphs", "badge_only_gold_drag", "stale_health_fill", "shifted_hit_region"},
            )
            for name, seed in names.items():
                self.assertEqual(seed["control_status"], "pass", name)
                self.assertEqual(seed["seeded_status"], "fail", name)
                self.assertEqual(seed["state_assertions_status"], "pass", name)
            # Sample evidence requirements: crops exist and evidence paths resolve.
            first = summary["runs"][0]
            run_dir = Path(first["run_dir"])
            results = [json.loads(line) for line in (run_dir / "results.jsonl").read_text().splitlines()]
            for row in results:
                for evidence in row["evidence"]:
                    self.assertTrue((run_dir / evidence).exists(), f"{row['check']}: {evidence}")
            # Report index contains scenario/config grouping and failure links.
            page = (out / "index.html").read_text()
            for case_id in ("drag-player", "health-update", "target-occlusion", "gold-drag", "chat-submit", "resize-stack"):
                self.assertIn(case_id, page)
            self.assertIn("offline-headless-640x480-1x", page)


if __name__ == "__main__":
    unittest.main()
