"""Differential testing with a private ModernUO capture and server-free replay."""

import argparse
import hashlib
import json
import math
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from modernuo import HOME, PIN, ROOT, running, setup
import observations
import parity
import scenarios
import server_setups
import visual

TOOLS = ROOT / "tools/blooduo"
sys.path.insert(0, str(TOOLS))
VERSION = "7.0.118.46"
DOTNET = Path.home() / ".dotnet/dotnet"
DLL = ROOT / "reference/ClassicUO/bin/Differential/net10.0/cuo.dll"


def classic(
    data,
    output,
    source=None,
    seconds=0,
    roles=None,
    roles_file=None,
    roles_watch=None,
    script=None,
):
    output.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, DOTNET_ROOT=str(DOTNET.parent))
    watcher_stop = watcher_thread = None
    with (
        tempfile.TemporaryDirectory(dir=HOME) as profile,
        (output / "classic.log").open("w") as log,
    ):
        if roles_watch is not None:
            outcome_path, mapper = roles_watch
            roles_path = Path(profile) / "roles.json"
            stop = threading.Event()
            last = [None]

            def poll_roles():
                try:
                    doc = json.loads(Path(outcome_path).read_text())
                except (OSError, ValueError):
                    return
                raw = doc.get("roles") if isinstance(doc, dict) else None
                try:
                    mapped = mapper(raw or {}, doc)
                except Exception:  # noqa: BLE001 - wait for a complete outcome
                    return
                if not mapped or mapped == last[0]:
                    return
                temp = roles_path.with_suffix(".tmp")
                temp.write_text(json.dumps(mapped, sort_keys=True))
                os.replace(temp, roles_path)
                last[0] = mapped

            def watch():
                while not stop.is_set():
                    poll_roles()
                    stop.wait(0.05)

            watcher_stop = stop
            watcher_thread = threading.Thread(target=watch, daemon=True)
            watcher_thread.start()
        elif roles:
            roles_path = Path(profile) / "roles.json"
            roles_path.write_text(json.dumps(roles, sort_keys=True))
            # Passed to both live capture and offline classic replay.
        elif roles_file:
            roles_path = Path(roles_file)
        else:
            roles_path = None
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
            if script:
                cmd += ["--local-script", str(script)]
        else:
            cmd += ["--local-replay", source]
        if roles_path is not None:
            cmd += ["--local-roles", str(roles_path)]
        try:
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
        finally:
            if watcher_stop is not None:
                watcher_stop.set()
            if watcher_thread is not None:
                watcher_thread.join(timeout=2)
    return [
        json.loads(line) for line in (output / "frames.jsonl").read_text().splitlines()
    ]


TRACE_ROW_LIMIT = 2048
TRACE_ROTATE_ROWS = 512


def trace_rotation_needed(row_count, projected_rows=0):
    """True when the bounded Blood trace should rotate before it can overflow."""
    return row_count > 0 and row_count + max(0, projected_rows) >= TRACE_ROTATE_ROWS


def trace_stable(obs, state):
    """True when `record_begin` accepts a fresh trace at this checkpoint."""
    return (
        not state.get("held")
        and not state.get("targeting")
        and not (state.get("target") or {}).get("active")
        and not obs.get("held_item")
        and not obs.get("dragging")
        and not obs.get("target_cursor")
    )


def trace_frame_projection(steps, events):
    """Conservative upper bound for trace rows added by one frame."""
    ticks = sum(1 for duration in steps if int(duration) > 0)
    return ticks * 2 + len(events) * 4


def needs_pre_input_image(frames, pos, steps, step_index):
    """A final zero-duration input step follows the last rendered frame."""
    if step_index != len(steps) - 1 or steps[step_index] != 0:
        return False
    if frames[pos]["image"]:
        return True
    if pos + 1 == len(frames):
        return False
    following = frames[pos + 1]
    return (
        following["image"]
        and following.get("delta") == 0
        and following.get("steps") == [0]
        and not following["events"]
    )


