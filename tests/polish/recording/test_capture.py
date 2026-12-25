import json
import math
import statistics
import time
import unittest
from pathlib import Path

from support import (
    EXAMPLES,
    copy_bundle,
    scan_tree,
    temp_dir,
)

from schema import RecordingError, validate_bundle_files
from recorder import Recorder, default_compatibility, safe_code
from replay import run_bundle
from transport import launch_offline
import client as blooduo_client
from commands import execute as execute_command


class InjectingClient:
    """Delegates real client requests while injecting fake secrets into excluded fields."""

    def __init__(self, real, secrets, fail_drain_once=False):
        self.real = real
        self.secrets = secrets
        self.fail_drain_once = fail_drain_once
        self.injected = 0

    def request(self, op="observe", **params):
        resp = self.real.request(op, **params)
        if isinstance(resp, dict):
            self._inject(resp)
            if self.fail_drain_once and op == "record_drain":
                self.fail_drain_once = False
                resp["error"] = " ".join(self.secrets)
        return resp

    def _inject(self, obs):
        s = self.secrets
        play = obs.get("player")
        if isinstance(play, dict):
            play["name"] = s["player_name"]
            play["account"] = s["account"]
        for ent in obs.get("entities") or []:
            if isinstance(ent, dict):
                ent["name"] = s["entity_name"]
                ent["properties"] = {"name": s["properties"], "data": s["journal"]}
        for node in obs.get("nodes") or []:
            if isinstance(node, dict):
                node["name"] = s["node_name"]
                node["value"] = s["text"]
                node["tooltip"] = s["tooltip"]
                node["source"] = f"blood/packages/{s['path']}.blood"
        if "journal" in obs and isinstance(obs["journal"], list):
            obs["journal"] = [s["journal"]]
        if "packet_log_path" in obs:
            obs["packet_log_path"] = f"/Users/private/{s['path']}"
        if isinstance(obs.get("tooltip"), dict):
            obs["tooltip"]["text"] = s["tooltip"]
        self.injected += 1


class CaptureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.info = launch_offline({"width": 640, "height": 480, "timeout": 60})
        cls.c = blooduo_client.Client(cls.info["session"])
        cls.c.__enter__()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.c.request("stop", tree=False, deadline=2)
        except Exception:
            pass
        try:
            cls.c.__exit__(None, None, None)
        except Exception:
            pass
        child = blooduo_client.CHILDREN.pop(cls.info["session"], None)
        if child is not None and child.poll() is None:
            try:
                child.terminate()
                child.wait(timeout=2)
            except Exception:
                pass

    def setUp(self):
        self.c.request("reset", tree=False, events=False)

    def test_recording_disabled_produces_no_files(self):
        root = temp_dir(self)
        out = root / "disabled"
        rec = Recorder("world")
        self.assertFalse(rec.enabled)
        self.assertFalse(rec.started)
        self.assertIsNone(rec.stop(None, out, case_id="disabled"))
        self.assertFalse(out.exists())
        self.assertEqual(list(root.rglob("*")), [])

    def test_real_recorder_capture_bootstrap_and_restore_pass(self):
        execute_command(self.c, "fixture", {"name": "world"})
        obs = self.c.request(entities=True, tree=True)
        rec = Recorder("world", width=640, height=480, max_rows=200)
        rec.start(self.c, compatibility=default_compatibility(obs, scale=1, zoom=1))
        rec.queue_input(self.c, "pointer_down", 320, 202, "left")
        rec.step(self.c)
        rec.queue_input(self.c, "pointer_move", 485, 220)
        rec.step(self.c)
        rec.queue_input(self.c, "pointer_up", 485, 220, "left")
        rec.step(self.c)
        rec.checkpoint(self.c, "released")
        checks = [
            {"version": 1, "checkpoint": "start", "check": "pick_player", "op": "pick", "x": 320, "y": 202, "expected": "player"},
            {"version": 1, "checkpoint": "released", "check": "player_bar_count", "path": "ui.health_bar_count", "expected": 1},
            {"version": 1, "checkpoint": "released", "check": "held_item", "path": "input.held_item", "expected": None},
            {"version": 1, "checkpoint": "released", "check": "pickup_requests", "op": "action_count", "action": "pick_up", "expected": 0},
            {"version": 1, "checkpoint": "released", "check": "outgoing_actions", "op": "actions"},
        ]
        root = temp_dir(self)
        bundle = rec.stop(self.c, root / "bundle", case_id="captured-drag", checks=checks)
        loaded = validate_bundle_files(bundle, require_complete=True)
        self.assertEqual(loaded.manifest["source"], "captured")
        self.assertEqual(loaded.manifest["fixture"], "world")
        self.assertTrue((bundle / "bootstrap.json").is_file())
        self.assertTrue(loaded.bootstrap is not None)
        self.assertTrue((bundle / "expected/actions.jsonl").is_file())
        timeline = loaded.timeline
        self.assertTrue(any(row["kind"] == "server_event" for row in timeline) is False)
        self.assertFalse(any("action" in row for row in timeline))
        compat = loaded.manifest["compatibility"]
        self.assertIn("assets", compat)
        self.assertIn("build_revision", compat)
        self.assertIn("settings", compat)
        self.assertGreater(loaded.manifest["recording"]["queue_high_water"], 0)
        report = run_bundle(bundle, root / "report")
        self.assertEqual(report.status, "pass", report.summary)
        self.assertEqual(report.exit_code, 0)
        # The restore path verifies bootstrap before injecting input and writes evidence.
        self.assertTrue((root / "report/evidence/start/observation.json").is_file())
        self.assertTrue((root / "report/evidence/released/observation.json").is_file())
        self.assertEqual(report.checkpoints[-1]["state"]["ui"]["health_bar_count"], 1)
        self.assertEqual(
            [row["action"] for row in report.checkpoints[-1]["actions"]],
            ["close_status", "status_request"],
        )

    def test_recorder_captures_typed_server_events(self):
        execute_command(self.c, "fixture", {"name": "world"})
        obs = self.c.request(entities=True, tree=True)
        rec = Recorder("world", max_rows=200)
        rec.start(self.c, compatibility=default_compatibility(obs, scale=1, zoom=1))
        rec.queue_event(self.c, {"event": "health", "entity": "player", "max_hits": 100, "hits": 42})
        rec.step(self.c)
        rec.checkpoint(self.c, "after_health")
        rec.queue_event(self.c, {"event": "target_request", "state": 0, "cursor_id": 0x12345678, "target_type": 0})
        rec.queue_input(self.c, "pointer_down", 320, 202, "left")
        rec.queue_input(self.c, "pointer_up", 320, 202, "left")
        rec.step(self.c)
        rec.checkpoint(self.c, "targeted")
        rec.queue_event(self.c, {"event": "movement", "entity": "player", "x": 1004, "y": 1000, "z": 0, "direction": 2})
        rec.step(self.c)
        rec.checkpoint(self.c, "corrected")
        root = temp_dir(self)
        checks = [
            {"version": 1, "checkpoint": "after_health", "check": "hits", "path": "player.hits", "expected": 42},
            {"version": 1, "checkpoint": "targeted", "check": "target_cleared", "path": "input.targeting", "expected": False},
            {"version": 1, "checkpoint": "corrected", "check": "x", "path": "player.x", "expected": 1004},
            {"version": 1, "checkpoint": "corrected", "check": "outgoing_actions", "op": "actions"},
        ]
        bundle = rec.stop(self.c, root / "bundle", case_id="captured-types", checks=checks)
        loaded = validate_bundle_files(bundle, require_complete=True)
        observed = loaded.manifest["event_coverage"]["observed"]
        self.assertEqual(observed.get("health"), 1)
        self.assertEqual(observed.get("target_request"), 1)
        self.assertEqual(observed.get("movement"), 1)
        events = [row["event"] for row in loaded.timeline if row["kind"] == "server_event"]
        self.assertEqual(events, ["health", "target_request", "movement"])
        self.assertEqual(
            [row["action"] for row in loaded.actions], ["target_object"]
        )

    def test_privacy_fake_secrets_never_enter_output_metadata_errors_or_logs(self):
        secrets = {
            "player_name": "FAKESECRET_PLAYER_NAME_f0a1",
            "entity_name": "FAKESECRET_ENTITY_NAME_b2c3",
            "node_name": "FAKESECRET_NODE_NAME_c4d5",
            "text": "FAKESECRET_GUMP_TEXT_d6e7",
            "tooltip": "FAKESECRET_TOOLTIP_e8f9",
            "journal": "FAKESECRET_CHAT_1a2b",
            "path": "FAKESECRET_FILE_PATH_3c4d",
            "account": "FAKESECRET_ACCOUNT_5e6f",
            "properties": "FAKESECRET_PROPERTIES_7a8b",
            "gump_entry": "FAKESECRET_TYPED_TEXT_9c0d",
            "error": "FAKESECRET_ERROR_PAYLOAD_abcd",
        }
        execute_command(self.c, "fixture", {"name": "gump"})
        execute_command(
            self.c,
            "fill",
            {"target": "gump.7.34.textbox.22", "text": secrets["gump_entry"]},
        )
        obs = self.c.request(entities=True, tree=True)
        wrapper = InjectingClient(self.c, secrets, fail_drain_once=True)
        rec = Recorder("gump", max_rows=100)
        rec.start(wrapper, compatibility=default_compatibility(obs, scale=1, zoom=1))
        rec.queue_input(wrapper, "pointer_move", 200, 180)
        rec.step(wrapper)
        rec.checkpoint(wrapper, "after")
        root = temp_dir(self)
        bundle = rec.stop(
            wrapper,
            root / "bundle",
            case_id="privacy-check",
            checks=[{"version": 1, "checkpoint": "after", "check": "node_count", "path": "ui.node_count", "expected": 0}],
        )
        loaded = validate_bundle_files(bundle, require_complete=False)
        self.assertFalse(loaded.manifest["complete"])
        self.assertEqual(loaded.manifest["incomplete_reason"], "UNKNOWN_ERROR")
        self.assertGreater(wrapper.injected, 0)
        # Error code is sanitized, never the secret-bearing error string.
        self.assertEqual(safe_code(secrets["error"]), "UNKNOWN_ERROR")
        # Replay is blocked before any launch; its metadata/results cannot leak either.
        result = run_bundle(bundle, root / "report")
        self.assertEqual(result.status, "blocked")
        self.assertNotEqual(result.exit_code, 0)
        needles = list(secrets.values())
        hits = scan_tree(root, needles)
        self.assertEqual(hits, [])
        meta = json.dumps(
            {
                "reason": rec.reason,
                "reason_counts": rec.reason_counts,
                "summary": result.summary,
                "results": result.results,
            }
        )
        for needle in needles:
            self.assertNotIn(needle, meta)

    def test_unsupported_event_and_queue_overflow_and_interrupted_write_prevent_pass(self):
        root = temp_dir(self)
        execute_command(self.c, "fixture", {"name": "world"})
        rec = Recorder("world", max_rows=50)
        rec.start(self.c, compatibility=default_compatibility(self.c.request(tree=False), scale=1, zoom=1))
        # Valid packet id outside the v1 typed-event allowlist.
        self.c.request("queue_packet", tree=False, events=False, packet=[0x73, 0x00])
        rec.step(self.c)
        rec.checkpoint(self.c, "after")
        bundle = rec.stop(self.c, root / "unsupported", case_id="unsupported-event")
        loaded = validate_bundle_files(bundle, require_complete=False)
        self.assertFalse(loaded.manifest["complete"])
        self.assertEqual(loaded.manifest["incomplete_reason"], "UNSUPPORTED_EVENT")
        self.assertGreaterEqual(loaded.manifest["event_coverage"]["unsupported"], 1)
        result = run_bundle(bundle, root / "unsupported-report")
        self.assertEqual(result.status, "blocked")
        self.assertNotEqual(result.exit_code, 0)

        self.c.request("reset", tree=False, events=False)
        execute_command(self.c, "fixture", {"name": "world"})
        rec2 = Recorder("world", max_rows=2)
        rec2.start(self.c, compatibility=default_compatibility(self.c.request(tree=False), scale=1, zoom=1))
        rec2.queue_input(self.c, "pointer_move", 200, 180)
        rec2.step(self.c)
        rec2.checkpoint(self.c, "after")
        bundle2 = rec2.stop(self.c, root / "overflow", case_id="queue-overflow")
        loaded2 = validate_bundle_files(bundle2, require_complete=False)
        self.assertFalse(loaded2.manifest["complete"])
        self.assertEqual(loaded2.manifest["incomplete_reason"], "QUEUE_OVERFLOW")
        result2 = run_bundle(bundle2, root / "overflow-report")
        self.assertEqual(result2.status, "blocked")
        self.assertNotEqual(result2.exit_code, 0)

        self.c.request("reset", tree=False, events=False)
        execute_command(self.c, "fixture", {"name": "world"})
        calls = {"n": 0}

        def failing_writer(path, text):
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError("interrupted")
            Path(path).write_text(text)

        rec3 = Recorder("world", max_rows=50, writer=failing_writer)
        rec3.start(self.c, compatibility=default_compatibility(self.c.request(tree=False), scale=1, zoom=1))
        rec3.queue_input(self.c, "pointer_move", 200, 180)
        rec3.step(self.c)
        rec3.checkpoint(self.c, "after")
        interrupted = root / "interrupted"
        with self.assertRaises(RecordingError) as caught:
            rec3.stop(self.c, interrupted, case_id="interrupted-write")
        self.assertEqual(caught.exception.data["code"], "INTERRUPTED_WRITE")
        manifest = json.loads((interrupted / "manifest.json").read_text())
        self.assertFalse(manifest["complete"])
        self.assertEqual(manifest["incomplete_reason"], "INTERRUPTED_WRITE")
        result3 = run_bundle(interrupted, root / "interrupted-report")
        self.assertEqual(result3.status, "blocked")
        self.assertNotEqual(result3.exit_code, 0)

    def test_frame_time_on_off_and_queue_high_water(self):
        execute_command(self.c, "fixture", {"name": "world"})
        off_times = []
        for _ in range(30):
            start = time.perf_counter()
            resp = self.c.request("step", count=1, tree=False, events=False)
            off_times.append((time.perf_counter() - start) * 1000.0)
            self.assertFalse(resp.get("error"))
        self.c.request("reset", tree=False, events=False)
        execute_command(self.c, "fixture", {"name": "world"})
        obs = self.c.request(entities=True, tree=True)
        rec = Recorder("world", max_rows=200)
        rec.start(self.c, compatibility=default_compatibility(obs, scale=1, zoom=1))
        on_times = []
        for _ in range(30):
            start = time.perf_counter()
            resp = self.c.request("step", count=1, tree=False, events=False)
            on_times.append((time.perf_counter() - start) * 1000.0)
            self.assertFalse(resp.get("error"))
        rec.checkpoint(self.c, "measured")
        root = temp_dir(self)
        bundle = rec.stop(
            self.c,
            root / "perf-bundle",
            case_id="frame-time",
            checks=[{"version": 1, "checkpoint": "measured", "check": "outgoing_actions", "op": "actions"}],
        )
        manifest = json.loads((bundle / "manifest.json").read_text())
        high_water = manifest["recording"]["queue_high_water"]
        self.assertGreater(high_water, 0)
        self.assertLessEqual(high_water, manifest["recording"]["max_rows"])

        def summary(values):
            ordered = sorted(values)
            p95 = ordered[math.ceil(len(ordered) * 0.95) - 1]
            return {
                "samples": len(values),
                "median_ms": round(statistics.median(values), 3),
                "p95_ms": round(p95, 3),
                "max_ms": round(max(values), 3),
            }

        metrics = {
            "recording_off": summary(off_times),
            "recording_on": summary(on_times),
            "queue_high_water": high_water,
            "max_rows": manifest["recording"]["max_rows"],
            "duration_ms": manifest["recording"]["duration_ms"],
        }
        (root / "metrics.json").write_text(json.dumps(metrics, sort_keys=True, indent=2))
        # Keep the smoke test stable; report the measured values in test output.
        print("recording frame metrics:", json.dumps(metrics, sort_keys=True))
        self.assertLess(metrics["recording_on"]["median_ms"], metrics["recording_off"]["median_ms"] * 5 + 5.0)


if __name__ == "__main__":
    unittest.main()
