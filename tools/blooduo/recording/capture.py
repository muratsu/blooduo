"""Controlled post-login capture through the real offline client and recorder."""

from __future__ import annotations

import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

try:
    from .recorder import Recorder, default_compatibility
    from .replay import run_bundle
    from .transport import launch_offline
except ImportError:
    from recorder import Recorder, default_compatibility
    from replay import run_bundle
    from transport import launch_offline

import client as blooduo_client
from commands import execute as execute_command


def capture_drag(
    output_dir,
    *,
    data_dir: str | None = None,
    launcher=None,
    case_id: str = "captured-drag",
    report_dir=None,
):
    """Capture the shared drag-player interaction after a real fixture login.

    The recorder starts only after world entry at a stable boundary, saves a
    versioned bootstrap snapshot, then replays the bundle into a fresh offline
    session to verify restoration before returning.
    """
    output = Path(output_dir)
    info = launch_offline(
        {"width": 640, "height": 480, "timeout": 60, "data_dir": data_dir}
        if data_dir
        else {"width": 640, "height": 480, "timeout": 60},
        launcher=launcher,
    )
    try:
        with blooduo_client.Client(info["session"]) as c:
            try:
                execute_command(c, "fixture", {"name": "world"})
                obs = c.request(entities=True, tree=True)
                recorder = Recorder("world", width=640, height=480, max_rows=200)
                compatibility = default_compatibility(
                    obs, scale=1, zoom=1, data_dir=data_dir
                )
                recorder.start(c, compatibility=compatibility)
                recorder.queue_input(c, "pointer_down", 320, 202, "left")
                recorder.step(c)
                recorder.queue_input(c, "pointer_move", 485, 220)
                recorder.step(c)
                recorder.queue_input(c, "pointer_up", 485, 220, "left")
                recorder.step(c)
                recorder.checkpoint(c, "released")
                checks = [
                    {
                        "version": 1,
                        "checkpoint": "start",
                        "check": "pick_player",
                        "op": "pick",
                        "x": 320,
                        "y": 202,
                        "expected": "player",
                    },
                    {
                        "version": 1,
                        "checkpoint": "released",
                        "check": "player_bar_count",
                        "path": "ui.health_bar_count",
                        "expected": 1,
                    },
                    {
                        "version": 1,
                        "checkpoint": "released",
                        "check": "held_item",
                        "path": "input.held_item",
                        "expected": None,
                    },
                    {
                        "version": 1,
                        "checkpoint": "released",
                        "check": "pickup_requests",
                        "op": "action_count",
                        "action": "pick_up",
                        "expected": 0,
                    },
                    {
                        "version": 1,
                        "checkpoint": "released",
                        "check": "outgoing_actions",
                        "op": "actions",
                    },
                ]
                bundle = recorder.stop(
                    c, output, case_id=case_id, checks=checks
                )
            finally:
                try:
                    c.request("stop", tree=False, deadline=2)
                except Exception:
                    pass
    finally:
        child = blooduo_client.CHILDREN.pop(info["session"], None)
        if child is not None and child.poll() is None:
            try:
                child.terminate()
                child.wait(timeout=2)
            except Exception:
                pass
    replay = None
    if report_dir is not None:
        replay = run_bundle(output, report_dir, data_dir=data_dir, launcher=launcher)
    return bundle, replay