def blood(data, output, frames, roles=None):
    import client
    from fixtures import fixture
    from recording.normalize import AliasTable, normalize_action, normalize_ui
    from recording.transport import launch_offline

    class Identities(AliasTable):
        def alias_for(self, serial, **kwargs):
            value = int(serial or 0)
            alias = self.by_serial.get(value)
            if alias is None:
                alias = self.by_serial.get(value & 0x7FFFFFFF)
            return alias if alias is not None else (f"serial-{value:08x}" if value else None)

    aliases = Identities()
    role_map = observations.normalize_roles(roles or {})
    for role, serial in role_map.items():
        aliases.bind(role, serial)
    resolver = observations.RoleResolver(role_map)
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
        with client.Client(info["session"]) as c:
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
            seen = 0
            trace_row_count = 0
            blob = bytearray()
            previous_state = None
            previous_obs = None
            event_count = 0

            def flush():
                if blob:
                    send("queue_packet", packet=list(blob), tree=False, events=False)
                    blob.clear()

            def trace_actions(report):
                nonlocal seen
                if report["overflow"]:
                    raise RuntimeError("Blood trace overflow")
                out = []
                for r in report["rows"][seen:]:
                    if r["kind"] != "outgoing" or r["packet_id"] == 0x73:
                        continue
                    if r.get("op") == "gump_reply":
                        action = observations.canonical_action(
                            r, aliases.alias_for, normalize_action
                        )
                    else:
                        action = normalize_action(r, aliases)
                    # The native capture translator ignores outgoing packets
                    # outside its allowlist; do not surface Blood diagnostics
                    # for those same packets as action differences.
                    if action.get("action") == "unsupported":
                        continue
                    out.append(action)
                seen = len(report["rows"])
                return out

            def rotate_trace(accumulated):
                nonlocal seen, trace_row_count
                # The private trace is bounded to 2048 rows and records both
                # an advance and a flush row per tick. Rotate the trace at a
                # stable checkpoint while actions are accumulated by this
                # runner, preserving the same ordered action stream without
                # overflowing.
                end_result = c.request("record_end", tree=False, events=False)
                if end_result.get("error"):
                    raise RuntimeError(f"record_end: {end_result['error']}")
                final_trace = send("record_drain", tree=False, events=False)["recording"]
                accumulated.extend(trace_actions(final_trace))
                begin_result = c.request("record_begin", tree=False, events=False)
                if begin_result.get("error"):
                    raise RuntimeError(f"record_begin: {begin_result['error']}")
                # recording.begin() resets the trace row list.
                seen = 0
                trace_row_count = 0

            drawn_image = None
            for pos, frame in enumerate(frames):
                steps = [int(duration) for duration in (frame.get("steps") or [])]
                if not steps:
                    steps = [0]
                events_by_step = {}
                for event in frame["events"]:
                    step = int(event.get("step", 0) or 0)
                    if step < 0:
                        step = 0
                    if step >= len(steps):
                        step = len(steps) - 1
                    events_by_step.setdefault(step, []).append(event)
                synthetic_zero = (
                    len(steps) == 1
                    and steps[0] == 0
                    and frame.get("delta", -1) == 0
                    and not frame["events"]
                )
                actions = []
                projected_rows = (
                    0
                    if synthetic_zero
                    else trace_frame_projection(steps, frame["events"])
                )
                if (
                    tracing
                    and previous_state is not None
                    and previous_obs is not None
                    and trace_stable(previous_obs, previous_state)
                    and trace_rotation_needed(trace_row_count, projected_rows)
                ):
                    rotate_trace(actions)
                if not synthetic_zero:
                    drawn_image = None
                    deferred_pending = False

                    def send_ticks(durations):
                        nonlocal deferred_pending
                        deltas = [duration for duration in durations if duration > 0]
                        if not deltas and deferred_pending:
                            deltas = [0]
                        if deltas:
                            if blob:
                                flush()
                            send(
                                "step",
                                tick_deltas=deltas,
                                tree=False,
                                events=False,
                            )
                            deferred_pending = False

                    last_step = 0
                    for step_index in sorted(events_by_step):
                        events = events_by_step[step_index]
                        packet_only = all("packet" in event for event in events)
                        if packet_only:
                            # Packets arrive during ClassicUO's Update after the
                            # step clock advances but before the scene/world update;
                            # queue them for the step tick where they were recorded.
                            if step_index > last_step:
                                send_ticks(steps[last_step:step_index])
                            for event in events:
                                packet = bytes.fromhex(event["packet"])
                                if len(blob) + len(packet) > 65535:
                                    flush()
                                blob.extend(packet)
                            if blob:
                                send(
                                    "queue_packet_deferred",
                                    packet=list(blob),
                                    tree=False,
                                    events=False,
                                )
                                blob.clear()
                            deferred_pending = True
                            last_step = step_index
                            continue
                        if step_index > last_step:
                            send_ticks(steps[last_step:step_index])
                        # ProcessScript runs after Draw. Preserve that image before
                        # applying the trailing input, then observe state afterward.
                        # A synthetic trigger row can reuse this draw even when
                        # the input row itself did not request an image.
                        if needs_pre_input_image(frames, pos, steps, step_index):
                            drawn_image = send(
                                "observe", tree=False, events=False, fresh=True, layer="full"
                            )["_image"]
                        input_applied = False
                        for event in events:
                            if "packet" in event:
                                packet = bytes.fromhex(event["packet"])
                                if len(blob) + len(packet) > 65535:
                                    flush()
                                blob.extend(packet)
                            elif event["op"] in ("keydown", "keyup"):
                                flush()
                                send(
                                    event["op"],
                                    key=event["key"],
                                    tree=False,
                                    events=False,
                                )
                                send("flush_input", tree=False, events=False)
                                input_applied = True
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
                                send("flush_input", tree=False, events=False)
                                input_applied = True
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
                                # ClassicUO handles pointer events immediately in SDL
                                # event routing; UI item pickup is deferred internally
                                # until the next update pass.
                                send("flush_input", tree=False, events=False)
                                input_applied = True
                        # A scripted input at a zero-duration trailing interval
                        # occurs after the draw; ClassicUO replay skips its Update.
                        if input_applied and steps[step_index] == 0:
                            last_step = step_index + 1
                        else:
                            last_step = step_index
                    if last_step < len(steps):
                        send_ticks(steps[last_step:])
                trace = None
                if tracing:
                    trace = send("record_drain", tree=False, events=False)["recording"]
                    trace_row_count = len(trace["rows"])
                    actions.extend(trace_actions(trace))
                obs = send(
                    "observe",
                    tree=True,
                    entities=True,
                    fresh=True,
                    **({"layer": "full"} if frame["image"] and drawn_image is None else {}),
                )
                # Blood's debug entity JSON names the max-health field
                # `hits_max`; canonical observations use `max_hits`.
                for entity in obs.get("entities") or []:
                    if (
                        isinstance(entity, dict)
                        and "hits_max" in entity
                        and "max_hits" not in entity
                    ):
                        entity["max_hits"] = entity["hits_max"]
                obs_events = obs.get("events") or []
                if obs_events:
                    event_count = max(event_count, max(int(e.get("seq", 0) or 0) for e in obs_events))
                player = obs.get("player") or {}
                active = obs["screen"] == "in-game"
                if active and not tracing:
                    if player.get("serial"):
                        aliases.bind("player", int(player["serial"]))
                        resolver._bind("player", int(player["serial"]))
                    send("record_begin", tree=False, events=False)
                    tracing = True
                    trace_row_count = 0
                state = observations.state_from_blood(obs, resolver, width=640, height=480)
                if (
                    tracing
                    and trace is not None
                    and trace_rotation_needed(trace_row_count)
                    and trace_stable(obs, state)
                ):
                    rotate_trace(actions)
                if frame["image"]:
                    if drawn_image is None:
                        drawn_image = obs["_image"]
                    drawn_image.save(output / f"{frame['index']}.png")
                manual = list(frame.get("manual_triggers") or [])
                trigger_evidence = visual.detect_triggers(previous_state, state, manual)
                previous_state = state
                row = {
                    "index": frame["index"],
                    "active": active,
                    "state": state,
                    "image": bool(frame["image"]),
                    "actions": actions,
                    "triggers": [t["trigger"] for t in trigger_evidence],
                    "trigger_evidence": trigger_evidence,
                }
                if manual:
                    row["manual_triggers"] = manual
                rows.append(row)
                previous_obs = obs
                previous_state = state
            send("stop", tree=False)
    finally:
        child = client.CHILDREN.pop(info["session"], None)
        if child and child.poll() is None:
            child.terminate()
            child.wait(timeout=10)
    visual.annotate_visual_rows(rows)
    with (output / "frames.jsonl").open("w") as log:
        for row in rows:
            log.write(json.dumps(row) + "\n")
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
    schemas = set()
    for i, row in enumerate(rows):
        if row["index"] != i or not 0 <= row["delta"] <= 120000:
            raise ValueError("Invalid checkpoint sequence")
        if (
            not row["steps"]
            or any(t < 0 for t in row["steps"])
            or sum(row["steps"]) != row["delta"]
        ):
            raise ValueError("Invalid simulation clock")
        if "observation_version" in row and row["observation_version"] != observations.OBSERVATION_VERSION:
            raise ValueError("Unsupported observation version")
        state = row.get("state")
        if not isinstance(state, dict):
            raise ValueError("Invalid observation state")
        if "schema" in state:
            if state["schema"] != observations.OBSERVATION_VERSION:
                raise ValueError("Unsupported observation schema")
            schemas.add(observations.OBSERVATION_VERSION)
        else:
            schemas.add(observations.LEGACY_VERSION)
        if "triggers" in row and (
            not isinstance(row["triggers"], list)
            or any(t not in observations.TRIGGER_NAMES for t in row["triggers"])
        ):
            raise ValueError("Invalid trigger list")
        if "visual" in row and not isinstance(row["visual"], dict):
            raise ValueError("Invalid visual checkpoint metadata")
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
    if len(schemas) > 1:
        raise ValueError("Mixed observation schema versions")
    if observations.OBSERVATION_VERSION in schemas:
        issues = visual.validate_visual_capture(rows)
        if issues:
            raise ValueError(f"Invalid visual checkpoint: {issues[0]}")
    if elapsed > 120000:
        raise ValueError("Capture exceeds two minutes")
    return rows


