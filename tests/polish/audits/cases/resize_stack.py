"""Case 6: resize with stacked opaque windows."""

from __future__ import annotations

from adapter import ScenarioContext
from cases.common import CaseSpec, TimelineBuilder, chk, feed, fixture_packet, node_by_key, present_start, step

LAYOUT_A = (
    "resizepic 0 0 0x0BB8 300 200\n"
    "button 275 8 0x0FAB 0x0FAC 1 0 0\n"
    "button 100 90 0x0FA5 0x0FA6 1 0 101\n"
    "text 20 150 0 0\n"
    "textentry 20 20 180 20 0x0444 1 11\n"
    "htmlgump 20 105 140 45 2 1 1\n"
)
LAYOUT_B = (
    "resizepic 0 0 0x0BB8 260 180\n"
    "button 235 8 0x0FAB 0x0FAC 1 0 0\n"
    "button 20 60 0x0FA5 0x0FA6 1 0 202\n"
    "text 20 140 0 1\n"
    "textentry 2 2 100 20 0x0444 2 12\n"
)


def setup(ctx: ScenarioContext) -> None:
    from adapter import Blocked
    from commands import execute

    html = "\n".join(f"row {i}" for i in range(12))
    feed(ctx, fixture_packet(LAYOUT_A, ["Window A", "Window B", html], 80, 60, 34, 7), "stack window A")
    feed(ctx, fixture_packet(LAYOUT_B, ["Window A", "Window B"], 160, 90, 35, 8), "stack window B")
    step(ctx, 1)
    obs = ctx.client.request()
    a = node_by_key(obs, "gump.7.34")
    b = node_by_key(obs, "gump.8.35")
    if not a or not b:
        raise Blocked("PRECONDITION_STACK_MISSING")
    if not (a.get("order", 99) < b.get("order", -1)):
        raise Blocked("PRECONDITION_STACK_ORDER", a=a.get("order"), b=b.get("order"))
    tb_a = node_by_key(obs, "gump.7.34.textbox.1")
    tb_b = node_by_key(obs, "gump.8.35.textbox.2")
    btn_a = node_by_key(obs, "gump.7.34.button.101")
    btn_b = node_by_key(obs, "gump.8.35.button.202")
    close_a = node_by_key(obs, "gump.7.34.button.0")
    close_b = node_by_key(obs, "gump.8.35.button.0")
    if not all([tb_a, tb_b, btn_a, btn_b, close_a, close_b]):
        raise Blocked("PRECONDITION_CONTROLS_MISSING")
    # A textbox accessible point: left/top area not covered by B (B starts x=160,y=90).
    a_tb_point = [tb_a["x"] + 10, tb_a["y"] + 2]
    probe = execute(ctx.client, "pick", {"x": a_tb_point[0], "y": a_tb_point[1]})
    if not probe.get("ui") or probe["ui"].get("key") != "gump.7.34.textbox.1":
        a_tb_point = [tb_a["x"] + 5, tb_a["y"] + 5]
        probe = execute(ctx.client, "pick", {"x": a_tb_point[0], "y": a_tb_point[1]})
        if not probe.get("ui") or probe["ui"].get("key") != "gump.7.34.textbox.1":
            raise Blocked("PRECONDITION_TEXTBOX_REACHABLE", probe=probe)
    overlap_point = [btn_b["px"], btn_b["py"]]
    scroll_point = [a["x"] + 50, a["y"] + 120]
    close_a_point = [close_a["px"], close_a["py"]]
    close_b_point = [close_b["px"], close_b["py"]]
    ctx.state["points"] = {
        "a_textbox": a_tb_point,
        "b_textbox": [tb_b["px"], tb_b["py"]],
        "overlap": overlap_point,
        "scroll": scroll_point,
        "close_a": close_a_point,
        "close_b": close_b_point,
    }
    ctx.state["stack_rects"] = {
        "gump.7.34": [a["x"], a["y"], a["w"], a["h"]],
        "gump.8.35": [b["x"], b["y"], b["w"], b["h"]],
    }
    ctx.state["focus_key"] = "gump.7.34.textbox.1"
    ctx.state["scroll_before"] = 0
    ctx.probe_points = [tuple(p) for p in ctx.state["points"].values()]
    present_start(ctx, probe_points=ctx.probe_points)


