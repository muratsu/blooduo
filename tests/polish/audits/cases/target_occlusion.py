"""Case 3: target a mobile behind an opaque gump and beside a raised object."""

from __future__ import annotations

from adapter import ScenarioContext, object_78
from cases.common import CaseSpec, TimelineBuilder, chk, feed, fixture_packet, present_start, step

CURSOR_MAIN = 0x12345678


def setup(ctx: ScenarioContext) -> None:
    from adapter import Blocked

    obs = ctx.client.request()
    player = obs.get("player")
    if not player or not player.get("serial"):
        raise Blocked("PRECONDITION_PLAYER_MISSING")
    mobile_a, mobile_b, raised = 65, 66, 0x40000001
    ctx.state["aliases"] = {"mobile_a": mobile_a, "mobile_b": mobile_b, "raised_object": raised}
    ctx.state["player_serial"] = player["serial"]
    feed(ctx, object_78(mobile_a, 0x0190, 1001, 1000), "spawn mobile behind gump")
    feed(ctx, object_78(mobile_b, 0x0190, 1000, 1008), "spawn mobile beside raised object")
    feed(ctx, object_78(raised, 0x000D, 1000, 1009, z=8), "spawn raised object")
    layout = "resizepic 0 0 0x0BB8 300 200\n"
    feed(ctx, fixture_packet(layout, [], 120, 140, 34, 7), "opaque gump covering mobile A")
    step(ctx, 1)
    live = ctx.client.request(entities=True)
    entities = {e["serial"]: e for e in live.get("entities", [])}
    for serial in (mobile_a, mobile_b, raised):
        if serial not in entities:
            raise Blocked("PRECONDITION_ENTITY_MISSING", serial=serial)
    gump = next((n for n in live.get("nodes", []) if n.get("key") == "gump.7.34"), None)
    if gump is None:
        raise Blocked("PRECONDITION_GUMP_MISSING")
    gx, gy, gw, gh = gump["x"], gump["y"], gump["w"], gump["h"]
    ctx.state["gump_rect"] = [gx, gy, gw, gh]

    from commands import execute

    mobiles = {e["serial"]: e for e in execute(ctx.client, "world", {"kind": "mobile"}) if e.get("screen")}
    items = {e["serial"]: e for e in execute(ctx.client, "world", {"kind": "item"}) if e.get("screen")}
    screen_a = mobiles[mobile_a]["screen"]
    screen_b = mobiles[mobile_b]["screen"]
    screen_item = items[raised]["screen"]
    # Art footprint offsets are stable fixture expectations documented in README:
    # human 0x0190 opaque core is around tile+(0,-22), exposed right edge +(4,-36);
    # raised 0x000D top-left corner is tile+(-5,-82), body +(8,-26); human art
    # bbox is tile+[-12..+12, -60..0].
    gump_center = (gx + gw // 2, gy + gh // 2)
    gump_edge = (gx + 1, gy + 1)
    gump_outside = (gx - 1, gy + 50)
    mobile_a_center = (screen_a[0], screen_a[1] - 22)
    mobile_b_point = (screen_b[0] + 4, screen_b[1] - 36)
    mobile_b_corner = (screen_b[0] + 12, screen_b[1] - 60)
    item_point = (screen_item[0] + 8, screen_item[1] - 26)
    item_corner = (screen_item[0] - 5, screen_item[1] - 82)
    ground_point = (500, 400)
    points = {
        "gump_center": list(gump_center),
        "gump_edge": list(gump_edge),
        "gump_outside": list(gump_outside),
        "mobile_a_center": list(mobile_a_center),
        "mobile_b": list(mobile_b_point),
        "mobile_b_corner": list(mobile_b_corner),
        "item": list(item_point),
        "item_corner": list(item_corner),
        "ground": list(ground_point),
    }
    ctx.state["points"] = points
    ctx.state["expectations"] = [
        {"x": gump_center[0], "y": gump_center[1], "ui_key_prefix": "gump.7.34", "ui_alpha_min": 255, "world_serial": 0},
        {"x": gump_edge[0], "y": gump_edge[1], "ui_key_prefix": "gump.7.34", "ui_alpha_min": 255, "world_serial": 0},
        {"x": gump_outside[0], "y": gump_outside[1], "ui_none": True, "ui_alpha_max": 0, "world_serial": 0},
        {"x": mobile_a_center[0], "y": mobile_a_center[1], "ui_key_prefix": "gump.7.34", "ui_alpha_min": 255, "world_serial": mobile_a},
        {"x": mobile_b_point[0], "y": mobile_b_point[1], "ui_none": True, "ui_alpha_max": 0, "world_serial": mobile_b},
        {"x": mobile_b_corner[0], "y": mobile_b_corner[1], "ui_none": True, "ui_alpha_max": 0, "world_not_serial": [mobile_b, raised]},
        {"x": item_point[0], "y": item_point[1], "ui_none": True, "ui_alpha_max": 0, "world_serial": raised},
        {"x": item_corner[0], "y": item_corner[1], "ui_none": True, "ui_alpha_max": 0, "world_not_serial": [raised, mobile_b]},
        {"x": ground_point[0], "y": ground_point[1], "ui_none": True, "ui_alpha_max": 0, "world_serial": 0},
    ]
    ctx.state["start_pixel"] = list(gump_center)
    ctx.state["start_recipient"] = {"ui_key_prefix": "gump.7.34"}
    ctx.probe_points = list({tuple(p) for p in points.values()} | {tuple(gump_center)})
    present_start(ctx, probe_points=ctx.probe_points, meta={"expectations": ctx.state["expectations"]})


def build_timeline(ctx: ScenarioContext) -> list[dict]:
    p = ctx.state["points"]
    b = TimelineBuilder()
    b.pointer_move(*p["gump_center"])
    b.advance(["hover_gump"])
    b.pointer_move(*p["mobile_b"])
    b.advance(["hover_mobile_b"])
    b.pointer_move(*p["item"])
    b.advance(["hover_object"])
    b.target_request(CURSOR_MAIN, 0)
    b.advance()
    b.pointer_move(*p["ground"])
    b.advance(["targeting"])
    b.pointer_move(*p["mobile_a_center"])
    b.advance()
    b.pointer_down(*p["mobile_a_center"])
    b.pointer_up(*p["mobile_a_center"])
    b.advance(["covered_click"])
    b.pointer_move(*p["mobile_b"])
    b.advance()
    b.pointer_down(*p["mobile_b"])
    b.pointer_up(*p["mobile_b"])
    b.advance(["target_mobile_b"])
    b.target_request(0x12345679, 0)
    b.advance()
    b.pointer_move(*p["item"])
    b.advance()
    b.pointer_down(*p["item"])
    b.pointer_up(*p["item"])
    b.advance(["target_object"])
    b.target_request(0x1234567A, 0, state=1)
    b.advance()
    b.pointer_move(*p["ground"])
    b.advance()
    b.pointer_down(*p["ground"])
    b.pointer_up(*p["ground"])
    b.advance(["target_ground"])
    b.target_request(0x1234567B, 0)
    b.advance(["targeting_cancel_active"])
    b.key("escape")
    b.advance(["cancelled"])
    return b.rows_out()


def checks(ctx: ScenarioContext) -> list[dict]:
    p = ctx.state["points"]
    aliases = ctx.state["aliases"]
    rows = [
        chk("start", "assets_present", "assets_present", impact="high"),
        chk("start", "layer_capture", "layer_capture"),
        chk(
            "start",
            "target_fixture_subjects_present",
            "precondition_target_fixture",
            {
                "start_pixel": p["gump_center"],
                "start_recipient": ctx.state["start_recipient"],
            },
            impact="high",
            description="mobile A, mobile B, raised object and opaque gump exist; start pixel hits gump",
        ),
        chk(
            "start",
            "probe_recipient_matrix",
            "target_probe_matrix",
            {"expectations": ctx.state["expectations"]},
            impact="high",
            description="center/opaque edge/transparent corner/just-outside probes match independent fixture expectations",
        ),
        chk(
            "hover_gump",
            "hover_recipient_gump",
            "target_hover_recipient",
            {"point": p["gump_center"], "hover_ui_prefix": "gump.7.34", "world_serial": 0},
            impact="medium",
            description="hover over opaque gump reports UI owner covering mobile A",
        ),
        chk(
            "hover_mobile_b",
            "hover_recipient_mobile_b",
            "target_hover_recipient",
            {"point": p["mobile_b"], "hover_owner_none": True, "world_serial": aliases["mobile_b"], "ui_alpha_max": 0},
            impact="high",
            description="hover on exposed mobile B agrees with visible world pixel",
        ),
        chk(
            "hover_object",
            "hover_recipient_raised_object",
            "target_hover_recipient",
            {"point": p["item"], "hover_owner_none": True, "world_serial": aliases["raised_object"], "ui_alpha_max": 0},
            impact="high",
        ),
        chk(
            "targeting",
            "targeting_state",
            "target_targeting_state",
            {"cursor_id": CURSOR_MAIN, "pointer": p["ground"], "marker_checkpoint": "hover_object"},
            impact="high",
        ),
        chk(
            "targeting",
            "target_crosshair_visible",
            "target_crosshair",
            {"expected_present": True},
            impact="high",
            description="transient target crosshair overlay is visible around pointer",
        ),
        chk(
            "targeting",
            "cursor_selection_instrumented",
            "target_cursor_selection",
            {"marker_checkpoint": "hover_object"},
            impact="medium",
            description="cursor instrumentation emits a cursor selection event for targeting",
        ),
        chk(
            "targeting",
            "cursor_appearance_unverified",
            "cursor_appearance_unverified",
            required=False,
            impact="low",
        ),
        chk(
            "covered_click",
            "covered_click_consumed_by_gump",
            "target_covered_consumed",
            {"point": p["mobile_a_center"], "cursor_id": CURSOR_MAIN},
            impact="high",
            description="click on mobile behind opaque gump is consumed; no target packet; targeting remains",
        ),
        chk(
            "target_mobile_b",
            "exposed_click_targets_mobile_b",
            "target_selected",
            {
                "point": p["mobile_b"],
                "expected_serial": aliases["mobile_b"],
                "expected_world_serial": aliases["mobile_b"],
                "marker_checkpoint": "targeting",
            },
            impact="high",
            description="exposed mobile pixel selects mobile B and matches visible world pick",
        ),
        chk(
            "target_object",
            "exposed_click_targets_raised_object",
            "target_selected",
            {
                "point": p["item"],
                "expected_serial": aliases["raised_object"],
                "expected_world_serial": aliases["raised_object"],
                "marker_checkpoint": "target_mobile_b",
            },
            impact="high",
        ),
        chk(
            "target_ground",
            "exposed_click_targets_ground_tile",
            "target_selected",
            {
                "point": p["ground"],
                "expected_serial": None,
                "expected_world_serial": 0,
                "marker_checkpoint": "target_object",
            },
            impact="medium",
            description="empty world tile sends a target-position packet and clears targeting",
        ),
        chk(
            "targeting_cancel_active",
            "cancel_precondition_crosshair_visible",
            "target_crosshair",
            {"expected_present": True},
            impact="medium",
        ),
        chk(
            "cancelled",
            "cancel_clears_targeting_state",
            "target_cancelled_state",
            {"last_target_checkpoint": "target_ground", "pointer": p["ground"]},
            impact="high",
            description="Escape cancels targeting without selecting another entity",
        ),
        chk(
            "cancelled",
            "cancel_removes_crosshair_feedback",
            "target_crosshair",
            {"expected_present": False},
            impact="high",
            description="target crosshair overlay disappears after cancel",
        ),
        chk(
            "cancelled",
            "cancel_cursor_selection_instrumented",
            "target_cursor_selection",
            {"marker_checkpoint": "targeting_cancel_active"},
            impact="medium",
        ),
    ]
    return rows


CASE = CaseSpec(
    id="target-occlusion",
    fixture="world",
    description="Target mobile behind opaque gump and beside raised object; hover/target/cancel pixel agreement.",
    setup=setup,
    build_timeline=build_timeline,
    checks=checks,
    impact="high",
)
