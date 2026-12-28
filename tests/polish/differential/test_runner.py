"""Runner tests: fake real streams, blockers, repeatability, native probe."""

from __future__ import annotations

import copy
import json
import unittest
from unittest.mock import patch
from subprocess import CompletedProcess
from pathlib import Path

from support import ROOT, temp_dir, make_stream_from_doc
from cases import materialize_cases, mock_streams
from bundle import load_bundle
from comparator import write_stream
from runner import probe_native, run_case, run_native_case


class RunnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = temp_dir(cls)
        cls.cases = materialize_cases(cls._tmp / "cases")
        cls.bundles = {cid: load_bundle(p, require_complete=True) for cid, p in cls.cases.items()}

    def _fake_runner_factory(self, *, mutate=None, shared_state=None):
        def runner(case_dir, out_dir, **kwargs):
            bundle = load_bundle(case_dir, require_complete=True)
            cid = bundle["case_id"]
            docs = mock_streams(cid, fixture_digest=bundle["fixture_digest"])
            client = "blood" if Path(out_dir).name.startswith("blood-run") else "classicuo"
            doc = docs[client]
            # Promote to real-labelled stream with plausible metadata.
            doc["label"] = "real"
            doc["metadata"]["label"] = "real"
            doc["metadata"]["source_revision"] = "blood-rev" if client == "blood" else "cuo-rev"
            doc["metadata"]["setup"] = "ok"
            doc["metadata"]["initial_scene"] = {"fixture": bundle["manifest"]["fixture"]}
            doc["metadata"]["initial_pick"] = "player"
            if mutate:
                mutate(client, doc)
            stream = make_stream_from_doc(doc)
            write_stream(Path(out_dir) / "stream", stream)
            return {
                "version": 1,
                "case_id": cid,
                "status": "completed",
                "client": client,
                "stream": str(Path(out_dir) / "stream"),
            }

        return runner

    def test_two_real_fake_streams_can_establish_parity(self):
        out = self._tmp / "parity"
        report = run_case(
            self.cases["drag-threshold"],
            out,
            reference_revision="cuo-rev",
            blood_runner=self._fake_runner_factory(),
            native_runner=self._fake_runner_factory(),
        )
        self.assertEqual(report["status"], "match")
        self.assertTrue(report["parity_established"])
        self.assertEqual(report["equivalence"]["issues"], [])
        self.assertEqual(report["blockers"], [])

    def test_blocked_native_reference_never_parity(self):
        def blocked_native(case_dir, out_dir, **kwargs):
            Path(out_dir).mkdir(parents=True, exist_ok=True)
            payload = {
                "version": 1,
                "case_id": Path(case_dir).name,
                "status": "blocked",
                "client": "classicuo",
                "step": "dotnet --info",
                "command": "dotnet --info",
                "reason": "DOTNET_NOT_FOUND",
                "detail": "dotnet not found on PATH",
            }
            (Path(out_dir) / "native-blocked.json").write_text(json.dumps(payload))
            return payload

        out = self._tmp / "blocked-native"
        report = run_case(
            self.cases["drag-threshold"],
            out,
            blood_runner=self._fake_runner_factory(),
            native_runner=blocked_native,
        )
        self.assertEqual(report["status"], "blocked")
        self.assertFalse(report["parity_established"])
        self.assertTrue(any(b["reason"] == "DOTNET_NOT_FOUND" for b in report["blockers"]))
        self.assertTrue((out / "classicuo-run-00" / "native-blocked.json").is_file())
        html = (out / "report.html").read_text()
        self.assertIn("Blocked", html)

    def test_repeatability_unstable_field_blocks_affected_comparison(self):
        calls = {"blood": 0}

        def unstable_blood(case_dir, out_dir, **kwargs):
            def mutate(client, doc):
                if calls["blood"] == 1:
                    for row in doc["checkpoints"]:
                        if row["checkpoint"] == "released":
                            row["state"]["ui"]["player_bar"]["offset_x"] = 164
            calls["blood"] += 1
            return self._fake_runner_factory(mutate=mutate)(case_dir, out_dir, **kwargs)

        out = self._tmp / "unstable"
        report = run_case(
            self.cases["drag-threshold"],
            out,
            runs=2,
            blood_runner=unstable_blood,
            native_runner=self._fake_runner_factory(),
        )
        self.assertFalse(report["parity_established"])
        self.assertEqual(report["status"], "blocked")
        self.assertFalse(report["repeatability"]["blood"]["repeatable"])
        self.assertTrue(any(f["path"] == "state.ui.player_bar.offset_x" for f in report["unstable_fields"]))
        self.assertTrue(any(b["reason"] == "UNSTABLE_CLIENT_FIELDS" for b in report["blockers"]))

    def test_stale_reference_revision_blocks_even_if_states_match(self):
        out = self._tmp / "stale-ref"
        report = run_case(
            self.cases["drag-threshold"],
            out,
            reference_revision="cuo-rev-OLD",
            blood_runner=self._fake_runner_factory(),
            native_runner=self._fake_runner_factory(),
        )
        self.assertEqual(report["status"], "blocked")
        self.assertFalse(report["parity_established"])
        self.assertTrue(any(b["reason"] == "STALE_REFERENCE" for b in report["blockers"]))

    def test_incomplete_bundle_blocks(self):
        broken = self._tmp / "incomplete-case"
        import shutil

        shutil.copytree(self.cases["drag-threshold"], broken)
        manifest = json.loads((broken / "manifest.json").read_text())
        manifest["complete"] = False
        manifest["incomplete_reason"] = "INCOMPLETE"
        (broken / "manifest.json").write_text(json.dumps(manifest))
        out = self._tmp / "incomplete-report"
        report = run_case(broken, out, blood_runner=self._fake_runner_factory(), native_runner=self._fake_runner_factory())
        self.assertEqual(report["status"], "blocked")
        self.assertFalse(report["parity_established"])
        self.assertEqual(report["blockers"][0]["reason"], "INCOMPLETE_RECORDING")

    def test_native_sdk_launch_and_stream(self):
        root = self._tmp / "fake-root"
        assembly = root / "reference/ClassicUO/bin/Debug/net10.0/cuo.dll"
        assembly.parent.mkdir(parents=True, exist_ok=True)
        assembly.touch()
        out = self._tmp / "native-success"

        def invoke(cmd, **kwargs):
            if "--blooduo-diff" in cmd:
                self.assertEqual(cmd[:2], ["sdk", str(assembly)])
                self.assertEqual(cmd[cmd.index("-uopath") + 1], str(root.resolve()))
                self.assertEqual(cmd[cmd.index("-clientversion") + 1], "7.0.60.0")
                settings = Path(cmd[cmd.index("-settings") + 1])
                self.assertTrue(settings.parent.is_dir())
                self.assertEqual(settings.parent, Path(cmd[cmd.index("-profilespath") + 1]).parent)
                (out / "metadata.json").write_text("{}")
                (out / "observations.jsonl").write_text('{"checkpoint":"start","state":{}}\n')
            return CompletedProcess(cmd, 0, "", "")

        with patch("runner.ROOT", root), patch("runner.subprocess.run", side_effect=invoke):
            result = run_native_case(self.cases["drag-threshold"], out, dotnet="sdk", data_dir=root)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["stream"], str(out))

    def test_native_probe_documents_exact_blocker(self):
        probe = probe_native()
        if not probe.get("available"):
            self.assertIn(probe["reason"], ("DOTNET_NOT_FOUND", "DOTNET_PROBE_FAILED"))
            self.assertEqual(probe["command"], "dotnet --info")
            self.assertTrue(probe["step"])
            out = self._tmp / "probe-blocked"
            result = run_native_case(self.cases["drag-threshold"], out)
            self.assertEqual(result["status"], "blocked")
            self.assertFalse(Path(out / "observations.jsonl").exists())
            saved = json.loads((out / "native-blocked.json").read_text())
            self.assertEqual(saved["step"], probe["step"])
            self.assertEqual(saved["reason"], probe["reason"])
        else:
            self.skipTest("dotnet available; native startup not blocked")


if __name__ == "__main__":
    unittest.main()