def build_timeline(ctx: ScenarioContext) -> list[dict]:
    p = ctx.state["points"]
    b = TimelineBuilder()
    b.pointer_move(*p["a_textbox"])
    b.advance()
    b.pointer_down(*p["a_textbox"])
    b.pointer_up(*p["a_textbox"])
    b.advance(["stacked"])
    b.resize(520, 400)
    b.advance(["resized"])
    b.pointer_move(*p["scroll"])
    b.advance()
    b.scroll(*p["scroll"], button="down", count=3)
    b.advance(["scrolled"])
    b.pointer_move(*p["overlap"])
    b.advance()
    b.pointer_down(*p["overlap"])
    b.pointer_up(*p["overlap"])
    b.advance(["top_clicked"])
    b.pointer_move(*p["close_b"])
    b.advance()
    b.pointer_down(*p["close_b"])
    b.pointer_up(*p["close_b"])
    b.advance(["closed"])
    return b.rows_out()


def checks(ctx: ScenarioContext) -> list[dict]:
    p = ctx.state["points"]
    rows = [
        chk("start", "assets_present", "assets_present", impact="high"),
        chk("start", "layer_capture", "layer_capture"),
        chk(
            "start",
            "stacked_windows_present",
            "precondition_stacked_windows",
            impact="high",
            description="two opaque server windows exist with B above A",
        ),
        chk(
            "stacked",
            "focus_lands_on_window_a_textbox",
            "chat_focused_state",
            impact="high",
            description="clicking exposed textbox in lower window moves focus there",
        ),
        chk(
            "resized",
            "viewport_matches_requested_resize",
            "resize_viewport",
            {"width": 520, "height": 400},
            impact="high",
        ),
        chk(
            "resized",
            "focus_and_window_order_survive_resize",
            "resize_survives",
            impact="high",
            description="window order and keyboard focus survive resize",
        ),
        chk(
            "resized",
            "labels_stay_inside_bounds",
            "resize_labels",
            impact="high",
            description="visible labels stay inside owner window and viewport",
        ),
        chk(
            "resized",
            "close_controls_reachable",
            "resize_close_controls",
            impact="high",
            description="close controls remain actionable and topmost at their hit points",
        ),
        chk(
            "resized",
            "overlap_topmost_recipient",
            "resize_recipient",
            {"point": p["overlap"], "expected_ui_key": "gump.7.34.button.101"},
            impact="high",
            description="overlapping button point routes to window A, raised topmost when focused",
        ),
        chk(
            "resized",
            "resized_windows_baseline",
            "baseline_crop",
            {
                "layer": "full",
                "crop": [75, 55, 350, 220],
                "baseline_id": "resized_windows",
                "subject_rect": [0, 0, 350, 220],
                "threshold": 0,
                "allow_pixels": 0,
                "masks": [],
            },
            required=False,
            impact="low",
        ),
        chk(
            "scrolled",
            "scroll_routes_to_lower_window_html",
            "resize_scrolled",
            impact="medium",
            description="wheel over exposed HTML area scrolls A without closing windows",
        ),
        chk(
            "top_clicked",
            "top_window_click_no_leak_through",
            "resize_replies",
            {
                "marker_checkpoint": "scrolled",
                "expected_replies": [101],
                "forbidden_replies": [202],
                "expected_windows": ["gump.8.35"],
                "click_point": p["overlap"],
            },
            impact="high",
            description="click closes only top window A; lower window B receives no leaked reply 202",
        ),
        chk(
            "closed",
            "close_control_closes_last_window",
            "resize_replies",
            {
                "marker_checkpoint": "top_clicked",
                "expected_replies": [0],
                "forbidden_replies": [101, 202],
                "expected_windows": [],
                "click_point": p["close_b"],
            },
            impact="high",
            description="close control on B remains reachable after resize and closes it",
        ),
    ]
    return rows


CASE = CaseSpec(
    id="resize-stack",
    fixture="world",
    description="Resize with stacked opaque windows; focus/order/labels/close controls/no click-through.",
    setup=setup,
    build_timeline=build_timeline,
    checks=checks,
    impact="high",
)
