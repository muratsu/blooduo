"""Case 5: type and submit synthetic chat."""

from __future__ import annotations

from adapter import ScenarioContext
from cases.common import CaseSpec, TimelineBuilder, chk, present_start


def setup(ctx: ScenarioContext) -> None:
    from adapter import Blocked

    obs = ctx.client.request()
    player = obs.get("player")
    if not player:
        raise Blocked("PRECONDITION_PLAYER_MISSING")
    ctx.state["player_start"] = {"x": player.get("x"), "y": player.get("y")}
    ctx.probe_points = [(20, 470), (320, 240)]
    present_start(ctx, probe_points=ctx.probe_points)


def build_timeline(ctx: ScenarioContext) -> list[dict]:
    b = TimelineBuilder()
    b.key("enter")
    b.advance(["focused"])
    b.type_text("WASD hello")
    b.advance(["typed"])
    b.key("enter")
    b.advance(["submitted"])
    b.advance(["settled"])
    return b.rows_out()


def checks(ctx: ScenarioContext) -> list[dict]:
    return [
        chk("start", "assets_present", "assets_present", impact="high"),
        chk("start", "layer_capture", "layer_capture"),
        chk(
            "start",
            "chat_world_ready",
            "precondition_chat_ready",
            impact="high",
            description="in-game world with no initial chat focus",
        ),
        chk(
            "focused",
            "focus_moves_to_chat_input",
            "chat_focused_state",
            impact="high",
            description="Enter focuses the system chat textbox",
        ),
        chk(
            "focused",
            "focus_caret_feedback_visible",
            "chat_focus_feedback",
            impact="high",
            description="caret and input row are visible inside the input bounds",
        ),
        chk(
            "typed",
            "typing_keeps_focus_and_movement_idle",
            "chat_typed_state",
            impact="high",
            description="keyboard focus preserved, player position unchanged, no walk requests",
        ),
        chk(
            "typed",
            "glyphs_visible_before_submit",
            "chat_glyphs",
            impact="high",
            description="glyph pixels appear inside the input before submit",
        ),
        chk(
            "typed",
            "caret_stays_inside_input",
            "chat_caret",
            impact="medium",
            description="caret remains inside the input bounds and moves with text",
        ),
        chk(
            "typed",
            "typed_text_exact_value_observation",
            "chat_text_value_gap",
            {"text": "WASD hello"},
            required=False,
            impact="low",
            description="exact typed text is not exposed by debug node observation",
        ),
        chk(
            "submitted",
            "one_outgoing_message_and_focus_cleared",
            "chat_submitted_state",
            impact="high",
            description="exactly one outgoing 0xAD message, focus clears, movement stays idle",
        ),
        chk(
            "submitted",
            "input_feedback_clears",
            "chat_submitted_cleared",
            impact="high",
            description="input row and glyphs/caret are cleared after submit",
        ),
        chk(
            "settled",
            "settled_still_one_message",
            "chat_submitted_state",
            impact="medium",
        ),
        chk(
            "settled",
            "settled_focus_stays_clear",
            "chat_submitted_cleared",
            impact="medium",
        ),
    ]


CASE = CaseSpec(
    id="chat-submit",
    fixture="world",
    description="Type synthetic chat, verify visible glyphs/caret and idle movement, submit once, clear focus.",
    setup=setup,
    build_timeline=build_timeline,
    checks=checks,
    impact="high",
)