def _has_difference(diffs, name, index):
    return any(d["index"] == index and d["field"] == name for d in diffs)


def _comparable_state_value(key, value):
    """Drop harness/UI presentation fields that are not gameplay parity.

    Required-field validation still checks that these observations were
    captured; semantic comparison keeps gump identity and viewport dimensions
    while ignoring the OS pointer default and renderer-specific gump geometry.
    """
    if key == "view" and isinstance(value, dict):
        return {k: v for k, v in value.items() if k not in ("pointer_x", "pointer_y")}
    if key == "gumps" and isinstance(value, list):
        projected = []
        for item in value:
            if isinstance(item, dict):
                projected.append(
                    {
                        k: item[k]
                        for k in ("gump_type", "serial")
                        if k in item
                    }
                )
        return sorted(
            projected,
            key=lambda entry: (str(entry.get("gump_type")), str(entry.get("serial"))),
        )
    return value


def compare_frames(
    expected,
    actual,
    *,
    reference,
    required_fields=None,
    checks=None,
):
    if not expected or len(expected) != len(actual):
        raise ValueError("Missing or extra checkpoints")
    diffs = []
    for a, b in zip(expected, actual, strict=True):
        if a["index"] != b["index"]:
            raise ValueError("Out-of-order checkpoint")
        index = a["index"]
        if a.get("active") != b.get("active"):
            diffs.append(
                {
                    "index": index,
                    "field": "active",
                    "expected": a.get("active"),
                    "actual": b.get("active"),
                }
            )
        if required_fields is None:
            requirements = [f"state.{key}" for key in a.get("state", {})]
        else:
            requirements = list(required_fields)
        requirements.extend(observations.requirements_for_checkpoint(checks, index))
        seen = set()
        for path in requirements:
            if path in seen:
                continue
            seen.add(path)
            name = observations.field_name(path)
            in_expected = observations.has_field(a, path)
            in_actual = observations.has_field(b, path)
            if not in_expected:
                diffs.append(
                    {
                        "index": index,
                        "field": name,
                        "expected": None,
                        "actual": observations.get_field(b, path),
                        "reason": "missing_required_field",
                        "missing": "expected",
                        "blocked": True,
                    }
                )
            elif not in_actual:
                diffs.append(
                    {
                        "index": index,
                        "field": name,
                        "expected": observations.get_field(a, path),
                        "actual": None,
                        "reason": "missing_required_field",
                        "missing": "actual",
                        "blocked": True,
                    }
                )
        fields = {}
        b_state = b.get("state") or {}
        for key, value in (a.get("state") or {}).items():
            if _has_difference(diffs, key, index) or any(
                d["index"] == index
                and (d["field"].startswith(key + ".") or d["field"].startswith(key + "["))
                for d in diffs
            ):
                continue
            if key not in b_state:
                diffs.append(
                    {
                        "index": index,
                        "field": key,
                        "expected": value,
                        "actual": None,
                        "reason": "missing_field",
                        "missing": "actual",
                        "blocked": True,
                    }
                )
            else:
                fields[key] = (
                    _comparable_state_value(key, value),
                    _comparable_state_value(key, b_state[key]),
                )
        # Blood starts its outgoing trace only once world entry is complete.
        if reference or (index and expected[index - 1]["active"]):
            if "actions" not in b:
                if not _has_difference(diffs, "actions", index):
                    diffs.append(
                        {
                            "index": index,
                            "field": "actions",
                            "expected": a.get("actions", []),
                            "actual": None,
                            "reason": "missing_field",
                            "missing": "actual",
                            "blocked": True,
                        }
                    )
            else:
                fields["actions"] = (a.get("actions", []), b.get("actions", []))
        for key in ("triggers", "trigger_evidence", "visual"):
            if key not in a:
                continue
            if key not in b:
                if not _has_difference(diffs, key, index):
                    # Trigger/visual metadata are scenario evidence, not
                    # required @state@ observation fields: a checkpoint shift is
                    # a mismatch to classify, not a blocked check.
                    diffs.append(
                        {
                            "index": index,
                            "field": key,
                            "expected": a.get(key),
                            "actual": None,
                        }
                    )
            else:
                fields[key] = (a.get(key), b.get(key))
        for key, (left, right) in fields.items():
            if left != right:
                diffs.append(
                    {
                        "index": index,
                        "field": key,
                        "expected": left,
                        "actual": right,
                    }
                )
    return diffs


