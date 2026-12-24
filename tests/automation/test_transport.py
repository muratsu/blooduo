"""Transport tests use the same local game process as the normal CLI."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[2] / "tools/blooduo"
sys.path.insert(0, str(TOOLS))

import client
from client import Client, Error, launch
from commands import execute
from fixtures import fixture
from protocol import call


class Discovery(unittest.TestCase):
    def test_prune_only_confirmed_dead_or_closed_manifests(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(client, "HOME", Path(tmp)),
        ):
            paths = []
            for n in range(5):
                path = client.private(Path(tmp) / f"{n:010x}") / "session.json"
                paths.append(path)
                client.atomic(
                    path,
                    dict(
                        session=path.parent.name,
                        pid=os.getpid(),
                        window=False,
                        read_only=False,
                        offline=True,
                    ),
                )
            paths[1].with_name("closed").touch()
            paths[1].with_name("capture.png").touch()
            paths[2].write_text("{")
            paths[3].write_text("null")
            with patch.object(os, "kill", side_effect=[None, ProcessLookupError()]):
                self.assertEqual(
                    [s["session"] for s in client.sessions()], ["0000000000"]
                )
            self.assertEqual(
                [p.exists() for p in paths], [True, False, True, True, False]
            )
            self.assertTrue(paths[1].with_name("capture.png").exists())


class Transport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.session = launch({})["session"]

    @classmethod
    def tearDownClass(cls):
        with Client(cls.session) as c:
            c.request("stop")

    def setUp(self):
        with Client(self.session) as c:
            c.request("reset")

    def test_after_and_partial_batch(self):
        def failure(method, params):
            with self.assertRaises(Error) as ctx:
                call(self.session, method, params)
            return ctx.exception.data

        self.assertEqual(
            failure("step", {"after": {"wait": None}})["phase"], "validate"
        )
        missing = failure("click", {"target": "missing"})
        self.assertEqual((missing["phase"], missing["applied"]), ("resolve", False))
        self.assertTrue(Path(missing["evidence"]).is_file())
        tick = call(self.session, "status", {})["tick"]
        err = failure(
            "step", {"count": 2, "after": {"wait": {"screen": "missing", "timeout": 0}}}
        )
        self.assertEqual((err["phase"], err["applied"]), ("wait", True))
        self.assertEqual(call(self.session, "status", {})["tick"], tick + 2)
        err = failure(
            "batch",
            {
                "steps": [
                    {"method": "step"},
                    {"method": "click", "params": {"target": "missing"}},
                    {"method": "step"},
                ]
            },
        )
        self.assertEqual(err["index"], 1)
        self.assertEqual(err["completed"][0]["tick"], tick + 3)
        self.assertEqual(err["cause"]["code"], "NOT_FOUND")
        self.assertEqual(call(self.session, "status", {})["tick"], tick + 3)
        result = call(
            self.session,
            "step",
            {"after": {"wait": {"screen": "login"}, "image": True}},
        )
        self.assertTrue(Path(result["image"]).is_file())

    def test_private_socket(self):
        with Client(self.session) as c:
            fixture(c, "gump")
            execute(c, "click", {"target": "gump.7.34.button.7"})
            c.request("step")
        with subprocess.Popen(
            [TOOLS / "blooduo", "--session", self.session, "listen"],
            stdout=subprocess.PIPE,
            text=True,
        ) as proc:
            try:
                info = json.loads(proc.stdout.readline())
                path = Path(info["socket"])
                self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                with socket.socket(socket.AF_UNIX) as conn:
                    conn.settimeout(5)
                    conn.connect(str(path))
                    with conn.makefile("rb") as stream:
                        conn.sendall(
                            b'{"v":2,"id":1,"method":"status"}\n'
                            b'{"v":1,"id":2,"method":"capabilities"}\n'
                            b'{"v":1,"id":"evt","method":"events","params":{"follow":true}}\n'
                        )
                        self.assertFalse(json.loads(stream.readline())["ok"])
                        reply = json.loads(stream.readline())
                        self.assertEqual(reply["id"], 2)
                        caps = reply["result"]
                        self.assertEqual(caps["backend"], "software")
                        self.assertEqual(caps["mode"], "headless")
                        self.assertNotIn("credentials", caps["methods"])
                        self.assertEqual(caps["batch_limit"], 100)
                        rows = []
                        while True:
                            reply = json.loads(stream.readline())
                            self.assertEqual((reply["v"], reply["id"]), (1, "evt"))
                            if "event" not in reply:
                                break
                            rows.append(reply["event"])
                        self.assertIn("gump-reply", [row["kind"] for row in rows])
                        self.assertEqual(
                            [r["seq"] for r in rows],
                            list(range(1, reply["result"]["cursor"] + 1)),
                        )
            finally:
                proc.terminate()
                proc.wait(timeout=5)
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
