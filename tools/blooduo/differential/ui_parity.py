#!/usr/bin/env python3
"""Offline client-native UI state parity: ClassicUO vs BloodUO.

Drives both clients to the same native gump at the same viewport position,
applies the same pointer/scroll setup actions, captures only each client's UI
layer, and compares the gump region into cropped side-by-side/diff images plus
JSON/HTML reports.

No shard, account, or recording is required. Only a local UO data directory and
the test-only ClassicUO differential harness are needed; BloodUO's offline
gump playground is launched through its normal headless debug mailbox.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

ROOT = Path(__file__).resolve().parents[3]
DIFF = Path(__file__).resolve().parent
TOOLS = ROOT / "tools/blooduo"
RECORDING = TOOLS / "recording"
for entry in (str(DIFF), str(TOOLS), str(RECORDING)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import gump_parity

DEFAULT_VERSION = "7.0.118.46"
DEFAULT_WIDTH = 640
DEFAULT_HEIGHT = 480
DEFAULT_CASES = DIFF / "ui_cases.json"
DLL = ROOT / "reference/ClassicUO/bin/Differential/net10.0/cuo.dll"
CASE_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")

ENTER_WORLD = bytes.fromhex(
    "1B000000010000000001900DAD0A0C000E0200FFFFFFFF000000001C001000000000000000"
)
LOGIN_COMPLETE = b"\x55"

# Blood playground demo setup packet (the playground stages the same skill
# definitions and values itself). Shared by ClassicUO replay rows so both
# clients render the same skills data.
SKILLS_DEFINITIONS_PACKET = (
    "3a0026fe00030107416c6368656d7901064d6167657279010d53776f7264736d616e73686970"
)
SKILLS_UPDATE_PACKET = "3a001f020001007d00640003e80002022601f40003200003032002bc020384"


def validate_case(case_id: str, case: dict) -> dict:
    if not isinstance(case_id, str) or not CASE_ID_RE.fullmatch(case_id):
        raise ValueError(f"invalid case id {case_id!r}")
    if not isinstance(case, dict):
        raise ValueError(f"case {case_id!r} must be an object")
    if "id" in case and case["id"] != case_id:
        raise ValueError(f"case id mismatch: {case['id']!r} != {case_id!r}")
    unknown = set(case) - {
        "id",
        "description",
        "gump",
        "x",
        "y",
        "page",
        "classic_packets",
        "classic_commands",
        "setup",
        "masks",
        "margin",
        "threshold",
        "allow_pixels",
        "blood_gump_type",
        "classic_gump_type",
    }
    if unknown:
        raise ValueError(f"case {case_id!r} has unknown fields: {sorted(unknown)}")
    gump = case.get("gump")
    if not isinstance(gump, str) or not gump.strip():
        raise ValueError(f"case {case_id!r} needs a gump name")
    x = case.get("x", 120)
    y = case.get("y", 100)
    page = case.get("page", 0)
    for field, value in (("x", x), ("y", y), ("page", page)):
        if type(value) is not int or value < 0 or value > 4096:
            raise ValueError(f"case {case_id!r} {field} must be an integer in 0..4096")
    margin = case.get("margin", 4)
    threshold = case.get("threshold", 1)
    allow_pixels = case.get("allow_pixels", 0)
    if type(margin) is not int or not 0 <= margin <= 64:
        raise ValueError(f"case {case_id!r} margin must be in 0..64")
    if type(threshold) is not int or not 0 <= threshold <= 255:
        raise ValueError(f"case {case_id!r} threshold must be in 0..255")
    if type(allow_pixels) is not int or allow_pixels < 0:
        raise ValueError(f"case {case_id!r} allow_pixels must be non-negative")

    packets = case.get("classic_packets", [])
    if not isinstance(packets, list) or len(packets) > 64:
        raise ValueError(f"case {case_id!r} classic_packets must be a list")
    normalized_packets = []
    for packet in packets:
        if not isinstance(packet, str) or len(packet) % 2 != 0 or not packet:
            raise ValueError(f"case {case_id!r} has invalid packet hex")
        try:
            raw = bytes.fromhex(packet)
        except ValueError as error:
            raise ValueError(f"case {case_id!r} has invalid packet hex") from error
        if not raw or len(raw) > 60000:
            raise ValueError(f"case {case_id!r} packet size out of range")
        normalized_packets.append(packet.lower())

    commands = case.get("classic_commands", [])
    if not isinstance(commands, list) or len(commands) > 16:
        raise ValueError(f"case {case_id!r} classic_commands must be a list")
    normalized_commands = []
    for command in commands:
        if not isinstance(command, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", command):
            raise ValueError(f"case {case_id!r} has invalid classic command {command!r}")
        normalized_commands.append(command)
    if "open_gump" in normalized_commands:
        raise ValueError(f"case {case_id!r} cannot override open_gump")

    masks = case.get("masks", [])
    if not isinstance(masks, list) or len(masks) > 16:
        raise ValueError(f"case {case_id!r} masks must be a list")
    normalized_masks = []
    for index, rect in enumerate(masks):
        if (
            not isinstance(rect, list)
            or len(rect) != 4
            or any(type(v) is not int for v in rect)
            or min(rect[:2]) < 0
            or rect[2] <= 0
            or rect[3] <= 0
        ):
            raise ValueError(f"case {case_id!r} masks[{index}] must be [x, y, w, h]")
        normalized_masks.append(list(rect))

    setup = case.get("setup", [])
    if not isinstance(setup, list) or len(setup) > 64:
        raise ValueError(f"case {case_id!r} setup must be a list")
    normalized_setup = []
    for index, step in enumerate(setup):
        if not isinstance(step, dict):
            raise ValueError(f"case {case_id!r} setup[{index}] must be an object")
        op = step.get("op")
        if op in ("click_gump", "hover_gump"):
            allowed = {"op", "dx", "dy"}
            for field in ("dx", "dy"):
                if type(step.get(field)) is not int or not -2048 <= step[field] <= 2048:
                    raise ValueError(f"case {case_id!r} setup[{index}] {field} must be an integer")
            normalized = {"op": op, "dx": step["dx"], "dy": step["dy"]}
        elif op in ("click", "hover"):
            allowed = {"op", "x", "y"}
            for field in ("x", "y"):
                if type(step.get(field)) is not int or not 0 <= step[field] < 4096:
                    raise ValueError(f"case {case_id!r} setup[{index}] {field} must be a viewport coordinate")
            normalized = {"op": op, "x": step["x"], "y": step["y"]}
        elif op in ("scroll_gump", "scroll"):
            allowed = {"op", "dx", "dy", "x", "y", "button", "count"}
            button = step.get("button", "down")
            count = step.get("count", 1)
            if button not in ("up", "down"):
                raise ValueError(f"case {case_id!r} setup[{index}] button must be up/down")
            if type(count) is not int or not 1 <= count <= 100:
                raise ValueError(f"case {case_id!r} setup[{index}] count must be 1..100")
            normalized = {"op": op, "button": button, "count": count}
            fields = ("dx", "dy") if op == "scroll_gump" else ("x", "y")
            for field in fields:
                if type(step.get(field)) is not int:
                    raise ValueError(f"case {case_id!r} setup[{index}] {field} must be an integer")
                normalized[field] = step[field]
        else:
            raise ValueError(f"case {case_id!r} setup[{index}] has unsupported op {op!r}")
        if set(step) - allowed:
            raise ValueError(f"case {case_id!r} setup[{index}] has unknown fields: {sorted(set(step) - allowed)}")
        normalized_setup.append(normalized)

    result = {
        "id": case_id,
        "description": str(case.get("description", "")),
        "gump": gump.strip(),
        "x": x,
        "y": y,
        "page": page,
        "classic_packets": normalized_packets,
        "classic_commands": normalized_commands,
        "masks": normalized_masks,
        "setup": normalized_setup,
        "margin": margin,
        "threshold": threshold,
        "allow_pixels": allow_pixels,
    }
    for key in ("blood_gump_type", "classic_gump_type"):
        if key in case:
            value = case[key]
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"case {case_id!r} {key} must be a non-empty string")
            result[key] = value.strip()
    return result


def load_cases(path: Path, base: dict | None = None) -> dict:
    doc = json.loads(Path(path).read_text())
    if not isinstance(doc, dict):
        raise ValueError("UI parity catalog must be a JSON object")
    if "cases" not in doc and "gump" in doc:
        raw = {doc.get("id") or Path(path).stem: doc}
    else:
        raw = doc.get("cases")
        if isinstance(raw, list):
            converted = {}
            for entry in raw:
                if not isinstance(entry, dict) or "id" not in entry:
                    raise ValueError("catalog case list entries need an id")
                case_id = entry["id"]
                if case_id in converted:
                    raise ValueError(f"duplicate case id {case_id!r}")
                converted[case_id] = {k: v for k, v in entry.items() if k != "id"}
            raw = converted
        if not isinstance(raw, dict):
            raise ValueError("UI parity catalog needs a cases object or list")
    merged = dict(base or {})
    for case_id, case in raw.items():
        merged[case_id] = validate_case(case_id, case)
    return merged


def ensure_classic_binary(dotnet: str, rebuild: bool = False) -> None:
    sources = [
        ROOT / "reference/ClassicUO/src/ClassicUO.Client/LocalDifferential.cs",
        ROOT / "reference/ClassicUO/src/ClassicUO.Client/DiffHarness.cs",
        ROOT / "reference/ClassicUO/src/ClassicUO.Client/GameController.DiffHarness.cs",
        ROOT / "reference/ClassicUO/src/ClassicUO.Client/ClassicUO.Client.csproj",
    ]
    stale = not DLL.is_file()
    if not stale:
        built = DLL.stat().st_mtime
        stale = any(path.is_file() and path.stat().st_mtime > built for path in sources)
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
        stdout=subprocess.DEVNULL,
    )


def setup_point(case: dict, step: dict) -> tuple[int, int]:
    if step["op"].endswith("_gump"):
        return case["x"] + step["dx"], case["y"] + step["dy"]
    return step["x"], step["y"]


def replay_row(events: list[dict], *, steps: list[int], image: bool = False) -> dict:
    return {"events": events, "steps": steps, "image": image}


def classic_frames(case: dict) -> list[dict]:
    rows: list[dict] = []
    rows.append(
        replay_row(
            [
                {"step": 0, "packet": ENTER_WORLD.hex()},
                {"step": 0, "packet": LOGIN_COMPLETE.hex()},
            ],
            steps=[50],
        )
    )
    open_events = [{"step": 0, "packet": packet} for packet in case["classic_packets"]]
    open_events.append({"step": 0, "command": "hide_world_hud"})
    open_events.extend(
        {"step": 0, "command": command} for command in case["classic_commands"]
    )
    open_events.append(
        {
            "step": 0,
            "command": "open_gump",
            "name": case["gump"],
            "x": case["x"],
            "y": case["y"],
            "page": case["page"],
        }
    )
    # Park the pointer in the neutral top-left corner so the host OS cursor
    # cannot leave a chance hover highlight on a button in cases without setup.
    open_events.append(
        {"step": 0, "op": "pointer_move", "x": 0, "y": 0, "button": "left"}
    )
    rows.append(replay_row(open_events, steps=[50]))
    for step in case["setup"]:
        x, y = setup_point(case, step)
        op = step["op"]
        if op in ("hover_gump", "hover"):
            rows.append(
                replay_row(
                    [{"step": 0, "op": "pointer_move", "x": x, "y": y, "button": "left"}],
                    steps=[16],
                )
            )
        elif op in ("click_gump", "click"):
            rows.append(
                replay_row(
                    [{"step": 0, "op": "pointer_move", "x": x, "y": y, "button": "left"}],
                    steps=[16],
                )
            )
            rows.append(
                replay_row(
                    [{"step": 0, "op": "pointer_down", "x": x, "y": y, "button": "left"}],
                    steps=[16],
                )
            )
            rows.append(
                replay_row(
                    [{"step": 0, "op": "pointer_up", "x": x, "y": y, "button": "left"}],
                    steps=[16],
                )
            )
        elif op in ("scroll_gump", "scroll"):
            rows.append(
                replay_row(
                    [{"step": 0, "op": "pointer_move", "x": x, "y": y, "button": "left"}],
                    steps=[16],
                )
            )
            for _ in range(step["count"]):
                rows.append(
                    replay_row(
                        [
                            {
                                "step": 0,
                                "op": "scroll",
                                "x": x,
                                "y": y,
                                "button": step["button"],
                            }
                        ],
                        steps=[16],
                    )
                )
    rows.append(replay_row([], steps=[50], image=True))
    for index, row in enumerate(rows):
        row["index"] = index
        row["delta"] = row["steps"][0]
        row["state"] = {}
    return rows


def _find_gump(gumps: list[dict], *, type_name: str, gump_type: str, x: int, y: int) -> dict | None:
    matches = []
    for gump in gumps:
        if not gump:
            continue
        if str(gump.get("type", "")).lower() == type_name.lower():
            matches.append(gump)
        elif gump_type and str(gump.get("gump_type", "")).lower() == gump_type.lower():
            matches.append(gump)
    if not matches:
        return None
    # Prefer the instance at the requested position (covers auto-opened gumps
    # that may also exist at a default location).
    positioned = [g for g in matches if g.get("x") == x and g.get("y") == y]
    if positioned:
        return positioned[-1]
    return matches[-1]


def run_classic(
    case: dict,
    output: Path,
    data_dir: Path,
    version: str,
    dotnet: str,
) -> dict:
    case_dir = output / case["id"]
    classic_dir = case_dir / "classic"
    shutil.rmtree(classic_dir, ignore_errors=True)
    classic_dir.mkdir(parents=True)
    profile = case_dir / "profile"
    shutil.rmtree(profile, ignore_errors=True)
    profile.mkdir(parents=True)
    settings = case_dir / "classic-settings.json"
    settings.write_text("{}")
    replay_file = classic_dir / "classic-frames.jsonl"
    frames = classic_frames(case)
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
            f"ClassicUO replay failed ({result.returncode}): {(result.stderr or result.stdout)[-1200:]}"
        )
    rows = [
        json.loads(line)
        for line in (classic_dir / "frames.jsonl").read_text().splitlines()
        if line
    ]
    image_row = next((row for row in reversed(rows) if row.get("image")), None)
    if image_row is None:
        raise RuntimeError("ClassicUO replay produced no image row")
    state = image_row.get("state") or {}
    gump_type = case.get("classic_gump_type", "")
    if not gump_type:
        gump_type = {
            "StandardSkillsGump": "SkillMenu",
            "PaperDollGump": "PaperDoll",
            "StatusGump": "StatusGump",
            "ContainerGump": "Container",
            "BuffGump": "Buff",
            "JournalGump": "Journal",
            "SpellbookGump": "SpellBook",
        }.get(case["gump"], "")
    gump = _find_gump(
        state.get("gumps") or [],
        type_name=case["gump"],
        gump_type=gump_type,
        x=case["x"],
        y=case["y"],
    )
    if gump is None:
        raise RuntimeError(f"ClassicUO replay did not expose native gump {case['gump']}")
    ui_path = classic_dir / f"{image_row['index']}.ui.png"
    if not ui_path.is_file():
        raise RuntimeError("ClassicUO replay did not write a UI layer screenshot")
    return {
        "ui": ui_path,
        "gump": [int(gump["x"]), int(gump["y"]), int(gump["w"]), int(gump["h"])],
        "gump_type": str(gump.get("gump_type", "")),
        "type": str(gump.get("type", "")),
        "frames": len(rows),
    }


def _select_blood_gump(nodes: list[dict], case: dict, obs: dict) -> dict:
    gumps = [
        n
        for n in nodes
        if n.get("kind") == "Gump"
        and n.get("visible")
        and n.get("w", 0) > 0
        and n.get("h", 0) > 0
        and n.get("key") != "topbar"
    ]
    expected = case.get("blood_gump_type")
    if expected is None:
        expected = {
            "StandardSkillsGump": "SkillMenu",
            "PaperDollGump": "PaperDoll",
            "StatusGump": "StatusGump",
            "ContainerGump": "Container",
            "BuffGump": "Buff",
            "JournalGump": "Journal",
            "SpellbookGump": "SpellBook",
            "SkillGumpAdvanced": "None",
            "OptionsGump": "None",
        }.get(case["gump"], "")
    if expected:
        matching = [g for g in gumps if str(g.get("gump_type", "")) == expected]
        if len(matching) == 1:
            return matching[0]
        if len(matching) > 1:
            positioned = [g for g in matching if g.get("x") == case["x"] and g.get("y") == case["y"]]
            if len(positioned) == 1:
                return positioned[0]
            # Prefer the one closest to the requested position.
            matching.sort(key=lambda g: (abs(g["x"] - case["x"]) + abs(g["y"] - case["y"])))
            return matching[0]
    if len(gumps) == 1:
        return gumps[0]
    positioned = [g for g in gumps if g.get("x") == case["x"] and g.get("y") == case["y"]]
    if len(positioned) == 1:
        return positioned[0]
    raise RuntimeError(
        f"BloodUO observation exposed {len(gumps)} visible gumps; cannot select {case['gump']} unambiguously"
    )


def _blood_scroll_signature(obs: dict) -> tuple:
    return tuple(
        (n.get("id"), n.get("scroll"), n.get("min_value"), n.get("max_value"))
        for n in obs.get("nodes", [])
        if n.get("visible") and n.get("kind") in ("ScrollFlag", "ScrollBar")
    )


def run_blood(
    case: dict,
    output: Path,
    data_dir: Path,
    version: str,
) -> dict:
    from transport import launch_offline
    import client as blood_client

    case_dir = output / case["id"]
    case_dir.mkdir(parents=True, exist_ok=True)
    info = launch_offline(
        {
            "data_dir": str(data_dir),
            "version": version,
            "width": DEFAULT_WIDTH,
            "height": DEFAULT_HEIGHT,
            "timeout": 120,
            "playground": True,
        }
    )
    stopped = False
    try:
        with blood_client.Client(info["session"]) as client:
            out_obs = client.request(
                "playground",
                name=case["gump"],
                x=case["x"],
                y=case["y"],
                value=0,
            )
            out_obs = client.request("hover", x=0, y=0)
            for step in case["setup"]:
                x, y = setup_point(case, step)
                op = step["op"]
                if op in ("hover_gump", "hover"):
                    out_obs = client.request("hover", x=x, y=y)
                elif op in ("click_gump", "click"):
                    out_obs = client.request("click", x=x, y=y)
                elif op in ("scroll_gump", "scroll"):
                    # Move over the target in a separate tick so ScrollArea sees
                    # the pointer under the wheel before the scroll event. The
                    # first debug wheel after a state change can be consumed by
                    # layout/focus settling, so retry once if nothing scrolled.
                    out_obs = client.request("hover", x=x, y=y)
                    before = _blood_scroll_signature(out_obs)
                    out_obs = client.request(
                        "scroll", x=x, y=y, button=step["button"], count=step["count"]
                    )
                    if _blood_scroll_signature(out_obs) == before:
                        out_obs = client.request("hover", x=x, y=y)
                        out_obs = client.request(
                            "scroll", x=x, y=y, button=step["button"], count=step["count"]
                        )
            obs = client.request("observe", layer="ui", tree=True, fresh=True)
            image = obs.get("_image")
            if image is None:
                raise RuntimeError("BloodUO observe returned no UI image")
            ui_path = case_dir / "blood.ui.png"
            image.save(ui_path)
            gump = _select_blood_gump(obs.get("nodes", []), case, obs)
            client.request("stop", tree=False)
            stopped = True
            return {
                "ui": ui_path,
                "gump": [
                    int(gump["x"]),
                    int(gump["y"]),
                    int(gump["w"]),
                    int(gump["h"]),
                ],
                "gump_type": str(gump.get("gump_type", "")),
                "type": str(gump.get("kind", "")),
                "nodes": len(obs.get("nodes", [])),
            }
    finally:
        if not stopped:
            try:
                with blood_client.Client(info["session"]) as client:
                    client.request("stop", tree=False)
            except Exception:
                pass


def load_rgba(path: Path) -> Image.Image:
    return Image.open(path).convert("RGBA")


def union_rect(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    x0 = min(a[0], b[0])
    y0 = min(a[1], b[1])
    x1 = max(a[0] + a[2], b[0] + b[2])
    y1 = max(a[1] + a[3], b[1] + b[3])
    return x0, y0, x1 - x0, y1 - y0


def clamp_rect(rect: tuple[int, int, int, int], width: int, height: int, margin: int = 4):
    x, y, w, h = rect
    x0 = max(0, x - margin)
    y0 = max(0, y - margin)
    x1 = min(width, x + w + margin)
    y1 = min(height, y + h + margin)
    return x0, y0, max(x0, x1), max(y0, y1)


def analyze_case(case: dict, classic: dict, blood: dict, output: Path) -> dict:
    case_dir = output / case["id"]
    a_full = load_rgba(classic["ui"])
    b_full = load_rgba(blood["ui"])
    if a_full.size != b_full.size:
        raise RuntimeError(f"UI layer size mismatch: Classic {a_full.size} vs Blood {b_full.size}")
    width, height = a_full.size
    classic_rect = tuple(classic["gump"])
    blood_rect = tuple(blood["gump"])
    bounds_match = classic_rect == blood_rect
    crop_rect = clamp_rect(
        union_rect(classic_rect, blood_rect), width, height, case["margin"]
    )
    if crop_rect[2] <= crop_rect[0] or crop_rect[3] <= crop_rect[1]:
        raise RuntimeError("target gump is completely outside the viewport")
    a_crop = a_full.crop(crop_rect)
    b_crop = b_full.crop(crop_rect)
    diff_crop, changed = gump_parity.diff_image(a_crop, b_crop, case["threshold"])
    if case["masks"]:
        draw = ImageDraw.Draw(diff_crop)
        for mx, my, mw, mh in case["masks"]:
            x0 = max(mx, crop_rect[0])
            y0 = max(my, crop_rect[1])
            x1 = min(mx + mw, crop_rect[2])
            y1 = min(my + mh, crop_rect[3])
            if x1 > x0 and y1 > y0:
                draw.rectangle(
                    (x0 - crop_rect[0], y0 - crop_rect[1], x1 - crop_rect[0] - 1, y1 - crop_rect[1] - 1),
                    fill=0,
                )
        changed = diff_crop.width * diff_crop.height - diff_crop.histogram()[0]
    _, full_changed = gump_parity.diff_image(a_full, b_full, case["threshold"])
    crop_area = max(1, a_crop.width * a_crop.height)

    a_crop.save(case_dir / "classic.crop.png")
    b_crop.save(case_dir / "blood.crop.png")
    diff_crop.save(case_dir / "diff.crop.png")
    a_prev = gump_parity.composite_black(a_crop)
    b_prev = gump_parity.composite_black(b_crop)
    d_prev = diff_crop.convert("RGB")
    strip = Image.new("RGB", (a_prev.width * 3, a_prev.height))
    strip.paste(a_prev, (0, 0))
    strip.paste(b_prev, (a_prev.width, 0))
    strip.paste(d_prev, (a_prev.width * 2, 0))
    strip.save(case_dir / "side-by-side.png")
    a_full.save(case_dir / "classic.ui.png")
    b_full.save(case_dir / "blood.ui.png")

    passed = bounds_match and changed <= case["allow_pixels"]
    reasons = []
    if not bounds_match:
        reasons.append("gump_bounds_mismatch")
    if changed > case["allow_pixels"]:
        reasons.append("ui_pixels_differ")
    return {
        "case": case["id"],
        "description": case["description"],
        "gump": case["gump"],
        "x": case["x"],
        "y": case["y"],
        "setup": case["setup"],
        "masks": case["masks"],
        "status": "pass" if passed else "fail",
        "passed": passed,
        "reasons": reasons,
        "bounds_match": bounds_match,
        "classic_gump": list(classic_rect),
        "blood_gump": list(blood_rect),
        "classic_type": classic.get("type", ""),
        "blood_type": blood.get("type", ""),
        "classic_gump_type": classic.get("gump_type", ""),
        "blood_gump_type": blood.get("gump_type", ""),
        "crop": list(crop_rect),
        "crop_pixels": crop_area,
        "changed_pixels": changed,
        "changed_percent": round(100.0 * changed / crop_area, 3),
        "full_ui_changed_pixels": full_changed,
        "threshold": case["threshold"],
        "allow_pixels": case["allow_pixels"],
        "images": {
            "classic": "classic.crop.png",
            "blood": "blood.crop.png",
            "diff": "diff.crop.png",
            "side_by_side": "side-by-side.png",
            "classic_ui": "classic.ui.png",
            "blood_ui": "blood.ui.png",
        },
    }


def blocked_result(case: dict, error: Exception) -> dict:
    return {
        "case": case["id"],
        "description": case.get("description", ""),
        "gump": case.get("gump", ""),
        "x": case.get("x", 0),
        "y": case.get("y", 0),
        "setup": case.get("setup", []),
        "masks": case.get("masks", []),
        "status": "blocked",
        "passed": False,
        "reasons": ["blocked"],
        "error": str(error),
        "bounds_match": False,
        "classic_gump": None,
        "blood_gump": None,
        "changed_pixels": None,
        "crop_pixels": None,
        "changed_percent": None,
        "threshold": case.get("threshold"),
        "allow_pixels": case.get("allow_pixels"),
        "images": {},
    }


def write_report(
    results: list[dict],
    output: Path,
    data_dir: Path,
    version: str,
    width: int,
    height: int,
) -> None:
    counts = {"pass": 0, "fail": 0, "blocked": 0}
    for row in results:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    doc = {
        "version": 1,
        "kind": "ui-state-parity",
        "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "client_version": version,
        "viewport": [width, height],
        "data_dir": str(data_dir),
        "passed": bool(results) and counts["fail"] == 0 and counts["blocked"] == 0,
        "counts": counts,
        "cases": results,
    }
    (output / "report.json").write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
    lines = [
        "<!doctype html><meta charset='utf-8'><title>BloodUO UI state parity</title>",
        "<style>body{font-family:system-ui,sans-serif;margin:24px;background:#111;color:#eee}"
        "table{border-collapse:collapse}td,th{border:1px solid #444;padding:8px;vertical-align:top}"
        "img{max-width:100%;image-rendering:pixelated}code{color:#9cf}"
        ".pass{color:#8f8}.fail{color:#f88}.blocked{color:#fc6}</style>",
        "<h1>BloodUO UI state parity</h1>",
        "<p>ClassicUO (left), BloodUO (middle), difference (right). "
        "Compared region is the target gump bounds plus the declared margin.</p>",
        "<table><tr><th>Case</th><th>Status</th><th>Changed</th><th>Preview</th></tr>",
    ]
    for row in results:
        case_id = html.escape(str(row["case"]))
        description = html.escape(str(row.get("description", "")))
        status = html.escape(row["status"])
        if row["status"] == "blocked":
            detail = html.escape(str(row.get("error", "")))
            preview = f"<pre>{detail}</pre>"
        else:
            detail = (
                f"{row['changed_pixels']} / {row['crop_pixels']} "
                f"({row['changed_percent']}%)<br>"
                f"bounds match: {row['bounds_match']}<br>"
                f"classic: {row['classic_gump']}<br>blood: {row['blood_gump']}"
            )
            preview = f"<img src='{case_id}/side-by-side.png' alt='{case_id}'>"
        masks = row.get("masks") or []
        mask_note = f"<br>masks: {html.escape(str(masks))}" if masks else ""
        lines.append(
            f"<tr><td><code>{case_id}</code><br>{description}</td>"
            f"<td class='{status}'>{status}</td><td>{detail}{mask_note}</td><td>{preview}</td></tr>"
        )
    lines.append("</table>")
    (output / "report.html").write_text("\n".join(lines) + "\n")
    with (output / "results.jsonl").open("w") as handle:
        for row in results:
            handle.write(json.dumps(row, sort_keys=True) + "\n")


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--data-dir",
        default=os.environ.get(
            "BLOODUO_DATA_DIR", str(Path.home() / "Downloads/Ultima Online Classic")
        ),
    )
    p.add_argument("--output", type=Path, default=ROOT / ".local-differential/ui-parity")
    p.add_argument(
        "--catalog",
        type=Path,
        action="append",
        default=[],
        help="JSON catalog file (repeatable; defaults to ui_cases.json)",
    )
    p.add_argument("--case", action="append", default=[], help="case id (repeatable)")
    p.add_argument("--list", action="store_true", help="list cases and exit")
    p.add_argument(
        "--validate-only",
        action="store_true",
        help="validate the catalog without launching a client",
    )
    p.add_argument("--threshold", type=int, default=None, help="override channel threshold")
    p.add_argument("--allow-pixels", type=int, default=None, help="override pixel budget")
    p.add_argument("--width", type=int, default=DEFAULT_WIDTH)
    p.add_argument("--height", type=int, default=DEFAULT_HEIGHT)
    p.add_argument("--client-version", default=DEFAULT_VERSION)
    p.add_argument("--rebuild", action="store_true", help="rebuild the ClassicUO differential harness")
    return p


def load_selected_cases(args) -> dict:
    paths = args.catalog or [DEFAULT_CASES]
    cases: dict = {}
    for path in paths:
        cases = load_cases(Path(path).expanduser().resolve(), cases)
    selected = {}
    names = args.case or list(cases)
    unknown = [name for name in names if name not in cases]
    if unknown:
        raise ValueError(f"unknown case(s): {', '.join(unknown)}")
    for name in names:
        case = dict(cases[name])
        if args.threshold is not None:
            if not 0 <= args.threshold <= 255:
                raise ValueError("threshold must be in 0..255")
            case["threshold"] = args.threshold
        if args.allow_pixels is not None:
            if args.allow_pixels < 0:
                raise ValueError("allow-pixels must be non-negative")
            case["allow_pixels"] = args.allow_pixels
        selected[name] = case
    return selected


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        cases = load_selected_cases(args)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"Cannot load UI parity catalog: {error}", file=sys.stderr)
        return 2
    if args.list:
        for case_id, case in cases.items():
            print(f"{case_id}: {case['gump']} @ ({case['x']},{case['y']}) - {case['description']}")
        return 0
    if args.validate_only:
        print(f"ok: {len(cases)} UI parity case(s)")
        return 0
    if (args.width, args.height) != (DEFAULT_WIDTH, DEFAULT_HEIGHT):
        print(
            f"ClassicUO local replay is fixed at {DEFAULT_WIDTH}x{DEFAULT_HEIGHT}; "
            f"pass --width {DEFAULT_WIDTH} --height {DEFAULT_HEIGHT}",
            file=sys.stderr,
        )
        return 2
    data_dir = Path(args.data_dir).expanduser().resolve()
    if not (data_dir / "tiledata.mul").is_file():
        print(f"UO data directory missing tiledata.mul: {data_dir}", file=sys.stderr)
        return 2
    try:
        dotnet = gump_parity.find_dotnet()
        ensure_classic_binary(dotnet, args.rebuild)
    except Exception as error:
        print(f"Cannot prepare ClassicUO harness: {error}", file=sys.stderr)
        return 2

    output = args.output.expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    results = []
    for case_id, case in cases.items():
        print(f"RUN {case_id}: {case['gump']}", flush=True)
        try:
            classic = run_classic(case, output, data_dir, args.client_version, dotnet)
            blood = run_blood(case, output, data_dir, args.client_version)
            row = analyze_case(case, classic, blood, output)
        except Exception as error:
            row = blocked_result(case, error)
        results.append(row)
        if row["status"] == "blocked":
            print(f"BLOCKED {case_id}: {row.get('error')}")
        else:
            print(
                f"{row['status'].upper()} {case_id}: {row['changed_pixels']} changed / "
                f"{row['crop_pixels']} ({row['changed_percent']}%) "
                f"bounds={row['bounds_match']}"
            )
    write_report(results, output, data_dir, args.client_version, args.width, args.height)
    print(f"report: {output / 'report.html'}")
    return 0 if all(row["status"] == "pass" for row in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
