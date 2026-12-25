"""Black-box tests against an actual offline Blood client."""

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[2] / "tools/blooduo"
sys.path.insert(0, str(TOOLS))
from PIL import Image

from client import Client, Error, ROLES, launch, select
from commands import compare, execute
from fixtures import FIXTURES, LAYOUT, fixture, gump
from protocol import allowed
from tape import dispatch


class Playtest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.session = launch({})["session"]

    @classmethod
    def tearDownClass(cls):
        with Client(cls.session) as c:
            c.request("stop")

    def setUp(self):
        self.c = Client(self.session)
        self.c.__enter__()
        self.addCleanup(self.release)
        self.c.request("reset")

    def release(self):
        if not self.c.lock.closed:
            self.c.__exit__(None, None, None)

    def test_mask_and_crop(self):
        c = self.c
        sentinel = "secret-for-mask-test"
        execute(c, "fill", {"target": "login.password", "text": sentinel})
        o = c.request(layer="full")
        image = o.pop("_image")
        self.assertNotIn(sentinel, json.dumps(o))
        self.assertNotIn(sentinel, (c.path / "events.json").read_text())
        password = select(o, "login.password")
        self.assertEqual(
            image.getpixel((password["px"], password["py"])), (0, 0, 0, 255)
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "crop.png"
            execute(c, "screenshot", {"target": "login.password", "output": str(path)})
            with Image.open(path) as crop:
                self.assertEqual(crop.size, (password["w"], password["h"]))
                self.assertEqual(
                    crop.getcolors(), [(crop.width * crop.height, (0, 0, 0, 255))]
                )
            self.assertEqual(compare(path, path, Path(tmp) / "diff.png")["changed"], 0)

    def test_credential_artifacts(self):
        from unittest.mock import patch

        c = self.c
        secrets = {
            "BLOODUO_USERNAME": "privateuser24",
            "BLOODUO_PASSWORD": "secretpass24",
        }
        with patch.dict("os.environ", secrets):
            execute(c, "credentials", {})
        result = execute(c, "observe", {"full": True})
        with Image.open(result["image"]) as image:
            for key in ("login.username", "login.password"):
                field = select(result, key)
                self.assertEqual(
                    image.getpixel((field["px"], field["py"])), (0, 0, 0, 255)
                )
        for secret in secrets.values():
            self.assertNotIn(secret, json.dumps(result))
            for path in c.path.iterdir():
                if path.is_file() and path.suffix in (".json", ".log", ".req", ".tmp"):
                    self.assertNotIn(secret.encode(), path.read_bytes(), path.name)

    def test_scoped_selectors_and_revisions(self):
        c = self.c
        before = execute(c, "snapshot", {"full": True})
        fixture(c, "gump")
        compact = execute(c, "snapshot", {"actionable": True})
        self.assertTrue(all(n["actions"] and "owner" in n for n in compact["nodes"]))
        diff = execute(c, "diff", {"revision": before["revision"]})
        self.assertIn("gump.7.34", [n["key"] for n in diff["added"]])
        self.assertIn(select(before, "login.submit")["ref"], diff["removed"])
        field = execute(
            c, "inspect", {"target": {"role": "textbox", "ancestor": "gump.7.34"}}
        )
        self.assertTrue(field["parameters"]["fill"]["text"]["required"])
        self.assertEqual(
            execute(c, "find", {"target": {"ancestor": "other.window"}}), []
        )
        execute(c, "fill", {"target": field["ref"], "text": "needle"})
        updated = execute(
            c, "inspect", {"target": {"text": "needle", "ancestor": {"role": "window"}}}
        )
        self.assertEqual(updated["ref"], field["ref"])
        changes = execute(c, "diff", {"revision": compact["revision"]})
        self.assertIn(field["ref"], [n["ref"] for n in changes["changed"]])
        self.assertEqual(
            execute(c, "diff", {"revision": changes["revision"]})["changed"], []
        )
        with self.assertRaisesRegex(Error, "INVALID_REVISION"):
            execute(c, "diff", {"revision": "../invalid"})
        with self.assertRaisesRegex(Error, "EXPIRED_REVISION"):
            execute(c, "diff", {"revision": "0" * 16})
        cursor = execute(c, "events", {})
        c.request("reset")
        with self.assertRaisesRegex(Error, "STALE_CURSOR"):
            execute(c, "events", {"since": 0, "generation": cursor["generation"]})

    def test_same_window_refresh_rejects_old_refs_in_game_thread(self):
        c = self.c
        before = fixture(c, "gump")
        original = select(before, "gump.7.34")
        child = select(before, "gump.7.34.button.7")
        after = fixture(c, "gump")
        current = select(after, "gump.7.34")
        self.assertEqual(original["id"], current["id"])
        self.assertNotEqual(original["ref"], current["ref"])
        for target in (original["ref"], {"ref": child["ref"]}):
            with self.assertRaisesRegex(Error, "STALE_REF"):
                execute(c, "click", {"target": target})
        # Simulate a refresh between Python selection and native dispatch.
        with self.assertRaisesRegex(Error, "STALE_REF"):
            c.request(
                "activate",
                target=original["id"],
                content_version=original["content_version"],
                generation=before["generation"],
                view_epoch=before["view_epoch"],
                screen=before["screen"],
            )
        self.assertEqual(select(c.request(), "gump.7.34")["ref"], current["ref"])

    def test_screen_return_does_not_revive_refs(self):
        c = self.c
        before = c.request()
        old = select(before, "login.submit")
        fixture(c, "servers")
        execute(c, "click", {"target": "servers.back"})
        after = c.request()
        self.assertEqual(after["generation"], before["generation"])
        self.assertEqual(select(after, "login.submit")["id"], old["id"])
        self.assertNotEqual(after["view_epoch"], before["view_epoch"])
        with self.assertRaisesRegex(Error, "STALE_REF"):
            execute(c, "click", {"target": old["ref"]})
        with self.assertRaisesRegex(Error, "STALE_REF"):
            c.request(
                "click",
                target=old["id"],
                generation=before["generation"],
                view_epoch=before["view_epoch"],
                screen="login",
            )

    def test_condition_failure_diagnostics(self):
        c = self.c
        with self.assertRaisesRegex(Error, "ASSERTION") as missing:
            execute(c, "expect", {"target": "login.submt"})
        self.assertIn("login.submit", missing.exception.data["last"]["similar_keys"])
        with self.assertRaisesRegex(Error, "TIMEOUT") as timeout:
            execute(
                c,
                "wait",
                {
                    "target": "login.password",
                    "is": {"value": "secret-sentinel"},
                    "timeout": 0,
                },
            )
        self.assertNotIn("secret-sentinel", json.dumps(timeout.exception.data))
        with self.assertRaisesRegex(Error, "ASSERTION") as event:
            execute(c, "expect", {"event": "missing"})
        self.assertEqual(event.exception.data["expected"]["event"], "missing")
        self.assertIn("recent_events", event.exception.data["last"])

    def test_focus_type_and_clear(self):
        c = self.c
        password = {"target": "login.password"}
        execute(c, "fill", {**password, "text": "fixture-secret"})
        self.assertTrue(execute(c, "clear", password)["cleared"])
        submit = select(c.request(), "login.submit")
        hover = execute(c, "hover", {"target": submit["ref"]})
        self.assertEqual(hover["hover_owner"], submit["ref"])
        self.assertIn("tooltip", hover)
        field = select(fixture(c, "gump"), "gump.7.34.textbox.22")
        params = {"target": field["ref"]}
        self.assertEqual(execute(c, "focus", params)["keyboard_owner"], field["ref"])
        execute(c, "clear", params)
        execute(c, "type", {"text": "hé世界"})
        self.assertEqual(execute(c, "inspect", params)["value"], "hé世界")
        execute(c, "press", {"key": "Ctrl+A"})
        execute(c, "press", {"key": "Backspace"})
        self.assertEqual(execute(c, "inspect", params)["value"], "")

    def test_held_input_and_button_routing(self):
        c = self.c
        for button in ("right", "left"):
            params = {"target": [30, 30], "button": button}
            execute(c, "mousedown", params)
            self.assertTrue(execute(c, "step", {"count": 2})[button + "_down"])
            self.assertFalse(execute(c, "mouseup", params)[button + "_down"])
        execute(c, "keydown", {"key": "Ctrl+K"})
        self.assertEqual(execute(c, "step", {"count": 2})["keys_down"], 1)
        self.assertEqual(execute(c, "keyup", {"key": "Ctrl+K"})["keys_down"], 0)
        for params, error in [
            ({"target": [True, 10]}, "INVALID_COORDINATES"),
            ({"target": [10, 10], "space": "world"}, "INVALID_COORDINATE_SPACE"),
            ({"target": [10, 10], "button": "wrong"}, "INVALID_BUTTON"),
            ({"target": [640, 10]}, "OUT_OF_BOUNDS"),
        ]:
            with self.assertRaisesRegex(Error, error):
                execute(c, "mousedown", params)
        fixture(c, "gump")
        execute(c, "rightclick", {"target": "gump.7.34.button.7"})
        self.assertFalse(select(c.request(), "gump.7.34", True))

    def test_double_click_does_not_click_through_closed_window(self):
        c = self.c
        fixture(c, "gump")
        with self.assertRaisesRegex(Error, "DOUBLE_CLICK_TARGET_CHANGED") as error:
            execute(c, "dblclick", {"target": "gump.7.34.button.7"})
        self.assertEqual(error.exception.data["clicks_completed"], 1)
        c.request("step")
        replies = [
            e["value"]
            for e in execute(c, "events", {})["events"]
            if e["kind"] == "gump-reply"
        ]
        self.assertEqual(replies, [7])

    def test_screen_refs_and_held_clock(self):
        c = self.c
        o = c.request()
        n = select(o, "login.submit")
        self.assertEqual(c.request(fresh=True)["tick"], o["tick"])
        self.assertEqual(c.request("step", count=4)["tick"], o["tick"] + 4)
        c.request("reset")
        with self.assertRaisesRegex(Error, "STALE_REF"):
            select(c.request(), n["ref"])
        with self.assertRaisesRegex(Error, "STALE_REF"):
            c.request(
                "click", screen="login", generation=o["generation"], target=n["id"]
            )
        with self.assertRaisesRegex(Error, "STEP_LIMIT"):
            c.request("step", count=6001)
        with self.assertRaisesRegex(Error, "OUT_OF_BOUNDS"):
            c.request("click", x=-1, y=0)

    def test_presence_stability_and_typed_assertions(self):
        c = self.c
        hidden = {"target": "servers.back"}
        execute(c, "expect", {**hidden, "presence": "exists"})
        execute(c, "expect", {**hidden, "presence": "hidden"})
        with self.assertRaisesRegex(Error, "ASSERTION") as outcome:
            execute(c, "expect", {**hidden, "presence": "removed"})
        self.assertEqual(outcome.exception.data["last"]["presence"], "hidden")
        execute(c, "expect", {"path": "paused", "equals": True})
        with self.assertRaisesRegex(Error, "ASSERTION"):
            execute(c, "expect", {"path": "paused", "equals": 1})
        button = select(c.request(), "login.submit")
        result = execute(
            c,
            "wait",
            {
                "target": "login.submit",
                "presence": "actionable",
                "is": {"role": "button", "x": button["x"], "name": "Login"},
                "stable_ticks": 3,
            },
        )
        self.assertEqual(result["stable_ticks"], 3)
        self.assertEqual(result["attempts"], 3)
        obs = fixture(c, "gump")
        field = select(obs, "gump.7.34.textbox.22")
        execute(c, "fill", {"target": field["ref"], "text": "updated"})
        execute(
            c,
            "expect",
            {
                "target": field["ref"],
                "presence": "mismatch",
                "is": {"value": field["value"]},
            },
        )
        execute(
            c,
            "expect",
            {"target": field["ref"], "is": {"value": "updated", "focused": True}},
        )
        execute(c, "click", {"target": "gump.7.34.button.7"})
        execute(c, "expect", {"target": field["ref"], "presence": "removed"})
        with self.assertRaisesRegex(Error, "ASSERTION"):
            execute(
                c,
                "expect",
                {
                    "target": field["ref"],
                    "presence": "mismatch",
                    "is": {"value": "updated"},
                },
            )
        with self.assertRaisesRegex(Error, "INVALID_CONDITION"):
            execute(c, "wait", {"target": "unknown", "presence": "any"})

    def test_gump_and_event_cursor(self):
        c = self.c
        obs = fixture(c, "gump")
        ref = select(obs, "gump.7.34.button.7")["ref"]
        self.assertEqual(obs["player"]["x"], 1000)
        execute(c, "click", {"target": ref})
        c.request("step")
        events = execute(c, "events", {"since": obs["event_count"]})
        self.assertTrue(
            any(e["kind"] == "gump-reply" and e["value"] == 7 for e in events["events"])
        )
        with self.assertRaisesRegex(Error, "STALE_REF"):
            execute(c, "click", {"target": ref})
        self.assertEqual(
            execute(c, "events", {"since": events["cursor"]})["events"], []
        )

    def test_virtual_time_and_replay(self):
        from scenario import run

        c = self.c
        dispatch(c, "record", {"fixture": "gump"})
        start = dispatch(c, "fingerprint", {})
        for value, expected in [(0, 0), (1, 1), (16, 1), (17, 2), (50, 4)]:
            result = dispatch(c, "advance", {"ms": value})
            self.assertEqual(result["ticks"], expected)
            self.assertEqual(result["elapsed_ms"], expected * 16)
        ref = select(c.request(), "gump.7.34.checkbox.21")["ref"]
        dispatch(c, "click", {"target": {"ref": ref}})
        end = dispatch(c, "fingerprint", {})
        checkpoint = dispatch(c, "checkpoint", {"name": "clock"})
        file = Path(checkpoint["scenario"])
        tape = json.loads(file.read_text())
        self.assertEqual(tape["steps"][0]["start_tick"], start["tick"])
        self.assertEqual(tape["steps"][1]["order"], 1)
        self.assertEqual(tape["steps"][2]["order"], 0)
        self.assertEqual(tape["steps"][-1]["params"]["target"], "gump.7.34.checkbox.21")
        self.assertEqual(tape["final"], end["state"])
        dispatch(c, "restore", {"name": "clock"})
        self.assertEqual(dispatch(c, "fingerprint", {}), end)
        dispatch(c, "reset", {})
        self.assertTrue(run(file)["passed"])
        tape["steps"][-1]["method"] = "hover"
        file.write_text(json.dumps(tape))
        with self.assertRaisesRegex(Error, "SCENARIO_FAILED") as failure:
            run(file)
        error = failure.exception.data["error"]
        self.assertEqual(error["code"], "DIVERGED")
        self.assertEqual(error["index"], 5)
        self.assertIn("ui", error["changed"])
        for invalid in (-1, True, 0.1, 96001):
            with self.assertRaises(Error):
                execute(c, "advance", {"ms": invalid})

    def test_checkpoint_and_fresh_generation(self):
        c = self.c
        dispatch(c, "record", {"fixture": "gump"})
        dispatch(c, "click", {"target": "gump.7.34.checkbox.21"})
        dispatch(c, "checkpoint", {"name": "test"})
        dispatch(c, "click", {"target": "gump.7.34.button.7"})
        dispatch(c, "restore", {"name": "test"})
        self.assertFalse(select(c.request(), "gump.7.34.checkbox.21")["checked"])
        dispatch(c, "reset", {})

    def test_jsonl_and_mcp(self):
        self.release()

        def request(mode, payload):
            output = subprocess.run(
                [TOOLS / "blooduo", "--session", self.session, mode],
                input=json.dumps(payload) + "\n",
                capture_output=True,
                text=True,
                check=True,
            )
            return json.loads(output.stdout)

        r = request("jsonl", {"v": 1, "id": 1, "method": "snapshot"})
        self.assertTrue(r["ok"])
        self.assertEqual(r["result"]["screen"], "login")
        m = request(
            "mcp",
            {
                "jsonrpc": "2.0",
                "id": 9,
                "method": "tools/call",
                "params": {"name": "game_observe", "arguments": {"image": True}},
            },
        )
        self.assertEqual(m["result"]["content"][1]["mimeType"], "image/png")
        with self.assertRaises(Error):
            allowed(
                "batch",
                {
                    "steps": [
                        {"method": "screenshot", "params": {"output": "outside.png"}}
                    ]
                },
            )

    def test_batch_and_controls(self):
        c = self.c
        result = execute(
            c,
            "batch",
            {
                "steps": [
                    {"method": "keydown", "params": {"key": "Ctrl+K"}},
                    {"method": "state", "params": {"path": "keys_down"}},
                    {"method": "release"},
                    {"method": "state", "params": {"path": "keys_down"}},
                ]
            },
        )
        self.assertEqual([result[1], result[3]], [1, 0])
        self.assertEqual(
            execute(c, "inspect", {"target": "login.submit"})["role"], "button"
        )
        with self.assertRaisesRegex(Error, "AMBIGUOUS"):
            select(c.request(), {"role": "checkbox"})
        self.assertIn("issue", execute(c, "audit", {})[0])
        self.assertEqual(
            execute(c, "set", {"target": "login.volume", "value": 35})["scroll"], 35
        )

    def test_slider_scaled_and_endpoints(self):
        c = self.c
        self.addCleanup(c.request, "resize", x=640, y=480)
        for width, height in [(640, 480), (1024, 768), (480, 360)]:
            execute(c, "resize", {"width": width, "height": height})
            for v in (0, 37, 40, 100):
                r = execute(c, "set", {"target": "login.volume", "value": v})
                self.assertEqual(r["requested_value"], v)
                self.assertEqual(r["applied_value"], r["scroll"])
                self.assertLessEqual(abs(r["scroll"] - v), 2 if v in (37, 40) else 0)
        for v in (-1, 101, True, 0.5):
            with self.assertRaisesRegex(Error, "INVALID_SLIDER"):
                execute(c, "set", {"target": "login.volume", "value": v})

    def test_wheel_over_server_text(self):
        c = self.c
        fixture(c, "world")
        layout = "resizepic 0 0 0x0D60 300 200\nhtmlgump 10 10 120 80 0 1 1\nhtmlgump 150 10 120 80 0 1 2\n"
        c.request("feed", packet=list(gump(layout, ["row\n" * 20])))

        def bars():
            return sorted(
                [n for n in c.request()["nodes"] if n["role"] == "scrollbar"],
                key=lambda n: n["x"],
            )

        self.assertEqual([n["scroll"] for n in bars()], [0, 0])
        execute(c, "scroll", {"target": [145, 170], "count": 2})
        self.assertEqual([n["scroll"] for n in bars()], [100, 0])
        execute(c, "scroll", {"target": [290, 170]})
        self.assertEqual([n["scroll"] for n in bars()], [100, 50])
        execute(c, "scroll", {"target": [145, 170], "count": 3, "button": "up"})
        self.assertEqual([n["scroll"] for n in bars()], [0, 50])

    def test_direct_activation_trace(self):
        c = self.c
        dispatch(c, "record", {"fixture": "gump"})
        self.assertIn(
            "activate", select(c.request(), "gump.7.34.checkbox.21")["actions"]
        )
        result = dispatch(c, "activate", {"target": "gump.7.34.checkbox.21"})
        self.assertEqual(result["input_mode"], "direct")
        events = json.loads((c.path / "events.json").read_text())
        self.assertEqual(
            next(e for e in reversed(events) if e["op"] == "activate")["input_mode"],
            "direct",
        )
        tape = json.loads((c.path / "tape.json").read_text())
        self.assertEqual(tape["steps"][-1]["input_mode"], "direct")
        dispatch(c, "reset", {})

    def test_render_layers_and_diff(self):
        c = self.c
        fixture(c, "gump")
        execute(c, "diff", {})
        execute(c, "click", {"target": "gump.7.34.checkbox.21"})
        self.assertTrue(execute(c, "diff", {})["changed"])
        hashes = set()
        for layer in ("full", "ui", "world"):
            res = execute(
                c,
                "screenshot",
                {
                    "layer": layer,
                    "cursor": True,
                    "region": [120, 140, 300, 200],
                    "scale": 0.5,
                },
            )
            self.assertEqual(res["size"], (150, 100))
            hashes.add(res["sha256"])
        self.assertEqual(len(hashes), 3)
        self.assertEqual(len(execute(c, "pixel", {"x": 5, "y": 5})["rgba"]), 4)

    def test_conditional_raw_and_clipped_transform(self):
        c = self.c
        options = {"region": [-10, 60, 130, 80], "scale": 0.5, "raw": True}
        first = execute(c, "screenshot", options)
        self.assertEqual(first["origin"], (0, 60))
        self.assertEqual(first["viewport"], (640, 480))
        self.assertEqual(first["scale"], (0.5, 0.5))
        self.assertEqual(first["format"], "RGBA8")
        self.assertEqual(first["stride"], 240)
        self.assertEqual(Path(first["image"]).stat().st_size, 240 * 40)
        repeat = execute(c, "screenshot", {**options, "if_changed": first["sha256"]})
        self.assertTrue(repeat["unchanged"])
        self.assertNotIn("image", repeat)
        with self.assertRaisesRegex(Error, "INVALID_CROP"):
            execute(c, "screenshot", {"region": [800, 0, 12, 12]})
        with tempfile.TemporaryDirectory() as tmp:
            a, b, diff = [Path(tmp) / f"{k}.png" for k in ("a", "b", "diff")]
            image = Image.new("RGBA", (2, 2))
            image.save(a)
            image.putpixel((0, 1), (0, 0, 0, 255))
            image.save(b)
            result = compare(a, b, diff)
            self.assertEqual(result["changed"], 1)
            self.assertEqual(result["bounds"], (0, 1, 1, 2))
            self.assertTrue(diff.exists())

    def test_equipped_container_and_query_pages(self):
        c = self.c
        o = fixture(c, "container")
        player = o["player"]
        self.assertEqual(
            [
                player[k]
                for k in (
                    "x",
                    "y",
                    "hits",
                    "max_hits",
                    "hits_percentage",
                    "mana",
                    "max_mana",
                    "stamina",
                    "max_stamina",
                )
            ],
            [1000, 1000, 90, 120, 75, 30, 60, 50, 80],
        )
        self.assertIn("direction", player)
        pack = execute(c, "inventory", {})[0]
        self.assertEqual((pack["serial"], pack["layer"]), (0x40000002, 21))
        item = execute(c, "inventory", {"container": pack["serial"]})[0]
        self.assertEqual(pack["children"], [item])
        self.assertEqual((item["amount"], item["properties"]["revision"]), (5, 7))
        page = execute(c, "world", {"kind": "item", "limit": 1})
        self.assertEqual((page["total"], page["next"]), (2, 1))
        second = execute(
            c, "world", {"kind": "item", "offset": page["next"], "limit": 1}
        )
        self.assertIsNone(second["next"])
        self.assertEqual(second["entities"][0]["serial"], item["serial"])
        self.assertNotIn("screen", second["entities"][0])
        self.assertEqual(
            execute(c, "world", {"container": pack["serial"], "graphic": 0x0EED}),
            second["entities"],
        )
        self.assertEqual(
            [e["serial"] for e in execute(c, "world", {"range": 1})], [player["serial"]]
        )
        with self.assertRaisesRegex(Error, "INVALID_FILTER"):
            execute(c, "world", {"limit": 513})
        with self.assertRaisesRegex(Error, "NOT_VISIBLE"):
            execute(c, "click", {"target": {"entity": item["serial"]}})

    def test_move_and_drop(self):
        c = self.c
        fixture(c, "container")
        windows = {w["key"]: w for w in execute(c, "gumps", {})}
        self.assertIn("topbar", windows)
        window = windows["container.1073741826"]
        self.assertEqual((window["key"], window["active"]), ("container.1073741826", 1))
        moved = execute(c, "move", {"target": window["ref"], "to": [100, 90]})["window"]
        self.assertEqual((moved["x"], moved["y"]), (100, 90))
        item = select(c.request(), {"role": "item", "ancestor": window["key"]})
        self.assertIn("drag", item["actions"])
        res = execute(c, "drag", {"target": item["ref"], "to": [160, 150]})
        self.assertEqual(res["held_item"]["serial"], 0x40000010)
        self.assertEqual(res["drop_target"]["serial"], window["serial"])
        self.assertEqual((res["drop_target"]["x"], res["drop_target"]["y"]), (60, 60))
        c.request("step")
        self.assertIsNone(c.request()["held_item"])
        events = execute(c, "events", {})["events"]
        self.assertEqual(
            [
                e["value"]
                for e in events
                if e["kind"] == "outgoing" and e["value"] in (7, 8)
            ],
            [7, 8],
        )

    def test_invalid_drag_and_cancel(self):
        c = self.c
        fixture(c, "container")
        item = "container.1073741826.item.1073741840"
        state = c.request()
        before = state["tick"]
        # The installed item art determines the actionable pickup point.
        source = select(state, item)
        for point, error in (
            ([660, 20], "OUT_OF_BOUNDS"),
            ([source["px"] + 1, source["py"] + 1], "DRAG_TOO_SHORT"),
        ):
            with self.assertRaisesRegex(Error, error):
                execute(c, "drag", {"target": item, "to": point})
        self.assertEqual(before, c.request()["tick"])
        execute(c, "mousedown", {"target": item})
        execute(c, "hover", {"target": [100, 100]})
        held = execute(c, "state", {})
        self.assertEqual(held["held_item"]["container"], 0x40000002)
        self.assertEqual(held["drop_target"]["serial"], 0x40000002)
        execute(c, "release", {})
        c.request("step")
        state = execute(c, "state", {})
        self.assertFalse(state["left_down"])
        self.assertIsNotNone(state["held_item"])
        self.assertNotIn(
            8,
            [
                e["value"]
                for e in execute(c, "events", {})["events"]
                if e["kind"] == "outgoing"
            ],
        )
        c.request("reset")
        self.assertIsNone(c.request()["held_item"])

    def test_window_names_and_editability(self):
        c = self.c
        for name, key in (
            ("login", "login.window"),
            ("servers", "servers.window"),
            ("characters", "characters.window"),
        ):
            c.request("reset")
            o = fixture(c, name)
            window = select(o, key)
            self.assertEqual(window["role"], "window")
            self.assertFalse(window["editable"])
            self.assertNotIn("fill", window["actions"])
            if name == "login":
                self.assertEqual(
                    select(o, "login.password.frame")["name"], "Password background"
                )
            elif name == "characters":
                self.assertEqual(
                    select(o, "character.0.frame")["name"], "Character row background"
                )
        c.request("reset")
        o = fixture(c, "paperdoll")
        self.assertEqual(select(o, "paperdoll.slot.helmet")["name"], "Helmet slot")
        self.assertEqual(select(o, "paperdoll.party")["name"], "Party manifest")
        self.assertEqual(select(o, "paperdoll.profile")["name"], "Character profile")

    def test_server_labels_and_stable_keys(self):
        c = self.c
        o = fixture(c, "gump")
        self.assertEqual(select(o, "gump.7.34.button.7")["name"], "Submit")
        field = select(o, "Message")
        self.assertEqual(field["role"], "textbox")
        self.assertEqual(field["name_source"], "label")
        self.assertEqual(field["value"], "Hello")
        execute(c, "fill", {"target": "Message", "text": "changed"})
        self.assertEqual(select(c.request(), "Message")["value"], "changed")
        execute(c, "click", {"target": "Enabled"})
        self.assertFalse(select(c.request(), "gump.7.34.checkbox.21")["checked"])
        layout = (
            "resizepic 0 0 0x0D60 300 200\n"
            "button 10 20 0x0FA5 0x0FA6 1 0 5\ntext 44 20 0 0\n"
            "button 10 60 0x0FA5 0x0FA6 1 0 5\ntext 44 60 0 1\n"
        )
        before = c.request("feed", packet=list(gump(layout, ["First", "Second"])))
        keys = [select(before, title)["key"] for title in ("First", "Second")]
        self.assertNotEqual(*keys)
        with self.assertRaisesRegex(Error, "AMBIGUOUS"):
            select(before, "gump.7.34.button.5")
        execute(c, "move", {"target": "gump.7.34", "to": [44, 32]})
        self.assertEqual(
            [select(c.request(), key)["name"] for key in keys], ["First", "Second"]
        )
        refreshed = c.request("feed", packet=list(gump(layout, ["One", "Two"])))
        self.assertEqual(
            [select(refreshed, key)["name"] for key in keys], ["One", "Two"]
        )

    def test_ambiguous_server_labels_remain_unnamed(self):
        c = self.c
        fixture(c, "world")
        data = gump(
            "resizepic 0 0 0x0D60 300 200\nbutton 60 20 0x0FA5 0x0FA6 1 0 5\n"
            "text 20 20 0 0\ntext 94 20 0 1\n",
            ["Left", "Right"],
        )
        o = c.request("feed", packet=list(data))
        self.assertTrue(select(o, "gump.7.34.button.5")["name_fallback"])
        self.assertIn("missing name", [r["issue"] for r in execute(c, "audit", {})])

    def test_control_role_coverage(self):
        types = (TOOLS.parents[1] / "blood/packages/ui/types.blood").read_text()
        body = types.split("pub enum ControlKind {", 1)[1].split("}", 1)[0]
        self.assertEqual(set(re.findall(r"^\s*(\w+)\s*$", body, re.M)), set(ROLES))
        c = self.c
        frame = fixture(c, "tabs")
        tabs = select(frame, {"role": "tab"}, True)
        self.assertEqual(
            [(n["target_page"], n["current"]) for n in tabs], [(1, True), (2, False)]
        )
        for n in tabs:
            self.assertIn("click", n["actions"])
            self.assertEqual(n["legacy_key"], "gump.7.34.button.0")
        compact = execute(c, "snapshot", {})
        self.assertEqual(
            [n["current"] for n in compact["nodes"] if n["role"] == "tab"],
            [True, False],
        )

    def test_gallery_hit_routing_and_replay(self):
        c = self.c
        with self.assertRaisesRegex(Error, "NEED_FRESH_WORLD"):
            c.request("gallery")
        dispatch(c, "record", {"fixture": "gallery"})
        for key in ("gallery.clickablecolorbox", "gallery.combobox"):
            node = select(c.request(), key)
            self.assertTrue(node["via_child"] and node["actionable"])
            self.assertIn(node["hit"], node["children"])
        flag = select(c.request(), "gallery.scrollflag")
        self.assertLess(flag["py"], flag["y"] + 16)
        dispatch(c, "scroll", {"target": flag["key"]})
        after = select(c.request(), flag["key"])
        self.assertGreater(after["py"], flag["py"])
        dispatch(c, "click", {"target": "gallery.combobox"})
        option = select(c.request(), "gallery.combobox.option.1")
        self.assertEqual(option["name"], "Equipment")
        dispatch(c, "checkpoint", {"name": "menu"})
        dispatch(c, "click", {"target": option["ref"]})
        self.assertEqual(select(c.request(), "gallery.combobox")["selected"], 1)
        dispatch(c, "restore", {"name": "menu"})
        self.assertTrue(select(c.request(), "gallery.combobox.option.0")["current"])
        dispatch(c, "reset", {})

    def test_fixture_audit_is_isolated(self):
        from fixture_audit import run
        from commands import audit

        c = self.c
        before = execute(c, "fingerprint", {})
        report = run()
        self.assertEqual(set(report["fixtures"]), set(FIXTURES))
        self.assertEqual(set(report["kinds"]), set(ROLES))
        self.assertEqual(report["unseen"], [])
        self.assertTrue(all(row["nodes"] > 0 for row in report["kinds"].values()))
        self.assertEqual(report["fixtures"]["tabs"]["roles"]["tab"], 2)
        for issue in ("unmapped kind", "missing name", "missing key", "duplicate key"):
            self.assertNotIn(issue, report["issues"])
        self.assertEqual(before, execute(c, "fingerprint", {}))
        obs = c.request()
        submit = select(obs, "login.submit")
        submit["actions"].remove("click")
        missing = [
            r
            for r in audit(obs)
            if r["issue"] == "unsupported actions" and r["ref"] == submit["ref"]
        ]
        self.assertEqual(missing[0]["missing_actions"], ["click"])

    def test_gump_handles(self):
        c = self.c
        for name, key in (("gump", "gump.7.34"), ("paperdoll", "paperdoll")):
            c.request("reset")
            fixture(c, name)
            w, = [row for row in execute(c, "gumps", {}) if row["key"] == key]
            if name == "gump":
                self.assertTrue(w["server"])
                self.assertEqual((w["serial"], w["local"]), (7, 34))
            execute(c, "move", {"target": key, "to": [75, 55]})
            moved, = [row for row in execute(c, "gumps", {}) if row["key"] == key]
            self.assertEqual((moved["x"], moved["y"]), (75, 55))

    def test_world_drag_and_target_health_bar(self):
        c = self.c
        fixture(c, "world")
        c.request(layer="full")
        start, end = [320, 202], [485, 220]
        hit = c.request("pick", x=start[0], y=start[1])["pick"]
        self.assertEqual(hit["serial"], 0x11223344)
        execute(c, "mousedown", {"target": start})
        execute(c, "hover", {"target": end})
        execute(c, "mouseup", {"target": end})
        bars = [
            n for n in c.request()["nodes"]
            if n["role"] == "window" and n["gump_type"] == "HealthBar"
        ]
        self.assertEqual(len(bars), 1)
        bar = bars[0]
        for axis, dim, coord in zip(("x", "y"), ("w", "h"), end):
            self.assertTrue(bar[axis] <= coord < bar[axis] + bar[dim])
        cursor = bytes.fromhex("6c 00 12345678 00").ljust(19, bytes(1))
        c.request("feed", packet=list(cursor))
        execute(c, "click", {"target": end})
        result = c.request("step")
        self.assertIsNone(result["target_cursor"])
        self.assertEqual(result["last_packet"], 0x6C)

    def test_world_and_diagnostics(self):
        c = self.c
        fixture(c, "world")
        self.assertEqual(
            execute(c, "pick", {"x": 320, "y": 202})["world"]["serial"], 0x11223344
        )
        execute(c, "dblclick", {"target": {"entity": 0x11223344}})
        execute(c, "step", {})
        self.assertEqual(c.request()["last_packet"], 6)
        self.assertIn("cache_entries", execute(c, "perf", {}))
        self.assertTrue(execute(c, "logs", {}))
        from inspector import report

        page = Path(report(c)["path"]).read_text()
        self.assertIn("data:image/png;base64,", page)
        self.assertNotIn("REPORT_DATA", page)

    def test_one_pixel_target_and_blocker(self):
        c = self.c
        fixture(c, "world")
        # The buttons overlap and only one column is inside the viewport.
        data = gump(LAYOUT + "button 10 20 0x0FA5 0x0FA6 1 0 8\n", ["", "Hello"], x=629)
        c.request("feed", packet=list(data))
        behind = execute(c, "why", {"target": "gump.7.34.button.7"})
        front = execute(c, "inspect", {"target": "gump.7.34.button.8"})
        self.assertEqual(behind["layout"]["point"], None)
        self.assertEqual(behind["layout"]["blockers"][0]["kind"], "sibling")
        self.assertEqual(behind["layout"]["hit_ref"], front["ref"])
        self.assertLess(behind["order"], front["order"])
        self.assertEqual(front["layout"]["clip_chain"][0]["by"], "viewport")
        self.assertEqual(front["layout"]["ancestry"][-2]["key"], "gump.7.34")
        self.assertEqual(front["layout"]["ancestry"][-1]["local"][:2], [10, 20])
        self.assertEqual(front["layout"]["ancestry"][-1]["layer"], "default")
        self.assertEqual(front["px"], 639)
        self.assertEqual(front["clip"][2], 640)
        self.assertEqual(
            execute(c, "screenshot", {"target": front["ref"]})["size"][0], 1
        )
        with self.assertRaisesRegex(Error, "NOT_ACTIONABLE") as blocked:
            execute(c, "click", {"target": behind["ref"]})
        self.assertEqual(blocked.exception.data["blockers"][0]["ref"], front["ref"])
        with self.assertRaisesRegex(Error, "TIMEOUT") as timeout:
            execute(
                c,
                "wait",
                {
                    "target": behind["ref"],
                    "presence": "actionable",
                    "timeout": 0,
                    "path": "player.x",
                    "equals": 1001,
                },
            )
        info = timeout.exception.data
        self.assertEqual(info["expected"]["equals"], 1001)
        self.assertEqual(info["last"]["value"], 1000)
        self.assertEqual(
            info["last"]["candidates"][0]["blockers"][0]["ref"], front["ref"]
        )
        execute(c, "click", {"target": front["ref"]})
        c.request("step")
        self.assertTrue(
            any(
                e["kind"] == "gump-reply" and e["value"] == 8
                for e in execute(c, "events", {})["events"]
            )
        )

    def test_fractional_canvas_and_scoped_refs(self):
        c = self.c
        c.request("resize", x=853, y=511)
        self.addCleanup(c.request, "resize", x=640, y=480)
        submit = execute(c, "inspect", {"target": "login.submit"})
        self.assertRegex(submit["ref"], r"^@e[0-9]+-[0-9a-f]{10}$")
        self.assertEqual(submit["layout"]["scale"], [681 / 640, 511 / 480])
        self.assertEqual(submit["layout"]["origin"], [86, 0])
        x, y = submit["layout"]["point"]
        self.assertEqual(
            execute(c, "pick", {"x": x, "y": y})["ui"]["ref"], submit["ref"]
        )
        execute(c, "hover", {"target": submit["ref"]})
        self.assertTrue(execute(c, "inspect", {"target": submit["ref"]})["hovered"])
        execute(c, "focus", {"target": "login.username"})
        self.assertTrue(execute(c, "inspect", {"target": "login.username"})["focused"])
        other = launch({})["session"]
        with Client(other) as second:
            try:
                with self.assertRaisesRegex(Error, "STALE_REF"):
                    execute(second, "click", {"target": submit["ref"]})
            finally:
                second.request("stop")

    def test_geometry_audit(self):
        from commands import audit

        node = select(self.c.request(), "login.submit")
        node.update(alpha=0, x=-600, local_w=0)
        issues = list(
            audit({"nodes": [node], "width": 640, "height": 480, "read_only": False})
        )
        self.assertEqual(
            {row["issue"] for row in issues},
            {"transparent", "empty bounds", "off screen"},
        )

    def test_resize_and_letterbox(self):
        c = self.c
        c.request("resize", x=1280, y=720)
        with self.assertRaisesRegex(Error, "LETTERBOX"):
            c.request("click", x=10, y=300)
        o = c.request()
        self.assertGreaterEqual(select(o, "login.username")["x"], 160)
        c.request("resize", x=640, y=480)


if __name__ == "__main__":
    unittest.main()
