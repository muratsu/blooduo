"""Differential testing with a private ModernUO capture and server-free replay."""

import argparse
import hashlib
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from modernuo import HOME, PIN, ROOT, running, setup

TOOLS = ROOT / "tools/blooduo"
sys.path.insert(0, str(TOOLS))
VERSION = "7.0.118.46"
DOTNET = Path.home() / ".dotnet/dotnet"
DLL = ROOT / "bin/Differential/net10.0/cuo.dll"


def classic(data, output, source=None, seconds=0):
    output.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, DOTNET_ROOT=str(DOTNET.parent))
    with (
        tempfile.TemporaryDirectory(dir=HOME) as profile,
        (output / "classic.log").open("w") as log,
    ):
        cmd = [
            DOTNET,
            DLL,
            "-settings",
            Path(profile) / "settings.json",
            "-profilespath",
            Path(profile) / "profiles",
            "-uopath",
            data,
            "-clientversion",
            VERSION,
            "--output",
            output,
        ]
        if source is None:
            password = HOME / "local-password"
            if not password.exists():
                password.write_text(secrets.token_hex(12))
                password.chmod(0o600)
            env["BUO_LAB_PASSWORD"] = password.read_text().strip()
            cmd += ["--local-capture", "--seconds", str(seconds)]
        else:
            cmd += ["--local-replay", source]
        with subprocess.Popen(
            cmd, env=env, stdout=log, stderr=subprocess.STDOUT, cwd=ROOT
        ) as proc:
            try:
                if source is None and not seconds:
                    print(
                        "After entering the world, press Return in this terminal to finish.",
                        flush=True,
                    )
                    import select

                    while proc.poll() is None:
                        if select.select([sys.stdin], [], [], 0.25)[0]:
                            input()
                            (output / "stop").touch()
                            break
                if proc.wait(timeout=185):
                    raise RuntimeError(
                        f"ClassicUO failed. See {output / 'classic.log'}"
                    )
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=10)
    return [
        json.loads(line) for line in (output / "frames.jsonl").read_text().splitlines()
    ]