def report(
    source,
    output,
    rows,
    actual,
    *,
    reference,
    required_fields=None,
    checks=None,
    visual_checks=None,
    expected_triggers=None,
    roles=None,
    observation_format=None,
    baseline=None,
):
    from html import escape

    diffs = compare_frames(
        rows,
        actual,
        reference=reference,
        required_fields=required_fields,
        checks=checks,
    )
    visual_doc = visual.visual_report(
        rows,
        actual,
        source,
        output,
        visual_checks=visual_checks,
        expected_triggers=expected_triggers,
        roles=roles,
    )
    images = visual_doc["images"]
    analysis = None
    if not reference and baseline is not None:
        analysis = parity.analyze(visual_doc, rows, output, baseline)
    panels = []
    for entry in images:
        if entry.get("visual_id"):
            continue
        i = entry["index"]
        if not entry.get("expected_image") or not entry.get("actual_image"):
            continue
        panels.append(
            f"<h2 id='frame-{i}'>Checkpoint {i} · {entry.get('changed_pixels')} changed pixels</h2>"
            f'<img src="{escape(str(entry["expected_image"]))}">'
            f'<img src="{escape(str(entry["actual_image"]))}">'
            f'<img src="{escape(str(entry["diff_image"]))}">'
        )
    missing_fields = any(
        d.get("reason") in ("missing_required_field", "missing_field")
        for d in diffs
    )
    blocked = bool(
        missing_fields
        or visual_doc.get("visual_status") == "blocked"
        or visual_doc.get("issues")
    )
    flagged = visual_doc.get("visual_status") == "flagged"
    if blocked:
        status = "blocked"
    elif diffs or flagged:
        status = "mismatch"
    else:
        status = "match"
    doc = {
        "status": status,
        "checkpoints": len(rows),
        "differences": diffs,
        "first_difference": diffs[0] if diffs else None,
        "visual_analysis": analysis,
        "visual_review": images,
        "visual_checkpoints": visual_doc["checkpoints"],
        "visual_checks": visual_doc["checks"],
        "visual_issues": visual_doc["issues"],
        "triggers_fired": visual_doc["triggers_fired"],
        "trigger_names": visual_doc["trigger_names"],
        "missing_expected_triggers": visual_doc["missing_expected_triggers"],
        "visual_status": visual_doc["visual_status"],
        "certified": visual_doc["certified"],
        "visual_parity_certified": visual_doc["visual_parity_certified"],
        "review_required": visual_doc["review_required"],
        "review_required_indices": visual_doc["review_required"],
        "visual_review_required": bool(visual_doc["review_required"]),
        "state_match_certifies_visual": False,
        "observation_format": observation_format or observations.observation_format(rows),
        "roles": observations.normalize_roles(roles or {}),
        "blocked": blocked,
    }
    if analysis:
        parity.guide(output, doc)
    write(output / "report.json", doc)
    headline = "state match · visual review pending" if status == "match" and doc["visual_review_required"] else status
    title = (
        "ClassicUO offline validation" if reference else "BloodUO offline comparison"
    )
    (output / "report.html").write_text(
        '<!doctype html><meta charset="utf-8"><style>body{font:16px system-ui;margin:3vw}'
        "img{width:32%;margin-right:1%}pre{white-space:pre-wrap}</style>"
        f"<title>{title}</title><h1>{title}</h1><p>{headline} · {len(rows)} checkpoints · "
        f"{len(diffs)} state and action differences · visual {escape(visual_doc['visual_status'])}</p>"
        "<p>Captured ClassicUO, offline result and pixel difference. Images are for review. "
        "Automated visual checks are separate from state comparison; a state match never certifies visual parity.</p>"
        + parity.render(analysis, images)
        + visual.render_visual_html(visual_doc)
        + "".join(panels)
        + "<pre>"
        + escape(json.dumps(diffs, indent=2))
        + "</pre>"
    )
    print(
        f"{title} — {headline}, {len(rows)} checkpoints. {output / 'report.html'}",
        flush=True,
    )
    return status == "match"


