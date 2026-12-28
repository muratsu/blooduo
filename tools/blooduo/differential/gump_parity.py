#!/usr/bin/env python3
"""Offline synthetic gump parity snapshots: ClassicUO vs BloodUO.

Feeds the same server gump layout packet (0xB0) to the test-only ClassicUO
offline replay harness and to BloodUO's offline debug session, captures the
UI layer from both, and writes cropped side-by-side/diff images plus a report.

No shard, account, recording, or .local capture is required. Only the local
UO data directory and a built differential ClassicUO harness are needed.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "tools/blooduo"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
RECORDING = TOOLS / "recording"
if str(RECORDING) not in sys.path:
    sys.path.insert(0, str(RECORDING))

DEFAULT_VERSION = "7.0.118.46"
DEFAULT_WIDTH = 640
DEFAULT_HEIGHT = 480
DLL = ROOT / "reference/ClassicUO/bin/Differential/net10.0/cuo.dll"
DOTNET_CANDIDATES = (
    str(Path.home() / ".dotnet/dotnet"),
    "/usr/local/share/dotnet/dotnet",
    "/opt/homebrew/share/dotnet/dotnet",
    "/usr/local/bin/dotnet",
    "/opt/homebrew/bin/dotnet",
)

# Minimal synthetic world entry for ClassicUO's offline replay. These are
# ordinary 0x1B EnterWorld and 0x55 LoginComplete packets; the gump is the only
# visual subject and the harness crops to the gump bounds.
ENTER_WORLD = bytes.fromhex(
    "1B000000010000000001900DAD0A0C000E0200FFFFFFFF000000001C001000000000000000"
)
LOGIN_COMPLETE = b"\x55"

CASES = {
    "basic-panel": {
        "description": "Opaque resize-pic panel with button and checkbox controls.",
        "x": 40,
        "y": 40,
        "layout": [
            "resizepic 0 0 5054 300 200",
            "button 10 20 4005 4007 1 0 7",
            "checkbox 10 60 210 211 1 0 21",
        ],
        "lines": [],
    },
    "crafted-background": {
        "description": "Resize-pic frame under semi-transparent tiled gump pictures and CheckerTrans.",
        "x": 40,
        "y": 40,
        "layout": [
            "resizepic 0 0 5054 300 200",
            "gumppictiled 10 10 280 40 2624",
            "gumppictiled 10 60 130 100 2624",
            "gumppictiled 150 60 140 100 2624",
            "checkertrans 10 10 280 150",
            "button 10 170 4005 4007 1 0 7",
        ],
        "lines": [],
    },
    "text-and-controls": {
        "description": "Text, cropped text, button, and checkbox controls.",
        "x": 40,
        "y": 40,
        "layout": [
            "resizepic 0 0 5054 320 220",
            "button 10 20 4005 4007 1 0 7",
            "text 48 24 0 2",
            "checkbox 10 60 210 211 1 0 21",
            "croppedtext 48 64 180 20 0x0444 3",
        ],
        "lines": ["", "Hello", "Submit", "Message"],
    },
    "sprites-and-tiles": {
        "description": "Gump pictures, hues, valid pic-in-pic sub-rects, tile pics, and button tile art.",
        "x": 40,
        "y": 40,
        "layout": [
            "resizepic 0 0 5054 420 300",
            "gumppic 10 10 5054 hue=33",
            "gumppic 240 10 5054",
            "gumppichued 10 120 5054 hue=90",
            "gumppicphued 240 120 5054 hue=90",
            "picinpic 10 10 1417 10 10 60 40",
            "picinpicphued 100 10 1417 10 10 60 40 33",
            "picinpichued 190 10 1417 10 10 60 40 123",
            "tilepic 10 230 0x0EED",
            "tilepichue 60 230 0x0EED 33",
            "buttontileart 120 230 4005 4007 1 0 7 0x0EED 33 10 20",
        ],
        "lines": [],
    },
    "html-text": {
        "description": "HTML gump text with bold, italic, link, color, and background flags.",
        "x": 40,
        "y": 40,
        "layout": [
            "resizepic 0 0 5054 360 280",
            "htmlgump 10 10 320 100 0 1 0 0",
            "htmlgump 10 130 320 100 1 1 0 1",
        ],
        "lines": [
            "Plain row",
            "<body><b>Bold</b> and <i>italic</i><br><a href=\"x\">Link</a> text",
            "<basefont color=\"yellow\">No background<br>Second line",
        ],
    },
    "pages-and-radio": {
        "description": "Radio buttons on page zero with a hidden page-one label and switch button.",
        "x": 40,
        "y": 40,
        "layout": [
            "resizepic 0 0 5054 280 200",
            "group",
            "radio 10 14 210 211 0 1",
            "radio 10 44 210 211 1 1",
            "endgroup",
            "text 20 80 0 0",
            "page 1",
            "text 20 120 0 1",
            "button 20 150 4005 4007 0 1 0 0",
        ],
        "lines": ["", "Page zero", "Page one"],
    },
    "text-entry": {
        "description": "Focused server text entry with text, plus an unfocused empty entry.",
        "x": 40,
        "y": 40,
        "layout": [
            "resizepic 0 0 5054 240 160",
            "textentry 10 20 200 20 0 22 1",
            "textentry 10 60 200 20 0 23 0",
        ],
        "lines": ["", "Hello"],
    },
    "text-entry-empty": {
        "description": "Focused empty server text entry, plus an unfocused populated entry.",
        "x": 40,
        "y": 40,
        "layout": [
            "resizepic 0 0 5054 240 160",
            "textentry 10 20 200 20 0 22 0",
            "textentry 10 60 200 20 0 23 1",
        ],
        "lines": ["", "Hello"],
    },
}


def find_dotnet() -> str:
    found = shutil.which("dotnet")
    if found:
        return found
    for candidate in DOTNET_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    raise RuntimeError("dotnet not found; install the .NET 10 SDK")


def ensure_classic_binary(dotnet: str, rebuild: bool = False) -> None:
    sources = [
        ROOT / "reference/ClassicUO/src/ClassicUO.Client/LocalDifferential.cs",
        ROOT / "reference/ClassicUO/src/ClassicUO.Client/GameController.DiffHarness.cs",
    ]
    stale = not DLL.is_file()
    if not stale:
        built = DLL.stat().st_mtime
        stale = any(p.is_file() and p.stat().st_mtime > built for p in sources)
    if not (stale or rebuild):
        return
    env = dict(os.environ)
    env.setdefault("DOTNET_ROOT", str(Path(dotnet).parent))
    subprocess.run(
        [
            dotnet,
            "build",
            "reference/ClassicUO/src/ClassicUO.Client",
            "-c",
            "Debug",
            "-p:BloodUoDiffHarness=true",
            "-p:BloodUoLocalLab=true",
        ],
        cwd=ROOT,
        env=env,
        check=True,
    )


def variable_packet(opcode: int, body: bytes) -> bytes:
    return bytes([opcode]) + struct.pack(">H", len(body) + 3) + body


def gump_packet(layout: str, lines: list[str], x: int, y: int, sender: int = 34, serial: int = 7) -> bytes:
    raw = layout.encode("ascii")
    body = (
        struct.pack(">IIIIH", sender, serial, x, y, len(raw))
        + raw
        + struct.pack(">H", len(lines))
    )
    for line in lines:
        data = line.encode("utf-16be")
        body += struct.pack(">H", len(data) // 2) + data
    return variable_packet(0xB0, body)


def classic_layout(commands: list[str]) -> str:
    return "".join("{ " + command + " }" for command in commands)


def load_layout_file(path: Path, base: dict | None = None) -> dict:
    """Load custom synthetic cases from a JSON file.

    The file may contain a single case object or a mapping of case names to
    case objects. Each case has x, y, layout (list of ClassicUO command
    strings), optional lines/description/sender/serial. Brace delimiters are
    added automatically by classic_layout().
    """
    doc = json.loads(path.read_text())
    if not isinstance(doc, dict):
        raise ValueError("layout file must contain a JSON object")
    raw = doc if "layout" in doc else doc.get("cases", doc)
    if not isinstance(raw, dict):
        raise ValueError("layout file must contain a case object or cases mapping")
    merged = dict(base or {})
    if "layout" in doc:
        name = doc.get("name") or path.stem
        merged[name] = validate_case(name, doc)
        return merged
    for name, case in raw.items():
        if not isinstance(case, dict):
            raise ValueError(f"case {name!r} must be an object")
        merged[name] = validate_case(name, case)
    return merged


def validate_case(name: str, case: dict) -> dict:
    if not isinstance(case.get("layout"), list) or not case["layout"]:
        raise ValueError(f"case {name!r} needs a non-empty layout list")
    if not all(isinstance(command, str) and command.strip() for command in case["layout"]):
        raise ValueError(f"case {name!r} layout entries must be non-empty strings")
    lines = case.get("lines", [])
    if not isinstance(lines, list) or not all(isinstance(line, str) for line in lines):
        raise ValueError(f"case {name!r} lines must be strings")
    result = {
        "description": str(case.get("description", "")),
        "x": int(case.get("x", 40)),
        "y": int(case.get("y", 40)),
        "sender": int(case.get("sender", 34)),
        "serial": int(case.get("serial", 7)),
        "layout": list(case["layout"]),
        "lines": list(lines),
    }
    return result


def run_classic(
    case_name: str,
    case: dict,
    output: Path,
    data_dir: Path,
    version: str,
    dotnet: str,
) -> dict:
    case_dir = output / case_name
    classic_dir = case_dir / "classic"
    shutil.rmtree(classic_dir, ignore_errors=True)
    classic_dir.mkdir(parents=True)
    profile = case_dir / "profile"
    shutil.rmtree(profile, ignore_errors=True)
    profile.mkdir(parents=True)
    settings = case_dir / "classic-settings.json"
    settings.write_text("{}")
    layout = classic_layout(case["layout"])
    sender = int(case.get("sender", 34))
    serial = int(case.get("serial", 7))
    packet = gump_packet(layout, list(case.get("lines", [])), case["x"], case["y"], sender, serial)
    frames = [
        {
            "index": 0,
            "delta": 50,
            "steps": [0, 50],
            "events": [
                {"step": 0, "packet": ENTER_WORLD.hex()},
                {"step": 0, "packet": LOGIN_COMPLETE.hex()},
            ],
            "image": False,
            "state": {},
        },
        {
            "index": 1,
            "delta": 50,
            "steps": [50],
            "events": [{"step": 0, "packet": packet.hex()}],
            "image": False,
            "state": {},
        },
        {
            "index": 2,
            "delta": 50,
            "steps": [50],
            "events": [],
            "image": True,
            "state": {},
        },
    ]
    replay_file = case_dir / "classic-frames.jsonl"
    replay_file.write_text("\n".join(json.dumps(row) for row in frames) + "\n")
    cmd = [
        dotnet,
        str(DLL),
        "-settings",
        str(settings),
        "-profilespath",
        str(profile),
        "-uopath",
        str(data_dir),
        "-clientversion",
        version,
        "--output",
        str(classic_dir),
        "--local-replay",
        str(replay_file),
        "--local-ui-layer",
    ]
    env = dict(os.environ)
    env.setdefault("DOTNET_ROOT", str(Path(dotnet).parent))
    result = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        raise RuntimeError(
            f"ClassicUO replay failed ({result.returncode}): {(result.stderr or result.stdout)[-1500:]}"
        )
    rows = [json.loads(line) for line in (classic_dir / "frames.jsonl").read_text().splitlines() if line]
    image_row = next((row for row in rows if row.get("image")), None)
    if image_row is None:
        raise RuntimeError("ClassicUO replay produced no image row")
    gump = None
    wanted_serial = f"serial-{serial:08x}"
    for entry in (image_row.get("state") or {}).get("gumps", []):
        if str(entry.get("serial")) == wanted_serial:
            gump = entry
            break
    if gump is None:
        for entry in (image_row.get("state") or {}).get("gumps", []):
            if entry.get("w", 0) > 0 and entry.get("h", 0) > 0:
                gump = entry
                break
    if gump is None:
        raise RuntimeError("ClassicUO replay did not expose the synthetic gump")
    ui_path = classic_dir / f"{image_row['index']}.ui.png"
    if not ui_path.is_file():
        raise RuntimeError("ClassicUO replay did not write a UI layer screenshot")
    return {
        "ui": ui_path,
        "gump": [int(gump["x"]), int(gump["y"]), int(gump["w"]), int(gump["h"])],
        "packet_hex": packet.hex(),
        "layout": layout,
        "serial": serial,
    }


def run_blood(
    case_name: str,
    output: Path,
    data_dir: Path,
    version: str,
    width: int,
    height: int,
    packet_hex: str,
    serial: int,
) -> dict:
    from transport import launch_offline
    import client as blood_client
    from fixtures import fixture

    case_dir = output / case_name
    case_dir.mkdir(parents=True, exist_ok=True)
    packet = bytes.fromhex(packet_hex)
    info = launch_offline(
        {
            "data_dir": str(data_dir),
            "version": version,
            "width": width,
            "height": height,
            "timeout": 120,
        }
    )
    stopped = False
    try:
        with blood_client.Client(info["session"]) as client:
            fixture(client, "world")
            client.request("feed", packet=list(packet))
            obs = client.request("observe", layer="ui", tree=True)
            image = obs.get("_image")
            if image is None:
                raise RuntimeError("BloodUO observe returned no UI image")
            ui_path = case_dir / "blood.ui.png"
            image.save(ui_path)
            gump = None
            for node in obs.get("nodes", []):
                if node.get("kind") == "Gump" and node.get("serial") == serial:
                    gump = node
                    break
            if gump is None:
                for node in obs.get("nodes", []):
                    if node.get("kind") == "Gump" and str(node.get("key", "")).startswith("gump."):
                        gump = node
                        break
            if gump is None:
                raise RuntimeError(f"BloodUO observation did not expose synthetic gump serial {serial}")
            client.request("stop")
            stopped = True
            return {
                "ui": ui_path,
                "gump": [int(gump["x"]), int(gump["y"]), int(gump["w"]), int(gump["h"])],
            }
    finally:
        # The stop request normally closes the child; clean up if a failure left it.
        if not stopped:
            try:
                with blood_client.Client(info["session"]) as client:
                    client.request("stop")
            except Exception:
                pass


def load_rgba(path: Path) -> Image.Image:
    return Image.open(path).convert("RGBA")


def composite_black(image: Image.Image) -> Image.Image:
    """Preview over black: RGB channels stay visible regardless of alpha convention."""
    rgb = image.convert("RGB")
    return rgb


def diff_image(a: Image.Image, b: Image.Image, threshold: int) -> tuple[Image.Image, int]:
    channels = ImageChops.difference(a, b).split()
    strongest = ImageChops.lighter(
        ImageChops.lighter(channels[0], channels[1]), channels[2]
    )
    strongest = ImageChops.lighter(strongest, channels[3])
    if threshold > 0:
        strongest = strongest.point(lambda value: 255 if value > threshold else 0)
    hist = strongest.histogram()
    changed = strongest.width * strongest.height - hist[0]
    return strongest, changed


def clamp_rect(rect: tuple[int, int, int, int], width: int, height: int, margin: int = 4):
    x, y, w, h = rect
    x0 = max(0, x - margin)
    y0 = max(0, y - margin)
    x1 = min(width, x + w + margin)
    y1 = min(height, y + h + margin)
    return x0, y0, max(x0, x1), max(y0, y1)


def analyze_case(
    case_name: str,
    case: dict,
    classic: dict,
    blood: dict,
    output: Path,
    threshold: int,
    allow_pixels: int,
) -> dict:
    case_dir = output / case_name
    a_full = load_rgba(classic["ui"])
    b_full = load_rgba(blood["ui"])
    if a_full.size != b_full.size:
        raise RuntimeError(f"UI layer size mismatch: Classic {a_full.size} vs Blood {b_full.size}")
    width, height = a_full.size
    # Compare only the gump component region; unrelated UI (chat caret, top bar)
    # stays visible in the full layer images for review.
    c_rect = clamp_rect(tuple(classic["gump"]), width, height)
    b_rect = clamp_rect(tuple(blood["gump"]), width, height)
    crop_rect = (
        min(c_rect[0], b_rect[0]),
        min(c_rect[1], b_rect[1]),
        max(c_rect[2], b_rect[2]),
        max(c_rect[3], b_rect[3]),
    )
    a_crop = a_full.crop(crop_rect)
    b_crop = b_full.crop(crop_rect)
    diff_crop, changed = diff_image(a_crop, b_crop, threshold)
    _, full_changed = diff_image(a_full, b_full, threshold)
    passed = changed <= allow_pixels
    crop_area = max(1, a_crop.width * a_crop.height)

    a_crop.save(case_dir / "classic.crop.png")
    b_crop.save(case_dir / "blood.crop.png")
    diff_crop.save(case_dir / "diff.crop.png")
    # Cropped preview strip over black, with expected / actual / diff side by side.
    a_prev = composite_black(a_crop)
    b_prev = composite_black(b_crop)
    d_prev = diff_crop.convert("RGB")
    strip = Image.new("RGB", (a_prev.width * 3, a_prev.height))
    strip.paste(a_prev, (0, 0))
    strip.paste(b_prev, (a_prev.width, 0))
    strip.paste(d_prev, (a_prev.width * 2, 0))
    strip.save(case_dir / "side-by-side.png")
    a_full.save(case_dir / "classic.ui.png")
    b_full.save(case_dir / "blood.ui.png")
    return {
        "case": case_name,
        "description": case.get("description", ""),
        "passed": passed,
        "crop": list(crop_rect),
        "classic_gump": classic["gump"],
        "blood_gump": blood["gump"],
        "changed_pixels": changed,
        "crop_pixels": crop_area,
        "changed_percent": round(100.0 * changed / crop_area, 3),
        "full_ui_changed_pixels": full_changed,
        "threshold": threshold,
        "allow_pixels": allow_pixels,
        "layout": classic["layout"],
        "images": {
            "classic": "classic.crop.png",
            "blood": "blood.crop.png",
            "diff": "diff.crop.png",
            "side_by_side": "side-by-side.png",
            "classic_ui": "classic.ui.png",
            "blood_ui": "blood.ui.png",
        },
    }


def write_report(results: list[dict], output: Path, data_dir: Path) -> None:
    doc = {
        "version": 1,
        "kind": "synthetic-gump-parity",
        "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "data_dir": str(data_dir),
        "passed": all(row["passed"] for row in results),
        "cases": results,
    }
    (output / "report.json").write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
    lines = [
        "<!doctype html><meta charset='utf-8'><title>BloodUO synthetic gump parity</title>",
        "<style>body{font-family:system-ui,sans-serif;margin:24px;background:#111;color:#eee}"
        "table{border-collapse:collapse}td,th{border:1px solid #444;padding:8px;vertical-align:top}"
        "img{max-width:100%;image-rendering:pixelated}code{color:#9cf}.pass{color:#8f8}.fail{color:#f88}</style>",
        "<h1>BloodUO synthetic gump parity</h1>",
        "<p>ClassicUO (left), BloodUO (middle), difference (right). Compared region is the gump bounds plus 4px margin.</p>",
        "<table><tr><th>Case</th><th>Status</th><th>Changed</th><th>Preview</th></tr>",
    ]
    for row in results:
        status = "PASS" if row["passed"] else "FAIL"
        cls = "pass" if row["passed"] else "fail"
        c = row["case"]
        lines.append(
            f"<tr><td><code>{c}</code><br>{row['description']}</td>"
            f"<td class='{cls}'>{status}</td>"
            f"<td>{row['changed_pixels']} / {row['crop_pixels']} ({row['changed_percent']}%)<br>"
            f"full UI: {row['full_ui_changed_pixels']}</td>"
            f"<td><img src='{c}/side-by-side.png' alt='{c}'></td></tr>"
        )
    lines.append("</table>")
    (output / "report.html").write_text("\n".join(lines) + "\n")


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data-dir", default=os.environ.get("BLOODUO_DATA_DIR", str(Path.home() / "Downloads/Ultima Online Classic")))
    p.add_argument("--output", type=Path, default=ROOT / ".local-differential/gump-parity")
    p.add_argument("--layout-file", type=Path, action="append", default=[], help="JSON file with custom synthetic gump cases (repeatable)")
    p.add_argument("--case", action="append", default=[], help="case name (repeatable); default all")
    p.add_argument("--list", action="store_true", help="list available cases and exit")
    p.add_argument("--threshold", type=int, default=1, help="channel difference threshold (default 1, ignores 1-level rounding)")
    p.add_argument("--allow-pixels", type=int, default=0, help="allowed changed pixels per case")
    p.add_argument("--width", type=int, default=DEFAULT_WIDTH, help="viewport width (Classic harness currently fixed at 640)")
    p.add_argument("--height", type=int, default=DEFAULT_HEIGHT, help="viewport height (Classic harness currently fixed at 480)")
    p.add_argument("--client-version", default=DEFAULT_VERSION)
    p.add_argument("--rebuild", action="store_true", help="rebuild the ClassicUO differential harness")
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        cases = {name: validate_case(name, case) for name, case in CASES.items()}
        for layout_file in args.layout_file:
            cases = load_layout_file(layout_file.expanduser().resolve(), cases)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"Cannot load layout file: {error}", file=sys.stderr)
        return 2
    if args.list:
        for name, case in cases.items():
            print(f"{name}: {case['description']}")
        return 0
    if (args.width, args.height) != (DEFAULT_WIDTH, DEFAULT_HEIGHT):
        print(
            f"ClassicUO local replay is fixed at {DEFAULT_WIDTH}x{DEFAULT_HEIGHT}; "
            f"pass --width {DEFAULT_WIDTH} --height {DEFAULT_HEIGHT}",
            file=sys.stderr,
        )
        return 2
    names = args.case or list(cases)
    unknown = [name for name in names if name not in cases]
    if unknown:
        print(f"Unknown case(s): {', '.join(unknown)}; use --list", file=sys.stderr)
        return 2
    data_dir = Path(args.data_dir).expanduser().resolve()
    if not (data_dir / "tiledata.mul").is_file():
        print(f"UO data directory not found: {data_dir}", file=sys.stderr)
        return 2
    dotnet = find_dotnet()
    ensure_classic_binary(dotnet, args.rebuild)
    output = args.output.expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    results = []
    for name in names:
        case = cases[name]
        print(f"[{name}] classic replay...", flush=True)
        classic = run_classic(name, case, output, data_dir, args.client_version, dotnet)
        print(f"[{name}] blood replay...", flush=True)
        blood = run_blood(
            name,
            output,
            data_dir,
            args.client_version,
            args.width,
            args.height,
            classic["packet_hex"],
            classic["serial"],
        )
        row = analyze_case(name, case, classic, blood, output, args.threshold, args.allow_pixels)
        results.append(row)
        state = "PASS" if row["passed"] else "FAIL"
        print(
            f"[{name}] {state}: {row['changed_pixels']} changed / {row['crop_pixels']} "
            f"({row['changed_percent']}%), threshold={args.threshold}",
            flush=True,
        )
    write_report(results, output, data_dir)
    print(f"Report: {output / 'report.html'}")
    print(f"JSON:   {output / 'report.json'}")
    return 0 if all(row["passed"] for row in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