def blood(data, output, frames):
    import client
    from fixtures import fixture
    from recording.normalize import AliasTable, normalize_action, normalize_ui
    from recording.transport import launch_offline

    class Identities(AliasTable):
        def alias_for(self, serial, **kwargs):
            return self.by_serial.get(
                serial & 0x7FFFFFFF, f"serial-{serial:08x}" if serial else None
            )

    aliases = Identities()
    output.mkdir(parents=True, exist_ok=True)
    info = launch_offline(
        {
            "data_dir": str(data),
            "version": VERSION,
            "width": 640,
            "height": 480,
            "timeout": 300,
        }
    )
    rows = []
    try:
        with (
            client.Client(info["session"]) as c,
            (output / "frames.jsonl").open("w") as log,
        ):

            def send(op, **kw):
                result = c.request(op, **kw)
                if result.get("error"):
                    raise RuntimeError(f"{op}: {result['error']}")
                return result

            obs = fixture(c, "characters")
            send(
                "dblclick",
                target=client.select(obs, "character.0")["id"],
                screen=obs["screen"],
            )
            if send("step")["last_packet"] != 0x5D:
                raise RuntimeError("Blood offline character selection failed")
            tracing = False
            ticks = elapsed = seen = 0
            blob = bytearray()

            def flush():
                if blob:
                    send("queue_packet", packet=list(blob), tree=False, events=False)
                    blob.clear()

            for frame in frames:
                for event in frame["events"]:
                    if "packet" in event:
                        packet = bytes.fromhex(event["packet"])
                        if len(blob) + len(packet) > 65535:
                            flush()
                        blob.extend(packet)
                    elif event["op"] in ("keydown", "keyup"):
                        flush()
                        send(event["op"], key=event["key"], tree=False, events=False)
                    elif event["op"] == "scroll":
                        flush()
                        send(
                            "scroll",
                            x=event["x"],
                            y=event["y"],
                            count=1,
                            button=event["button"],
                            tree=False,
                            events=False,
                        )
                    else:
                        flush()
                        send(
                            "queue",
                            input_op=event["op"],
                            x=event["x"],
                            y=event["y"],
                            button=event["button"],
                            tree=False,
                            events=False,
                        )
                flush()
                elapsed += frame["delta"]
                count = max(1, round(elapsed * 60 / 1000) - ticks)
                ticks += count
                send("step", count=count, tree=False, events=False)
                actions = []
                if tracing:
                    trace = send("record_drain", tree=False, events=False)["recording"]
                    if trace["overflow"]:
                        raise RuntimeError("Blood trace overflow")
                    actions = [
                        normalize_action(r, aliases)
                        for r in trace["rows"][seen:]
                        if r["kind"] == "outgoing" and r["packet_id"] != 0x73
                    ]
                    seen = len(trace["rows"])
                obs = send(
                    "observe",
                    tree=True,
                    entities=True,
                    fresh=True,
                    **({"layer": "full"} if frame["image"] else {}),
                )
                if frame["image"]:
                    obs["_image"].save(output / f"{frame['index']}.png")
                player = obs.get("player") or {}
                active = obs["screen"] == "in-game"
                if active and not tracing:
                    aliases.bind("player", player["serial"])
                    send("record_begin", tree=False, events=False)
                    tracing = True
                state = {
                    k: player.get(k)
                    for k in (
                        "serial",
                        "x",
                        "y",
                        "z",
                        "graphic",
                        "direction",
                        "hits",
                        "max_hits",
                    )
                }
                state.update(
                    map=obs.get("map"),
                    targeting=obs.get("targeting"),
                    health_bars=normalize_ui(obs, aliases)["health_bar_count"],
                    held=bool(obs.get("held_item")),
                )
                row = {
                    "index": frame["index"],
                    "active": active,
                    "state": state,
                    "actions": actions,
                }
                log.write(json.dumps(row) + "\n")
                rows.append(row)
            send("stop", tree=False)
    finally:
        child = client.CHILDREN.pop(info["session"], None)
        if child and child.poll() is None:
            child.terminate()
            child.wait(timeout=10)
    return rows


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def write(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def inventory(folder, frames):
    files = [folder / "frames.jsonl"]
    files.extend(folder / f"{r['index']}.png" for r in frames if r["image"])
    return {p.name: digest(p) for p in files}


def read_capture(folder):
    path = folder / "frames.jsonl"
    if path.stat().st_size > 64 * 1024 * 1024:
        raise ValueError("Capture exceeds 64 MiB")
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    if not rows or not rows[-1]["active"] or not rows[-1]["image"]:
        raise ValueError("Incomplete world capture")
    if not rows[0]["events"][0].get("packet", "").startswith("1B"):
        raise ValueError("Missing world entry")
    elapsed = 0
    for i, row in enumerate(rows):
        if row["index"] != i or not 0 <= row["delta"] <= 120000:
            raise ValueError("Invalid checkpoint sequence")
        if (
            not row["steps"]
            or any(t < 0 for t in row["steps"])
            or sum(row["steps"]) != row["delta"]
        ):
            raise ValueError("Invalid simulation clock")
        elapsed += row["delta"]
        last_step = 0
        for event in row["events"]:
            if not last_step <= event["step"] < len(row["steps"]):
                raise ValueError("Invalid event order")
            last_step = event["step"]
            if "packet" in event:
                packet = bytes.fromhex(event["packet"])
                if not 0 < len(packet) <= 65535 or packet[0] in (
                    0x80,
                    0x82,
                    0x8C,
                    0x91,
                    0xA8,
                    0xA9,
                    0xEF,
                ):
                    raise ValueError("Invalid world packet")
            elif event["op"] in ("keydown", "keyup"):
                if event["key"] not in (
                    9,
                    13,
                    27,
                    0x4000003A,
                    0x4000003B,
                    *range(0x4000004F, 0x40000053),
                ):
                    raise ValueError("Unsupported keyboard input")
            elif (
                event["op"]
                not in ("pointer_move", "pointer_down", "pointer_up", "scroll")
                or event["button"]
                not in (
                    ("up", "down") if event["op"] == "scroll" else ("left", "right")
                )
                or not 0 <= event["x"] < 640
                or not 0 <= event["y"] < 480
            ):
                raise ValueError("Unsupported pointer event or viewport")
    if elapsed > 120000:
        raise ValueError("Capture exceeds two minutes")
    return rows


def compare_frames(expected, actual, *, reference):
    if not expected or len(expected) != len(actual):
        raise ValueError("Missing or extra checkpoints")
    diffs = []
    for a, b in zip(expected, actual, strict=True):
        if a["index"] != b["index"]:
            raise ValueError("Out-of-order checkpoint")
        fields = {"active": (a["active"], b["active"])}
        for key, value in a["state"].items():
            fields[key] = (value, b["state"][key])
        # Blood starts its outgoing trace only once world entry is complete.
        if reference or (a["index"] and expected[a["index"] - 1]["active"]):
            fields["actions"] = (a["actions"], b["actions"])
        for key, (left, right) in fields.items():
            if left != right:
                diffs.append(
                    {
                        "index": a["index"],
                        "field": key,
                        "expected": left,
                        "actual": right,
                    }
                )
    return diffs


def report(source, output, rows, actual, *, reference):
    from html import escape

    from commands import compare

    diffs = compare_frames(rows, actual, reference=reference)
    images = []
    panels = []
    for r in rows:
        if not r["image"]:
            continue
        i = r["index"]
        original = source / f"{i}.png"
        dest = output / f"{i}.png"
        delta = output / f"diff-{i}.png"
        result = compare(original, dest, delta, threshold=3)
        images.append(
            {
                "index": i,
                "changed_pixels": result["changed"],
                "bounds": result["bounds"],
            }
        )
        panels.append(
            f"<h2>Checkpoint {i} · {result['changed']} changed pixels</h2>"
            f'<img src="{escape(os.path.relpath(original, output))}">'
            f'<img src="{i}.png"><img src="{delta.name}">'
        )
    status = "mismatch" if diffs else "match"
    doc = {
        "status": status,
        "checkpoints": len(rows),
        "differences": diffs,
        "visual_review": images,
    }
    write(output / "report.json", doc)
    title = (
        "ClassicUO offline validation" if reference else "BloodUO offline comparison"
    )
    (output / "report.html").write_text(
        '<!doctype html><meta charset="utf-8"><style>body{font:16px system-ui;margin:3vw}'
        "img{width:32%;margin-right:1%}pre{white-space:pre-wrap}</style>"
        f"<title>{title}</title><h1>{title}</h1><p>{status} · {len(rows)} checkpoints · "
        f"{len(diffs)} state and action differences</p>"
        "<p>Captured ClassicUO, offline result and pixel difference. Images are for review.</p>"
        + "".join(panels)
        + "<pre>"
        + escape(json.dumps(diffs, indent=2))
        + "</pre>"
    )
    print(
        f"{title} — {status}, {len(rows)} checkpoints. {output / 'report.html'}",
        flush=True,
    )
    return not diffs


def revision():
    return subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="cmd", required=True)
    subs.add_parser("setup", help="build ModernUO and the test-only ClassicUO client")
    for name, help_text in {
        "record": "record against loopback ModernUO, stop it and validate offline",
        "test": "replay a validated recording in BloodUO alone",
        "validate": "check the recording against offline ClassicUO",
        "smoke": "verify world entry, self-replay and BloodUO replay",
    }.items():
        sub = subs.add_parser(name, help=help_text)
        sub.add_argument("name", nargs="?" if name == "smoke" else None)
        if name == "record":
            sub.add_argument(
                "--seconds",
                type=int,
                choices=range(1, 121),
                metavar="1..120",
                help="stop automatically after world entry (default: Return in the terminal)",
            )
    args = parser.parse_args()
    os.umask(0o077)
    data = (
        Path(
            os.environ.get(
                "BLOODUO_DATA_DIR", Path.home() / "Downloads/Ultima Online Classic"
            )
        )
        .expanduser()
        .resolve()
    )
    if not (data / "tiledata.mul").is_file():
        raise ValueError("Set BLOODUO_DATA_DIR to your local game directory")
    if args.cmd == "setup":
        setup(data)
        subprocess.run(
            [
                DOTNET,
                "build",
                "src/ClassicUO.Client",
                "-c",
                "Debug",
                "-p:BloodUoDiffHarness=true",
                "-p:BloodUoLocalLab=true",
            ],
            cwd=ROOT,
            check=True,
        )
        return 0

    name = args.name or f"smoke-{time.time_ns()}"
    if not name.isascii() or not name.replace("-", "").replace("_", "").isalnum():
        raise ValueError(
            "Use a local name with letters, digits, underscores and hyphens"
        )
    case = HOME / "captures" / name
    source = case / "capture"
    manifest = case / "manifest.json"
    marker = case / "validated.json"
    if args.cmd in ("record", "smoke"):
        case.mkdir(parents=True, exist_ok=False)
        print(f"Recording {name} to {case}", flush=True)
        with running(data):
            classic(
                data, source, seconds=2 if args.cmd == "smoke" else args.seconds or 0
            )
        rows = read_capture(source)
        write(
            manifest,
            {
                "format": "modernuo-local-v1",
                "server": PIN,
                "client_version": VERSION,
                "revision": revision(),
                "client_build": digest(DLL),
                "viewport": [640, 480],
                "tiledata": digest(data / "tiledata.mul"),
                "files": inventory(source, rows),
            },
        )
    else:
        rows = read_capture(source)
    meta = json.loads(manifest.read_text())
    if (
        meta["format"] != "modernuo-local-v1"
        or meta["files"] != inventory(source, rows)
        or meta["client_version"] != VERSION
        or meta["viewport"] != [640, 480]
        or meta["tiledata"] != digest(data / "tiledata.mul")
    ):
        raise ValueError("Incompatible or modified recording")
    if args.cmd != "test":
        marker.unlink(missing_ok=True)
        if digest(DLL) != meta["client_build"]:
            raise ValueError("Rebuild the matching ClassicUO harness or record again")
        output = case / f"reference-{time.time_ns()}"
        actual = classic(data, output, source / "frames.jsonl")
        if not report(source, output, rows, actual, reference=True):
            return 1
        write(marker, {"manifest": digest(manifest), "report": output.name})
        if args.cmd != "smoke":
            return 0
    if not marker.is_file() or json.loads(marker.read_text())["manifest"] != digest(
        manifest
    ):
        raise ValueError("This recording has no matching offline ClassicUO validation")
    output = case / f"blood-{time.time_ns()}"
    actual = blood(data, output, rows)
    return 0 if report(source, output, rows, actual, reference=False) else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:  # noqa: BLE001 - translate launch and transport failures to blocked status
        print(f"Blocked — {error}", file=sys.stderr)
        sys.exit(2)