def revision():
    return subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()


def _load_roles(path):
    if not path:
        return {}
    return observations.normalize_roles(json.loads(Path(path).read_text()))


def _capture_bytes(path):
    total = 0
    for root, _dirs, files in os.walk(path):
        for filename in files:
            try:
                total += (Path(root) / filename).stat().st_size
            except OSError:
                pass
    return total


def clean_captures(names=(), *, all_captures=False, dry_run=False):
    """Delete generated private capture/reference/report directories.

    Scenario definitions, setup templates, scripts and tests remain in Git;
    recordings under ``.local-differential/captures`` are regeneratable local
    artifacts (each validated scenario is tens of MB of images and reports).
    """
    root = (HOME / "captures").resolve()
    targets = []
    if all_captures:
        if root.is_dir():
            targets = sorted(path for path in root.iterdir() if path.is_dir())
    else:
        if not names:
            raise ValueError("Specify capture names or --all")
        for name in names:
            if (
                not name
                or name in (".", "..")
                or not name.isascii()
                or not name.replace("-", "").replace("_", "").isalnum()
            ):
                raise ValueError(f"Invalid capture name: {name!r}")
            path = (root / name).resolve()
            if path.parent != root:
                raise ValueError(f"Capture escapes captures directory: {name!r}")
            if not path.exists():
                raise ValueError(f"Unknown capture: {name}")
            if not path.is_dir() or path.is_symlink():
                raise ValueError(f"Capture is not a directory: {name}")
            targets.append(path)
    removed = []
    for path in targets:
        size = _capture_bytes(path)
        if not dry_run:
            shutil.rmtree(path)
        removed.append({"name": path.name, "bytes": size, "path": str(path)})
    return removed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="cmd", required=True)
    subs.add_parser("setup", help="build ModernUO and the test-only ClassicUO client")
    subs.add_parser("recurring", help="list recurring visual differences across scored runs")
    rescore = subs.add_parser("rescore", help="rebuild a saved Blood report without replay")
    rescore.add_argument("name")
    rescore.add_argument("run", help="blood-<timestamp> directory name")
    clean = subs.add_parser(
        "clean",
        help="delete generated private captures, references and Blood reports",
    )
    clean.add_argument("names", nargs="*")
    clean.add_argument(
        "--all",
        dest="all_captures",
        action="store_true",
        help="delete every capture directory under .local-differential/captures",
    )
    clean.add_argument(
        "--dry-run",
        action="store_true",
        help="report what would be deleted without removing files",
    )
    for name, help_text in {
        "record": "record against loopback ModernUO, stop it and validate offline",
        "test": "replay a validated recording in BloodUO alone",
        "validate": "check the recording against offline ClassicUO",
        "smoke": "verify world entry, self-replay and BloodUO replay",
    }.items():
        sub = subs.add_parser(name, help=help_text)
        sub.add_argument("name", nargs="?" if name in ("smoke", "record") else None)
        sub.add_argument(
            "--roles",
            help="JSON mapping of stable roles to serials (setup/bootstrap metadata)",
        )
        if name in ("record", "smoke"):
            sub.add_argument(
                "--setup",
                help="local ModernUO setup selector (e.g. 01, 02, 06, 09, 13, 21)",
            )
            sub.add_argument(
                "--expect-trigger",
                action="append",
                default=[],
                help="required visual trigger name (repeatable)",
            )
            sub.add_argument(
                "--checks",
                help="JSON scenario/check metadata (required_fields, visual checks)",
            )
        if name in ("test", "smoke"):
            sub.add_argument(
                "--runs",
                type=int,
                default=1,
                choices=range(1, 5),
                metavar="1..4",
                help="number of fresh offline BloodUO runs (default: 1)",
            )
        if name == "record":
            sub.add_argument(
                "--seconds",
                type=int,
                choices=range(1, 121),
                metavar="1..120",
                help="stop automatically after world entry (default: Return in the terminal)",
            )
            sub.add_argument(
                "--script",
                help="deterministic JSON live input script (pointer/keys/scroll/trigger)",
            )
            sub.add_argument(
                "--scenario",
                help="first-six scenario ID (01, 02, 06, 09, 13, 21); implies settings and artifacts",
            )
            sub.add_argument(
                "--variant",
                help="scenario variant (required for 02 unless only one exists)",
            )
    args = parser.parse_args()
    os.umask(0o077)
    if args.cmd == "recurring":
        print(json.dumps(parity.recurring(HOME / "captures"), indent=2))
        return 0
    if args.cmd == "clean":
        removed = clean_captures(
            args.names,
            all_captures=args.all_captures,
            dry_run=args.dry_run,
        )
        total = sum(item["bytes"] for item in removed)
        for item in removed:
            print(
                f"{'Would remove' if args.dry_run else 'Removed'} "
                f"{item['name']} ({item['bytes'] / (1024 * 1024):.1f} MiB)"
            )
        print(f"{len(removed)} capture(s), {total / (1024 * 1024):.1f} MiB")
        return 0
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
                "reference/ClassicUO/src/ClassicUO.Client",
                "-c",
                "Debug",
                "-p:BloodUoDiffHarness=true",
                "-p:BloodUoLocalLab=true",
            ],
            cwd=ROOT,
            check=True,
        )
        return 0

    scenario_ctx = None
    if args.cmd == "record" and getattr(args, "scenario", None):
        scenario_ctx = scenarios.resolve(args.scenario, getattr(args, "variant", None))
        if getattr(args, "setup", None) is None:
            args.setup = scenario_ctx["setup_id"]
        elif str(args.setup) != scenario_ctx["setup_id"]:
            raise ValueError(
                f"scenario {scenario_ctx['scenario_id']} uses setup {scenario_ctx['setup_id']}, not {args.setup}"
            )
        if not getattr(args, "name", None):
            args.name = f"{scenario_ctx['scenario_id']}-{scenario_ctx['variant']}"
        if getattr(args, "seconds", None) is None:
            args.seconds = scenario_ctx["seconds"]
    elif args.cmd == "record" and not args.name:
        raise ValueError("record needs a name or --scenario")
    name = args.name or f"smoke-{time.time_ns()}"
    if not name.isascii() or not name.replace("-", "").replace("_", "").isalnum():
        raise ValueError(
            "Use a local name with letters, digits, underscores and hyphens"
        )
    case = HOME / "captures" / name
    source = case / "capture"
    manifest = case / "manifest.json"
    marker = case / "validated.json"
    supplied_roles = _load_roles(getattr(args, "roles", None))
    supplied_checks = (
        json.loads(Path(args.checks).read_text())
        if getattr(args, "checks", None)
        else {}
    )
    check_meta = (
        supplied_checks.get("observations")
        if isinstance(supplied_checks, dict)
        and isinstance(supplied_checks.get("observations"), dict)
        else supplied_checks
    )
    if not supplied_roles and isinstance(check_meta, dict) and check_meta.get("roles"):
        supplied_roles = observations.normalize_roles(check_meta.get("roles"))
    if args.cmd in ("record", "smoke"):
        case.mkdir(parents=True, exist_ok=False)
        print(f"Recording {name} to {case}", flush=True)
        setup_id = getattr(args, "setup", None)
        setup_outcome = None
        scenario_script = None
        script_path = None
        explicit_script = getattr(args, "script", None)
        if explicit_script:
            script_path = Path(explicit_script).expanduser().resolve()
            scenario_script = json.loads(script_path.read_text())
            problems = scenarios.validate_script(scenario_script)
            if problems:
                raise ValueError("Invalid live script: " + "; ".join(problems))
        elif scenario_ctx is not None:
            scenario_script = scenarios.build_script(scenario_ctx, supplied_roles)
            script_path = case / "script.json"
            write(script_path, scenario_script)
        if setup_id is not None:
            server_setups.definition(setup_id)
            setup_outcome = server_setups.setup_paths(case)["outcome"]
        required_triggers = None
        if scenario_ctx is not None and setup_id is not None:
            required_triggers = scenarios.required_triggers_for(
                setup_id, scenario_ctx["variant"]
            )
        roles_watch = None
        if scenario_ctx is not None and setup_id is not None:
            def mapper(raw, doc=None, _setup=setup_id, _extra=supplied_roles):
                mapped = scenarios.map_roles(_setup, raw, extra=_extra)
                return scenarios.watch_payload(_setup, doc or {}, mapped)

            roles_watch = (setup_outcome, mapper)
        with running(
            data,
            setup_id=setup_id,
            outcome=setup_outcome,
            required_triggers=required_triggers,
        ):
            classic(
                data,
                source,
                seconds=2 if args.cmd == "smoke" else args.seconds or 0,
                roles=None if roles_watch is not None else supplied_roles,
                roles_file=(
                    setup_outcome
                    if setup_id is not None and roles_watch is None
                    else None
                ),
                roles_watch=roles_watch,
                script=script_path,
            )
        rows = read_capture(source)
        roles = dict(supplied_roles)
        setup_meta = None
        outcome = None
        case_doc = checks_doc = None
        if setup_id is not None:
            outcome = json.loads(setup_outcome.read_text())
            raw_setup_roles = outcome.get("roles") or {}
            setup_roles = observations.normalize_roles(raw_setup_roles)
            if scenario_ctx is not None:
                roles = scenarios.map_roles(setup_id, raw_setup_roles, extra=supplied_roles)
            else:
                roles = {**setup_roles, **supplied_roles}
            setup_meta = {
                "id": setup_id,
                "revision": server_setups.definition(setup_id)["revision"],
                "outcome": setup_outcome.name,
                "digest": digest(setup_outcome),
                "roles": setup_roles,
            }
            if scenario_ctx is not None:
                setup_meta["canonical_roles"] = roles
                case_doc, checks_doc = scenarios.write_artifacts(
                    case,
                    scenario_ctx,
                    outcome,
                    rows,
                    roles,
                    setup_meta=setup_meta,
                    script=scenario_script,
                )
        if "player" not in roles and rows and isinstance(rows[-1].get("state"), dict):
            serial = rows[-1]["state"].get("serial")
            if serial:
                roles["player"] = int(serial)
        obs_meta = {
            "version": observations.OBSERVATION_VERSION,
            "format": observations.OBSERVATION_FORMAT,
            "roles": roles,
            "aliases": roles,
            "required_fields": list(observations.DEFAULT_REQUIRED_FIELDS),
        }
        if scenario_ctx is not None:
            obs_meta["required_fields"] = list(scenario_ctx["required_fields"])
            obs_meta["expected_triggers"] = list(scenario_ctx["expected_triggers"])
            obs_meta["visual_checks"] = [
                {"id": check_id, "review_required": True}
                for check_id in scenario_ctx["visual_checks"]
            ]
        if supplied_checks:
            if isinstance(supplied_checks.get("observations"), dict):
                supplied_checks = supplied_checks["observations"]
            for key in ("checks", "visual_checks", "required_fields", "expected_triggers", "roles"):
                if key in supplied_checks:
                    obs_meta[key] = supplied_checks[key]
        expected = list(obs_meta.get("expected_triggers") or [])
        for trigger in getattr(args, "expect_trigger", []) or []:
            if trigger not in expected:
                expected.append(trigger)
        if expected:
            obs_meta["expected_triggers"] = expected
        manifest_doc = {
            "format": "modernuo-local-v1",
            "server": PIN,
            "client_version": VERSION,
            "revision": revision(),
            "client_build": digest(DLL),
            "viewport": [640, 480],
            "tiledata": digest(data / "tiledata.mul"),
            "files": inventory(source, rows),
            "observations": obs_meta,
        }
        if setup_meta is not None:
            manifest_doc["setup"] = setup_meta
        if case_doc is not None:
            for key in (
                "scenario_id",
                "variant",
                "setup_revision",
                "setup_verified",
                "triggers_fired",
                "missing_actors",
            ):
                manifest_doc[key] = case_doc.get(key)
        write(manifest, manifest_doc)
        write(case / "observations.json", obs_meta)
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
    obs_meta = meta.get("observations") if isinstance(meta.get("observations"), dict) else {}
    obs_format = observations.check_manifest_observation_compatibility(meta, rows)
    roles = observations.normalize_roles(obs_meta.get("roles") or supplied_roles)
    if "player" not in roles and rows and isinstance(rows[-1].get("state"), dict):
        serial = rows[-1]["state"].get("serial")
        if serial:
            roles["player"] = int(serial)
    required_fields = obs_meta.get("required_fields")
    if required_fields is None and obs_format == observations.OBSERVATION_FORMAT:
        required_fields = list(observations.DEFAULT_REQUIRED_FIELDS)
    checks = obs_meta.get("checks")
    visual_checks = obs_meta.get("visual_checks")
    if visual_checks is None and isinstance(supplied_checks, dict):
        visual_checks = supplied_checks.get("visual_checks")
    expected_triggers = obs_meta.get("expected_triggers")
    report_args = dict(
        required_fields=required_fields,
        checks=checks,
        visual_checks=visual_checks,
        expected_triggers=expected_triggers,
        roles=roles,
        observation_format=obs_format,
    )
    if args.cmd not in ("test", "rescore"):
        marker.unlink(missing_ok=True)
        if digest(DLL) != meta["client_build"]:
            raise ValueError("Rebuild the matching ClassicUO harness or record again")
        output = case / f"reference-{time.time_ns()}"
        actual = classic(data, output, source / "frames.jsonl", roles=roles)
        if not report(source, output, rows, actual, reference=True, **report_args):
            return 1
        write(marker, {"manifest": digest(manifest), "report": output.name})
        if args.cmd != "smoke":
            return 0
    if not marker.is_file() or json.loads(marker.read_text())["manifest"] != digest(
        manifest
    ):
        raise ValueError("This recording has no matching offline ClassicUO validation")
    reference_name = json.loads(marker.read_text()).get("report")
    if not (
        isinstance(reference_name, str)
        and reference_name.startswith("reference-")
        and reference_name[10:].isdecimal()
    ):
        raise ValueError("Invalid ClassicUO validation directory")
    report_args["baseline"] = case / reference_name
    if args.cmd == "rescore":
        if not args.run.startswith("blood-") or not args.run[6:].isdecimal():
            raise ValueError("Expected blood-<timestamp>")
        output = case / args.run
        if output.is_symlink() or not (output / "report.json").is_file():
            raise ValueError("Expected an existing Blood report")
        actual = [json.loads(line) for line in (output / "frames.jsonl").read_text().splitlines()]
        return 0 if report(source, output, rows, actual, reference=False, **report_args) else 1
    runs = int(getattr(args, "runs", 1) or 1)
    all_match = True
    for _ in range(runs):
        output = case / f"blood-{time.time_ns()}"
        actual = blood(data, output, rows, roles=roles)
        if not report(source, output, rows, actual, reference=False, **report_args):
            all_match = False
    return 0 if all_match else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:  # noqa: BLE001 - translate launch and transport failures to blocked status
        print(f"Blocked — {error}", file=sys.stderr)
        sys.exit(2)
