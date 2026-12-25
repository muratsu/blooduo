"""Case 4: drag gold, cancel pointer input, then drop and reject."""

from __future__ import annotations

from adapter import ScenarioContext
from cases.common import CaseSpec, TimelineBuilder, chk, present_start, node_by_key


def setup(ctx: ScenarioContext) -> None:
    from adapter import Blocked
    from commands import execute

    obs = ctx.client.request()
    windows = [
        n
        for n in obs.get("nodes", [])
        if n.get("role") == "window" and n.get("gump_type") == "Container" and n.get("key", "").startswith("container.")
    ]
    if len(windows) != 1:
        # Work around a runtime reset/readback interaction where a layer capture
        # after reset can drop the container gump control while keeping world
        # entities.  Re-send the fixture's 0x24 open-container packet and record
        # the recovery in setup evidence; recheck before proceeding.
        from fixtures import PACKETS

        ctx.record_setup(
            "feed",
            ctx.client.request("feed", packet=list(PACKETS["container"])),
            "recover container fixture after alternate reset readback",
        )
        obs = ctx.client.request()
        windows = [
            n
            for n in obs.get("nodes", [])
            if n.get("role") == "window" and n.get("gump_type") == "Container" and n.get("key", "").startswith("container.")
        ]
    if len(windows) != 1:
        raise Blocked("PRECONDITION_CONTAINER_WINDOW", windows=len(windows))
    window = windows[0]
    container_serial = window.get("serial")
    inv = execute(ctx.client, "inventory", {"container": container_serial})
    gold = next((row for row in inv if row.get("graphic") == 0x0EED or row.get("amount") == 5), None)
    if gold is None:
        raise Blocked("PRECONDITION_GOLD_ITEM_MISSING")
    item_serial = gold["serial"]
    item_key = f"container.{container_serial}.item.{item_serial}"
    item_node = node_by_key(obs, item_key)
    if item_node is None or not item_node.get("actionable"):
        raise Blocked("PRECONDITION_GOLD_NODE", key=item_key)
    ctx.state["gold_precondition"] = {
        "item_key": item_key,
        "item_serial": item_serial,
        "container": container_serial,
        "amount": gold.get("amount"),
        "item_node_rect": [item_node["x"], item_node["y"], item_node["w"], item_node["h"]],
        "item_center": [item_node["px"], item_node["py"]],
    }
    p1, p2 = [420, 340], [520, 390]
    drop_point = [340, 260]
    ctx.state["points"] = {"item": [item_node["px"], item_node["py"]], "p1": p1, "p2": p2, "drop": drop_point}
    ctx.probe_points = [
        (item_node["px"], item_node["py"]),
        (p1[0], p1[1]),
        (p2[0], p2[1]),
        (drop_point[0], drop_point[1]),
        (window["x"] + window["w"] // 2, window["y"] + window["h"] // 2),
    ]
    present_start(ctx, probe_points=ctx.probe_points, meta={"container_window": window.get("key")})


def build_timeline(ctx: ScenarioContext) -> list[dict]:
    p = ctx.state["points"]
    b = TimelineBuilder()
    b.pointer_move(*p["item"])
    b.advance()
    b.pointer_down(*p["item"])
    b.advance()
    b.pointer_move(*p["p1"])
    b.advance(["drag_preview_1"])
    b.pointer_move(*p["p2"])
    b.advance(["drag_preview_2"])
    b.release()
    b.advance(["cancelled"])
    b.deny_move(1)
    b.advance(["restored_after_cancel"])
    # Wait beyond the client's 350ms double-click window (paused 16ms ticks)
    # before pressing the same gold pixel again.
    for _ in range(25):
        b.advance()
    b.pointer_move(*p["item"])
    b.advance()
    b.pointer_down(*p["item"])
    b.advance()
    b.pointer_move(*p["p2"])
    b.advance()
    b.pointer_move(*p["drop"])
    b.advance(["drag_preview_drop"])
    b.pointer_up(*p["drop"])
    b.advance(["dropped"])
    b.deny_move(1)
    b.advance(["rejected"])
    return b.rows_out()


def checks(ctx: ScenarioContext) -> list[dict]:
    p = ctx.state["points"]
    pre = ctx.state["gold_precondition"]
    ref = {"serial": pre["item_serial"], "amount": pre["amount"], "container": pre["container"], "graphic": 0x0EED}
    item_center = p["item"]
    key = pre["item_key"]
    rows = [
        chk("start", "assets_present", "assets_present", impact="high"),
        chk("start", "layer_capture", "layer_capture"),
        chk(
            "start",
            "gold_item_subject_present",
            "precondition_gold_item",
            impact="high",
            description="gold stack exists in backpack with actionable visible node and amount 5",
        ),
        chk(
            "start",
            "start_pixel_hits_gold",
            "target_probe_matrix",
            {
                "expectations": [
                    {
                        "x": item_center[0],
                        "y": item_center[1],
                        "ui_key_prefix": "container.1073741826.item.",
                    }
                ]
            },
            impact="high",
            description="confirm starting pixel hits the gold item node before dragging",
        ),
        chk(
            "drag_preview_1",
            "held_state_at_p1",
            "gold_held_state",
            {
                "expected": {
                    "held": ref,
                    "left_down": True,
                    "pointer": p["p1"],
                }
            },
            impact="high",
            description="held gold amount/parent correct while pointer down",
        ),
        chk(
            "drag_preview_1",
            "item_graphic_follows_pointer_p1",
            "gold_item_preview",
            {"pointer": p["p1"]},
            impact="high",
            description="held gold pixels visible near pointer with badge rect excluded",
        ),
        chk(
            "drag_preview_2",
            "held_state_at_p2",
            "gold_held_state",
            {
                "expected": {
                    "held": ref,
                    "left_down": True,
                    "pointer": p["p2"],
                }
            },
            impact="high",
        ),
        chk(
            "drag_preview_2",
            "item_graphic_follows_pointer_p2",
            "gold_item_preview",
            {
                "pointer": p["p2"],
                "compare_previous": "drag_preview_1",
                "previous_pointer": p["p1"],
                "delta_tolerance": 2.0,
            },
            impact="high",
            description="item preview moved with pointer from P1 to P2, badge excluded",
        ),
        chk(
            "drag_preview_2",
            "no_ghost_at_previous_pointer",
            "gold_no_ghost",
            {"pointer": p["p1"], "max_alpha_pixels": 0},
            impact="medium",
        ),
        chk(
            "drag_preview_2",
            "gold_preview_baseline",
            "baseline_crop",
            {
                "layer": "ui",
                "crop": [p["p2"][0] - 26, p["p2"][1] - 26, 53, 53],
                "baseline_id": "gold_preview_ui",
                "subject_rect": [0, 0, 53, 53],
                "threshold": 0,
                "allow_pixels": 0,
                "masks": [],
            },
            required=False,
            impact="low",
            description="reviewed local exact baseline for UI preview crop",
        ),
        chk(
            "cancelled",
            "cancel_keeps_held_state_no_drop",
            "gold_held_state",
            {
                "expected": {
                    "held": ref,
                    "left_down": False,
                    "pointer": [-1, -1],
                    "drop_target_serial": None,
                }
            },
            impact="high",
            description="pointer cancel clears held button, preserves amount/parent, sends no drop",
        ),
        chk(
            "cancelled",
            "cancel_no_drop_packet_keeps_hold",
            "gold_inventory_state",
            {
                "expected": {"held_none": False, "present_in_parent": False, "amount": pre["amount"], "container": pre["container"], "parent": pre["container"], "item_serial": pre["item_serial"]},
                "drop_outgoing_count": 0,
            },
            impact="high",
            description="held item stays lifted from the parent container and no drop packet is sent",
        ),
        chk(
            "cancelled",
            "cancel_no_ghost_at_p2",
            "gold_no_ghost",
            {"pointer": p["p2"], "max_alpha_pixels": 0},
            impact="medium",
            description="pointer cancel does not leave a stale preview ghost at last pointer",
        ),
        chk(
            "restored_after_cancel",
            "cancel_restore_state",
            "gold_inventory_state",
            {
                "expected": {"held_none": True, "present_in_parent": True, "amount": pre["amount"], "container": pre["container"], "parent": pre["container"], "item_serial": pre["item_serial"]},
                "drop_outgoing_count": 0,
                "item_node_restored_key": key,
                "item_node_rect": pre["item_node_rect"],
            },
            impact="medium",
        ),
        chk(
            "drag_preview_drop",
            "held_state_before_drop",
            "gold_held_state",
            {
                "expected": {
                    "held": ref,
                    "left_down": True,
                    "pointer": p["drop"],
                    "drop_target_serial": 4294967295,
                }
            },
            impact="high",
        ),
        chk(
            "drag_preview_drop",
            "item_graphic_before_drop",
            "gold_item_preview",
            {"pointer": p["drop"]},
            impact="high",
        ),
        chk(
            "dropped",
            "dropped_state_parent_removed",
            "gold_inventory_state",
            {
                "expected": {"held_none": True, "present_in_parent": False, "amount": pre["amount"], "container": pre["container"], "parent": pre["container"], "item_serial": pre["item_serial"]},
                "drop_outgoing_count": 1,
            },
            impact="high",
            description="drop request sent once; held item is disabled",
        ),
        chk(
            "dropped",
            "no_ghost_after_drop",
            "gold_no_ghost",
            {"pointer": p["drop"], "max_alpha_pixels": 0},
            impact="high",
            description="no held-item preview ghost remains after drop",
        ),
        chk(
            "rejected",
            "rejected_state_final_parent",
            "gold_inventory_state",
            {
                "expected": {"held_none": True, "present_in_parent": True, "amount": pre["amount"], "container": pre["container"], "parent": pre["container"], "item_serial": pre["item_serial"]},
                "drop_outgoing_count": 1,
                "item_node_restored_key": key,
                "item_node_rect": pre["item_node_rect"],
            },
            impact="high",
            description="server reject restores gold to backpack with correct amount/parent and visible node",
        ),
        chk(
            "rejected",
            "rejected_no_ghost",
            "gold_no_ghost",
            {"pointer": p["drop"], "max_alpha_pixels": 0},
            impact="high",
        ),
    ]
    return rows


CASE = CaseSpec(
    id="gold-drag",
    fixture="container",
    description="Drag gold with badge-excluded preview, cancel pointer input, drop and reject.",
    setup=setup,
    build_timeline=build_timeline,
    checks=checks,
    impact="high",
)
