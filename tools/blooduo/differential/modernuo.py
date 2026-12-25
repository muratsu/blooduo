"""Private loopback-only ModernUO instance used solely while recording."""

import contextlib
import json
import os
import pty
import signal
import socket
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HOME = ROOT / ".local-differential"
SERVER = HOME / "ModernUO"
DIST = SERVER / "Distribution"
PIN = "ad44b97a5866980a979b342c2ddaefdfcaf0e074"
PORT = 25934
SDK = HOME / "dotnet"
CONFIG = DIST / "Configuration/modernuo.json"


def environment():
    return dict(
        os.environ,
        DOTNET_ROOT=str(SDK),
        PATH=f"{SDK}:{os.environ['PATH']}",
        DYLD_FALLBACK_LIBRARY_PATH="/opt/homebrew/lib:/usr/local/lib:/usr/lib",
        DOTNET_CLI_TELEMETRY_OPTOUT="1",
    )


def setup(data):
    HOME.mkdir(mode=0o700, exist_ok=True)
    HOME.chmod(0o700)
    if not SERVER.exists():
        subprocess.run(
            ["git", "clone", "https://github.com/modernuo/ModernUO.git", SERVER],
            check=True,
        )
        subprocess.run(["git", "checkout", "--detach", PIN], cwd=SERVER, check=True)
    if (
        subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=SERVER, text=True
        ).strip()
        != PIN
    ):
        raise RuntimeError("Unexpected ModernUO revision in private checkout")
    subprocess.run(
        [SDK / "dotnet", "build", "Projects/Application", "-c", "Release"],
        cwd=SERVER,
        env=environment(),
        check=True,
    )
    if not CONFIG.exists():
        CONFIG.parent.mkdir(exist_ok=True)
        CONFIG.write_text(
            json.dumps(
                {
                    "assemblyDirectories": [],
                    "dataDirectories": [str(data)],
                    "listeners": [f"127.0.0.1:{PORT}"],
                    "settings": {
                        "pingServer.enabled": "false",
                        "serverListing.address": "127.0.0.1",
                        "serverListing.autoDetect": "false",
                        "serverListing.serverName": "BloodUO Lab",
                        "pathfinding.prebakeMaps": "false",
                        "accountHandler.enableAutoAccountCreation": "true",
                    },
                },
                indent=2,
            )
        )


@contextlib.contextmanager
def running(data):
    config = json.loads(CONFIG.read_text())
    if (
        config["listeners"] != [f"127.0.0.1:{PORT}"]
        or config["settings"]["pingServer.enabled"] != "false"
        or config["settings"]["serverListing.address"] != "127.0.0.1"
        or config["dataDirectories"] != [str(data)]
    ):
        raise RuntimeError("Local lab listener or asset configuration changed")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", PORT))
    master, slave = pty.openpty()
    with (HOME / "server.log").open("wb", buffering=0) as log:
        proc = subprocess.Popen(
            [SDK / "dotnet", "ModernUO.dll"],
            cwd=DIST,
            env=environment(),
            stdin=slave,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        os.close(slave)
        try:
            deadline = time.monotonic() + 90
            sent = set()
            while time.monotonic() < deadline and proc.poll() is None:
                text = (HOME / "server.log").read_text(errors="replace")
                for prompt, answer in [
                    ("Please choose an expansion", b"\n"),
                    ("and enter to toggle", b"\n"),
                    ("create the owner account now", b"n\n"),
                ]:
                    if prompt in text and prompt not in sent:
                        os.write(master, answer)
                        sent.add(prompt)
                if f"Listening: 127.0.0.1:{PORT}" in text:
                    with socket.socket() as sock:
                        if sock.connect_ex(("127.0.0.1", PORT)) == 0:
                            break
                time.sleep(0.2)
            else:
                raise RuntimeError(
                    f"ModernUO startup failed. See {HOME / 'server.log'}"
                )
            yield proc
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGINT)
                try:
                    proc.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait(timeout=10)
            os.close(master)
