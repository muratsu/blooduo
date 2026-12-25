"""Case 2: update player health at full, half and zero with a visible health bar."""

from __future__ import annotations

from adapter import ScenarioContext
from cases.common import CaseSpec, TimelineBuilder, chk, open_player_bar, pick_world, present_start


def setup(ctx: ScenarioContext) -> None:
    from adapter import Blocked

    obs = ctx.client.request()
    player = obs.get("player")
    if not player or not player.get("serial"):
        raise Blocked("PRECONDITION_PLAYER_MISSING")
    ctx.state["player_serial"] = player["serial"]
    # Derive a valid player subject pixel from the live frame.
    point = None
    for candidate in ((320, 202), (320, 220), (320, 230)):
        world = pick_world(ctx, candidate[0], candidate[1])
        if world and world.get("serial") == player["serial"]:
            point = candidate
            break
    if point is None:
        raise Blocked("PRECONDITION_PLAYER_PIXEL_MISSING")
    ctx.state["player_point"] = list(point)
    end = (485, 220)
    bar = open_player_bar(ctx, point, end)
    track = None
    for node in obs.get("nodes", []):
        pass
    live = ctx.client.request()
    for node in live.get("nodes", []):
        if (
            node.get("parent") == bar["id"]
            and node.get("kind") == "GumpPicWithWidth"
            and node.get("graphic") == 0x0806
            and node.get("visible")
        ):
            track = node
            break
    if track is None:
        raise Blocked("PRECONDITION_HEALTH_TRACK_MISSING")
    ctx.state["track_rect"] = [track["x"], track["y"], track["w"], track["h"]]
    ctx.probe_points = [
        tuple(point),
        tuple(end),
        (bar["x"] + bar["w"] // 2, bar["y"] + bar["h"] // 2),
        (track["x"] + track["w"] // 2, track["y"] + track["h"] // 2),
    ]
    present_start(ctx, probe_points=ctx.probe_points)


def build_timeline(ctx: ScenarioContext) -> list[dict]:
    b = TimelineBuilder()
    b.health("player", 1000, 1000, checkpoints=["full"])
    b.health("player", 1000, 500, checkpoints=["half"])
    b.health("player", 1000, 0, checkpoints=["zero"])
    b.health("player", 1000, 500, checkpoints=["half_again"])
    b.health("player", 1000, 1000, checkpoints=["full_again"])
    return b.rows_out()


def checks(ctx: ScenarioContext) -> list[dict]:
    rows = [
        chk("start", "assets_present", "assets_present", impact="high"),
        chk("start", "layer_capture", "layer_capture"),
        chk(
            "start",
            "health_bar_subject_present",
            "precondition_health_bar_present",
            impact="high",
            description="one player health bar with geometry recorded before health sweep",
        ),
    ]
    sweep = [
        ("full", 1000, 100),
        ("half", 500, 50),
        ("zero", 0, 0),
        ("half_again", 500, 50),
        ("full_again", 1000, 100),
    ]
    for name, hits, percent in sweep:
        rows.append(
            chk(
                name,
                "hp_state",
                "health_state",
                {"hits": hits, "max_hits": 1000, "percent": percent},
                impact="high",
                description=f"player HP state matches injected {name} value",
            )
        )
        rows.append(
            chk(
                name,
                "fill_length_direction_clipping",
                "health_fill",
                {"hits": hits, "max_hits": 1000},
                impact="high",
                description=(
                    "procedural fill measurement against track interior; exact columns, "
                    "left-to-right growth, clipped, no stale fill"
                ),
            )
        )
    rows.append(
        chk(
            "full",
            "full_bar_baseline",
            "baseline_crop",
            {
                "layer": "full",
                "crop": [
                    ctx.state["health_bar_rect"][0] + 30,
                    ctx.state["health_bar_rect"][1] + 8,
                    118,
                    16,
                ],
                "baseline_id": "full_track",
                "subject_rect": [0, 0, 118, 16],
                "threshold": 0,
                "allow_pixels": 0,
                "masks": [],
            },
            required=False,
            description="reviewed local exact baseline for full track crop",
        )
    )
    return rows


CASE = CaseSpec(
    id="health-update",
    fixture="world",
    description="Update player health at full/half/zero and measure the visible bar fill against the track.",
    setup=setup,
    build_timeline=build_timeline,
    checks=checks,
    impact="high",
)
