"""First-six differential scenario definitions, live scripts and checks.

The definitions here bridge the server setup contract (setup outcome snake_case
roles and server triggers) with the catalog-compatible artifact contract
(``case.json`` and ``checks.json``) used by ``catalog.py``.  Private recordings
stay under ``.local-differential/captures``.
"""

from __future__ import annotations

import json
from pathlib import Path

import observations
import server_setups

SCRIPT_SCHEMA = "blooduo-live-script-v1"
CASE_SCHEMA = "blooduo-differential-case-v1"

ALLOWED_OPS = {
    "pointer_move",
    "move",
    "pointer_down",
    "down",
    "pointer_up",
    "up",
    "click",
    "double_click",
    "drag",
    "scroll",
    "key",
    "keydown",
    "keyup",
    "trigger",
}
ALLOWED_KEYS = {
    "escape",
    "esc",
    "tab",
    "return",
    "enter",
    "f1",
    "f2",
    "left",
    "right",
    "up",
    "down",
}
TARGET_KINDS = {
    "point",
    "tile",
    "named_point",
    "entity",
    "mobile",
    "role",
    "item",
    "script_entity",
    "health_bar",
    "container_item",
    "topbar_button",
    "gump",
    "gump_button",
    "gump_control",
    "offset",
}
DIRECTION_VALUES = {
    "North": 0,
    "Right": 1,
    "East": 2,
    "Down": 3,
    "South": 4,
    "Left": 5,
    "West": 6,
    "Up": 7,
}


def _target_role(role, dx=0, dy=0):
    value = {"kind": "entity", "role": role}
    if dx:
        value["dx"] = dx
    if dy:
        value["dy"] = dy
    return value


def _target_bar(role):
    return {"kind": "health_bar", "role": role}


def _target_item(container, item):
    return {"kind": "container_item", "container": container, "item": item}


def _target_topbar(button):
    return {"kind": "topbar_button", "button": button}


def _target_gump(gump_type, role=None):
    value = {"kind": "gump", "gump_type": gump_type}
    if role:
        value["role"] = role
    return value


def _target_gump_button(gump_type, button_id, role=None):
    value = {"kind": "gump_button", "gump_type": gump_type, "button_id": int(button_id)}
    if role:
        value["role"] = role
    return value


def _target_gump_control(gump_type, control, role=None, item=None, dx=0, dy=0):
    value = {
        "kind": "gump_control",
        "gump_type": gump_type,
        "control": control,
    }
    if role:
        value["role"] = role
    if item:
        value["item"] = item
    if dx:
        value["dx"] = int(dx)
    if dy:
        value["dy"] = int(dy)
    return value


def _target_named_point(name):
    return {"kind": "named_point", "role": name}


def _target_script_entity(role):
    return {"kind": "script_entity", "role": role}


def _close_paperdoll(at_ms):
    # ClassicUO opens the player's paperdoll shortly after login; close it with
    # recorded right-click input so world targets are not obscured.
    return _event(at_ms, "click", target=_target_gump("PaperDoll", "player"), button="right")


def _target_offset(of, dx, dy):
    return {"kind": "offset", "of": of, "dx": dx, "dy": dy}


def _event(at_ms, op, **kwargs):
    event = {"at_ms": int(at_ms), "op": op}
    event.update(kwargs)
    return event


def _script(description, events):
    return {
        "schema": SCRIPT_SCHEMA,
        "description": description,
        "events": sorted(events, key=lambda e: e["at_ms"]),
    }


def _build_01(_roles, _outcome):
    return _script(
        "Drag a health bar from sheep-a, click the original bar after the crossing, then click sheep-b.",
        [
            _close_paperdoll(1600),
            _event(
                2400,
                "drag",
                **{
                    "from": _target_role("sheep-a"),
                    "to": _target_offset(_target_role("sheep-a"), 40, 20),
                    "button": "left",
                },
            ),
            _event(3300, "trigger", name="bar_drag_created"),
            _event(3500, "trigger", name="crossing_completed"),
            _event(3800, "double_click", target=_target_bar("sheep-a"), button="left"),
            _event(4300, "trigger", name="bar_selected"),
            _event(4600, "double_click", target=_target_role("sheep-b"), button="left"),
            _event(5400, "trigger", name="sheep_b_world_clicked"),
        ],
    )


def _drag_events(start, item_role, dest_role):
    source = _target_item("backpack", item_role)
    destination = _target_item("backpack", dest_role)
    return [
        _event(start, "drag", **{"from": source, "to": destination, "button": "left"}),
    ]


def _build_02_full(_roles, _outcome):
    return _script(
        "Open the backpack and drag the unstackable item onto the full bag; wait for rejection.",
        [
            _close_paperdoll(1600),
            _event(2200, "click", target=_target_topbar("inventory"), button="left"),
            _event(2900, "trigger", name="backpack_opened"),
            *_drag_events(3900, "item", "bag-full"),
            _event(4700, "trigger", name="pickup_item"),
            _event(4900, "trigger", name="drop_into_full_bag"),
            _event(5500, "trigger", name="rejection_received"),
        ],
    )


def _build_02_empty(_roles, _outcome):
    return _script(
        "Reject a drop into the full bag, then pick the item up again and drop it into the empty bag.",
        [
            _close_paperdoll(1600),
            _event(2200, "click", target=_target_topbar("inventory"), button="left"),
            _event(2900, "trigger", name="backpack_opened"),
            *_drag_events(3900, "item", "bag-full"),
            _event(4700, "trigger", name="pickup_item"),
            _event(4900, "trigger", name="drop_into_full_bag"),
            _event(5500, "trigger", name="rejection_received"),
            *_drag_events(6200, "item", "bag-empty"),
            _event(7000, "trigger", name="drop_into_empty_bag"),
            _event(7500, "trigger", name="drop_accepted"),
        ],
    )


def _build_06(_roles, _outcome):
    return _script(
        "Open the player's bar, double-click the last bandage, target the bar and wait for the delayed heal.",
        [
            _close_paperdoll(1600),
            _event(
                2400,
                "drag",
                **{
                    "from": _target_role("player"),
                    "to": _target_offset(_target_role("player"), 40, 20),
                    "button": "left",
                },
            ),
            _event(3100, "trigger", name="player_bar_opened"),
            _event(3400, "click", target=_target_topbar("inventory"), button="left"),
            _event(5000, "double_click", target=_target_item("backpack", "bandage"), button="left"),
            _event(5700, "trigger", name="bandage_double_clicked"),
            _event(6200, "click", target=_target_bar("player"), button="left"),
            _event(6800, "trigger", name="player_bar_targeted"),
            _event(7400, "trigger", name="target_cursor_cleared"),
        ],
    )


def _build_09(_roles, _outcome):
    return _script(
        "Hold right mouse east along the bridge, turn north into the scripted rejection, recover west and stop.",
        [
            _close_paperdoll(1600),
            _event(
                2300,
                "pointer_down",
                target=_target_offset(_target_role("player"), 120, 0),
                button="right",
            ),
            _event(2500, "trigger", name="movement_requested"),
            _event(
                3600,
                "pointer_move",
                target=_target_offset(_target_role("player"), 0, -120),
                button="right",
            ),
            _event(4100, "trigger", name="scripted_rejection"),
            _event(
                4400,
                "pointer_move",
                target=_target_offset(_target_role("player"), 120, 0),
                button="right",
            ),
            _event(4900, "trigger", name="direction_changed"),
            _event(5700, "pointer_up", button="right"),
            _event(6100, "trigger", name="movement_stopped"),
        ],
    )


def _build_13(_roles, _outcome):
    return _script(
        "Use the spell scroll, take lethal damage, try the pending target, walk to the healer, accept resurrection and reopen the paperdoll.",
        [
            _close_paperdoll(1600),
            _event(2300, "click", target=_target_topbar("inventory"), button="left"),
            _event(
                3200,
                "double_click",
                target=_target_item("backpack", "spell-scroll"),
                button="left",
            ),
            _event(3900, "trigger", name="cursor_armed"),
            _event(4400, "trigger", name="lethal_damage"),
            _event(4900, "trigger", name="death_state_entered"),
            _event(5600, "click", target=_target_role("attacker"), button="left"),
            _event(6200, "trigger", name="pending_target_attempted"),
            _event(6700, "pointer_down", target=_target_role("healer"), button="right"),
            _event(7500, "pointer_up", button="right"),
            _event(9000, "trigger", name="resurrection_offered"),
            _event(
                9600,
                "click",
                target=_target_gump_button("None", 1),
                button="left",
            ),
            _event(10300, "trigger", name="resurrection_accepted"),
            _event(10900, "click", target=_target_topbar("paperdoll"), button="left"),
            _event(11500, "trigger", name="paperdoll_reopened"),
        ],
    )


def _build_21(_roles, _outcome):
    return _script(
        "Use the shovel on the decoded map, target the dig site, then click the surfaced chest among its guardians.",
        [
            _close_paperdoll(1600),
            _event(2300, "click", target=_target_topbar("inventory"), button="left"),
            _event(
                3600,
                "double_click",
                target=_target_item("backpack", "shovel"),
                button="left",
            ),
            _event(
                4600,
                "click",
                target=_target_item("backpack", "treasure-map"),
                button="left",
            ),
            _event(5500, "click", target=_target_named_point("dig-site"), button="left"),
            _event(6200, "trigger", name="digging_started"),
            _event(19000, "trigger", name="chest_rising_started"),
            _event(33000, "trigger", name="chest_surfaced"),
            _event(
                33400,
                "double_click",
                target=_target_script_entity("chest"),
                button="left",
            ),
            _event(34200, "trigger", name="guardians_spawned"),
            _event(34800, "trigger", name="chest_use_clicked"),
        ],
    )


def _build_07(_roles, _outcome):
    return _script(
        "Use the spell scroll, wait for the target removal, click the vacated pixel and press Escape.",
        [
            _close_paperdoll(1600),
            _event(2300, "click", target=_target_topbar("inventory"), button="left"),
            _event(
                3700,
                "double_click",
                target=_target_item("backpack", "spell-scroll"),
                button="left",
            ),
            _event(4400, "trigger", name="spell_target_requested"),
            _event(5500, "trigger", name="target_a_removed"),
            _event(
                6000,
                "click",
                target=_target_offset(_target_named_point("vacated-pixel"), 0, -45),
                button="left",
            ),
            _event(6600, "trigger", name="vacated_pixel_clicked"),
            _event(7000, "key", key="escape"),
            _event(7600, "trigger", name="escape_cancelled"),
        ],
    )


def _build_08(_roles, _outcome):
    return _script(
        "Open the player's bar, engage the helper, then observe poison, cure and heal while the bar stays open.",
        [
            _close_paperdoll(1600),
            _event(
                2400,
                "drag",
                **{
                    "from": _target_role("player"),
                    "to": _target_offset(_target_role("player"), 40, 20),
                    "button": "left",
                },
            ),
            _event(3100, "trigger", name="player_bar_opened"),
            _event(3600, "double_click", target=_target_role("helper"), button="left"),
            _event(4300, "trigger", name="poison_tick"),
            _event(5200, "trigger", name="cure_used"),
            _event(6200, "trigger", name="heal_applied"),
            _event(7600, "trigger", name="bar_still_open"),
        ],
    )


def _build_10(_roles, _outcome):
    return _script(
        "Open the corpse, loot item-a, pick up item-b before decay and attempt a ground drop after deletion.",
        [
            _close_paperdoll(1600),
            _event(1900, "click", target=_target_topbar("inventory"), button="left"),
            _event(
                2900,
                "double_click",
                target={"kind": "point", "x": 312, "y": 230},
                button="left",
            ),
            _event(3700, "trigger", name="corpse_opened"),
            _event(
                4200,
                "drag",
                **{
                    "from": _target_item("corpse", "item-a"),
                    "to": _target_offset(_target_gump("Container", "backpack"), 80, 0),
                    "button": "left",
                },
            ),
            _event(5400, "trigger", name="first_item_looted"),
            _event(6900, "trigger", name="corpse_near_decay"),
            _event(
                7200,
                "pointer_move",
                target=_target_item("corpse", "item-b"),
                button="left",
            ),
            _event(
                7300,
                "pointer_down",
                target=_target_item("corpse", "item-b"),
                button="left",
            ),
            _event(
                7580,
                "pointer_move",
                target=_target_offset(_target_item("corpse", "item-b"), 25, 10),
                button="left",
            ),
            _event(8000, "trigger", name="second_item_picked_up"),
            _event(9700, "trigger", name="corpse_deleted"),
            _event(
                9900,
                "pointer_move",
                target=_target_offset(_target_named_point("corpse-tile"), 0, -22),
                button="left",
            ),
            _event(
                10200,
                "pointer_up",
                target=_target_offset(_target_named_point("corpse-tile"), 0, -22),
                button="left",
            ),
            _event(10700, "trigger", name="drop_attempted"),
        ],
    )


def _build_03(_roles, _outcome):
    return _script(
        "Walk diagonally into the closed door, open it, move through, use the object and check the old door footprint.",
        [
            _close_paperdoll(1600),
            _event(2400, "keydown", key="right"),
            _event(2800, "keyup", key="right"),
            _event(3200, "trigger", name="diagonal_route_attempted"),
            _event(3800, "double_click", target=_target_role("door"), button="left"),
            _event(4500, "trigger", name="door_opened"),
            _event(5000, "keydown", key="right"),
            _event(5300, "keyup", key="right"),
            _event(6000, "trigger", name="moved_through_door"),
            _event(
                6400,
                "double_click",
                target=_target_offset(_target_role("object"), 16, 12),
                button="left",
            ),
            _event(7100, "trigger", name="object_used"),
            _event(7600, "pointer_move", target=_target_named_point("door-footprint")),
            _event(8000, "trigger", name="door_footprint_view"),
        ],
    )


def _build_04(_roles, _outcome):
    return _script(
        "Move the shield to the pack, try the two-handed weapon on the paperdoll, then restore the shield.",
        [
            _event(2800, "click", target=_target_topbar("inventory"), button="left"),
            _event(
                3500,
                "drag",
                **{
                    "from": {"kind": "point", "x": 200, "y": 400},
                    "to": {"kind": "point", "x": 420, "y": 420},
                    "button": "left",
                },
            ),
            _event(
                4600,
                "drag",
                **{
                    "from": _target_role("shield"),
                    "to": _target_gump("Container", "backpack"),
                    "button": "left",
                },
            ),
            _event(
                6100,
                "drag",
                **{
                    "from": _target_item("backpack", "two-hand"),
                    "to": {"kind": "point", "x": 420, "y": 420},
                    "button": "left",
                },
            ),
            _event(6900, "trigger", name="two_handed_equip_attempted"),
            _event(7200, "trigger", name="conflict_reported"),
            _event(
                7800,
                "pointer_move",
                target=_target_item("backpack", "shield"),
                button="left",
            ),
            _event(
                7900,
                "pointer_down",
                target=_target_item("backpack", "shield"),
                button="left",
            ),
            _event(
                8100,
                "pointer_move",
                target=_target_offset(_target_item("backpack", "shield"), 25, 10),
                button="left",
            ),
            _event(
                8700,
                "pointer_move",
                target={"kind": "point", "x": 420, "y": 420},
                button="left",
            ),
            _event(
                9000,
                "pointer_up",
                target={"kind": "point", "x": 420, "y": 420},
                button="left",
            ),
            _event(9500, "trigger", name="gear_restored"),
        ],
    )


def _build_05_insufficient(_roles, _outcome):
    return _script(
        "Open the vendor, add both items to the basket, submit the unaffordable basket and dismiss the reply.",
        [
            _close_paperdoll(1600),
            _event(1900, "click", target=_target_topbar("inventory"), button="left"),
            _event(3400, "double_click", target=_target_role("vendor"), button="left"),
            _event(4200, "trigger", name="vendor_opened"),
            _event(
                4700,
                "double_click",
                target=_target_gump_control(
                    "None", "shop_item", role="vendor", item="item-a"
                ),
                button="left",
            ),
            _event(
                5200,
                "double_click",
                target=_target_gump_control(
                    "None", "shop_item", role="vendor", item="item-b"
                ),
                button="left",
            ),
            _event(
                5800,
                "click",
                target=_target_gump_control("None", "accept", role="vendor"),
                button="left",
            ),
            _event(6400, "trigger", name="purchase_submitted"),
            _event(6800, "pointer_move", target=_target_role("vendor")),
            _event(7400, "trigger", name="insufficient_funds_reply"),
            _event(8000, "double_click", target=_target_role("vendor"), button="left"),
            _event(8800, "trigger", name="quantities_usable"),
            _event(
                9400,
                "click",
                target=_target_gump("None", "vendor"),
                button="right",
            ),
        ],
    )


def _build_05_reduced(_roles, _outcome):
    return _script(
        "Open the vendor, add both items, reduce the basket by item-b and accept the affordable purchase.",
        [
            _close_paperdoll(1600),
            _event(1900, "click", target=_target_topbar("inventory"), button="left"),
            _event(3400, "double_click", target=_target_role("vendor"), button="left"),
            _event(4200, "trigger", name="vendor_opened"),
            _event(
                4700,
                "double_click",
                target=_target_gump_control(
                    "None", "shop_item", role="vendor", item="item-a"
                ),
                button="left",
            ),
            _event(
                5200,
                "double_click",
                target=_target_gump_control(
                    "None", "shop_item", role="vendor", item="item-b"
                ),
                button="left",
            ),
            _event(
                5700,
                "pointer_move",
                target={"kind": "point", "x": 500, "y": 210},
                button="left",
            ),
            _event(
                5900,
                "scroll",
                target={"kind": "point", "x": 500, "y": 210},
                button="down",
            ),
            _event(
                6400,
                "click",
                target=_target_gump_control(
                    "None", "minus", role="vendor", item="item-b"
                ),
                button="left",
            ),
            _event(7000, "trigger", name="basket_reduced"),
            _event(
                7400,
                "click",
                target=_target_gump_control("None", "accept", role="vendor"),
                button="left",
            ),
            _event(7900, "trigger", name="purchase_submitted"),
            _event(8600, "trigger", name="purchase_accepted"),
        ],
    )


def _build_11(_roles, _outcome):
    return _script(
        "Open the door, step inside, use the chest, close it, step outside and use the sign.",
        [
            _close_paperdoll(1600),
            _event(2300, "double_click", target=_target_role("door"), button="left"),
            _event(
                3100,
                "pointer_down",
                target=_target_offset(_target_role("player"), 120, -70),
                button="right",
            ),
            _event(4700, "pointer_up", button="right"),
            _event(5300, "trigger", name="entered_house"),
            _event(
                5800,
                "double_click",
                target=_target_offset(_target_role("chest"), 14, -12),
                button="left",
            ),
            _event(6500, "trigger", name="chest_used"),
            _event(7000, "click", target=_target_gump("Container"), button="right"),
            _event(
                7400,
                "pointer_down",
                target=_target_offset(_target_role("player"), -120, 140),
                button="right",
            ),
            _event(9000, "pointer_up", button="right"),
            _event(9600, "trigger", name="left_house"),
            _event(9800, "double_click", target=_target_role("door"), button="left"),
            _event(
                11400,
                "double_click",
                target=_target_offset(_target_role("sign"), -1, -68),
                button="left",
            ),
            _event(12100, "trigger", name="sign_used"),
        ],
    )


def _build_12(_roles, _outcome):
    return _script(
        "Open the crafting gump, select the recipe and craft once, repeat to fail, then close the message.",
        [
            _close_paperdoll(1600),
            _event(2200, "click", target=_target_topbar("inventory"), button="left"),
            _event(
                3700,
                "double_click",
                target=_target_item("backpack", "tool"),
                button="left",
            ),
            _event(4500, "trigger", name="craft_gump_opened"),
            _event(
                4900,
                "click",
                target=_target_gump_button("None", 15),
                button="left",
            ),
            _event(
                5500,
                "click",
                target=_target_gump_button("None", 9),
                button="left",
            ),
            _event(6100, "trigger", name="craft_button_pressed"),
            _event(7600, "trigger", name="craft_succeeded"),
            _event(
                8100,
                "click",
                target=_target_gump_button("None", 21),
                button="left",
            ),
            _event(8700, "trigger", name="repeat_button_pressed"),
            _event(9300, "trigger", name="failure_message_shown"),
            _event(
                9900,
                "click",
                target=_target_gump_button("None", 0),
                button="left",
            ),
            _event(10500, "trigger", name="message_closed"),
        ],
    )


def _variant(
    scenario_id,
    name,
    *,
    description,
    seconds,
    script,
    required_triggers,
    required_server_triggers,
    measured_checks,
    visual_checks,
    expected_triggers=(),
    required_fields=None,
):
    return {
        "scenario_id": scenario_id,
        "variant": name,
        "description": description,
        "seconds": seconds,
        "script_builder": script,
        "required_triggers": tuple(required_triggers),
        "required_server_triggers": tuple(required_server_triggers),
        "measured_checks": tuple(measured_checks),
        "visual_checks": tuple(visual_checks),
        "expected_triggers": tuple(expected_triggers),
        "required_fields": tuple(required_fields or observations.DEFAULT_REQUIRED_FIELDS),
    }


SCENARIOS = {
    "01": {
        "id": "01",
        "setup_id": "01",
        "name": "Two identical sheep cross",
        "role_map": {"sheep_a": "sheep-a", "sheep_b": "sheep-b"},
        "variants": {
            "crossing": _variant(
                "01",
                "crossing",
                description="Two identical sheep cross while sheep-a's health bar is open.",
                seconds=7,
                script=_build_01,
                required_triggers=(
                    "bar_drag_created",
                    "crossing_completed",
                    "bar_selected",
                    "sheep_b_world_clicked",
                ),
                required_server_triggers=("bar_requested", "sheep_crossed"),
                measured_checks=("health_bar_count", "bar_target_serial", "world_target_serial"),
                visual_checks=("bar_stays_with_original", "damage_updates_original_only"),
                expected_triggers=("health_update",),
            )
        },
    },
    "02": {
        "id": "02",
        "setup_id": "02",
        "name": "Full backpack",
        "role_map": {
            "full_bag": "bag-full",
            "empty_bag": "bag-empty",
            "unstackable_item": "item",
        },
        "variants": {
            "full-bag-rejected": _variant(
                "02",
                "full-bag-rejected",
                description="Drop the unstackable item into the full bag and wait for rejection.",
                seconds=6,
                script=_build_02_full,
                required_triggers=("pickup_item", "drop_into_full_bag", "rejection_received"),
                required_server_triggers=("full_bag_rejected",),
                measured_checks=(
                    "pickup_drop_order",
                    "rejected_drop_restores_parent",
                    "held_flag_clears",
                ),
                visual_checks=("exactly_one_copy_no_ghost",),
            ),
            "empty-bag-success": _variant(
                "02",
                "empty-bag-success",
                description="Retry the dropped item into the empty bag and verify its parent.",
                seconds=8,
                script=_build_02_empty,
                required_triggers=("pickup_item", "drop_into_empty_bag", "drop_accepted"),
                required_server_triggers=("empty_bag_drop",),
                measured_checks=(
                    "second_pickup_succeeds",
                    "item_parent_correct",
                    "held_flag_clears",
                ),
                visual_checks=("exactly_one_copy_no_ghost",),
            ),
        },
    },
    "06": {
        "id": "06",
        "setup_id": "06",
        "name": "Last bandage",
        "role_map": {"last_bandage": "bandage"},
        "variants": {
            "last-bandage": _variant(
                "06",
                "last-bandage",
                description="Use the final bandage on the player's open health bar and wait for the heal.",
                seconds=15,
                script=_build_06,
                required_triggers=(
                    "bandage_double_clicked",
                    "player_bar_targeted",
                    "target_cursor_cleared",
                    "heal_applied",
                ),
                required_server_triggers=(
                    "bandage_target_requested",
                    "bandage_consumed",
                    "heal_applied",
                ),
                measured_checks=(
                    "one_use_one_target_reply",
                    "bandage_consumed",
                    "target_cursor_clears",
                    "hp_changes_delayed",
                ),
                visual_checks=("bandage_disappears", "bar_fills_without_reopen"),
                expected_triggers=("health_update",),
            )
        },
    },
    "09": {
        "id": "09",
        "setup_id": "09",
        "name": "Movement correction on a bridge",
        "role_map": {},
        "variants": {
            "movement-correction": _variant(
                "09",
                "movement-correction",
                description="Hold right mouse across the bridge, turn into the rejection and stop.",
                seconds=8,
                script=_build_09,
                required_triggers=(
                    "movement_requested",
                    "scripted_rejection",
                    "direction_changed",
                    "movement_stopped",
                ),
                required_server_triggers=("first_walk", "movement_rejected"),
                measured_checks=(
                    "walk_order",
                    "facing_recovery",
                    "final_tile",
                    "recovery_walk_requests",
                ),
                visual_checks=("single_camera_follow_no_second_snap", "no_walk_in_place"),
            )
        },
    },
    "13": {
        "id": "13",
        "setup_id": "13",
        "name": "Death with an active spell cursor",
        "role_map": {"spell_scroll": "spell-scroll"},
        "variants": {
            "lethal-then-resurrect": _variant(
                "13",
                "lethal-then-resurrect",
                description="Arm a spell cursor, take lethal damage, try the pending target and accept resurrection.",
                seconds=14,
                script=_build_13,
                required_triggers=(
                    "cursor_armed",
                    "lethal_damage",
                    "death_state_entered",
                    "pending_target_attempted",
                    "resurrection_offered",
                    "resurrection_accepted",
                    "paperdoll_reopened",
                ),
                required_server_triggers=(
                    "spell_cursor_active",
                    "lethal_damage",
                    "resurrection_offered",
                    "resurrected",
                    "paperdoll_requested",
                ),
                measured_checks=(
                    "hp_after_death",
                    "cursor_state_cleared",
                    "no_stale_target_reply",
                    "health_restored",
                    "body_graphic_restored",
                    "death_flag",
                    "resurrection_gump_reply",
                ),
                visual_checks=("ghost_palette_death_view", "restored_paperdoll"),
            )
        },
    },
    "21": {
        "id": "21",
        "setup_id": "21",
        "name": "Rising treasure chest",
        "role_map": {"treasure_map": "treasure-map", "shovel": "shovel"},
        "variants": {
            "rising-chest": _variant(
                "21",
                "rising-chest",
                description="Dig at the map site and click the surfaced chest among guardians.",
                seconds=37,
                script=_build_21,
                required_triggers=(
                    "digging_started",
                    "chest_rising_started",
                    "chest_surfaced",
                    "guardians_spawned",
                    "chest_use_clicked",
                ),
                required_server_triggers=(
                    "dig_target_requested",
                    "chest_rising_started",
                    "chest_risen",
                    "guardians_spawned",
                ),
                measured_checks=(
                    "final_use_serial",
                    "target_coordinates",
                    "chest_z_identity_samples",
                ),
                visual_checks=("one_rising_chest_dirt_layering_no_duplicate",),
            )
        },
    },
    "07": {
        "id": "07",
        "setup_id": "07",
        "name": "The disappearing target",
        "role_map": {
            "spell_scroll": "spell-scroll",
            "target_a": "target-a",
            "target_b": "target-b",
        },
        "variants": {
            "vacated-pixel-cancel": _variant(
                "07",
                "vacated-pixel-cancel",
                description="Click the removed creature's vacated pixel, then cancel any remaining cursor with Escape.",
                seconds=9,
                script=_build_07,
                required_triggers=(
                    "spell_target_requested",
                    "target_a_removed",
                    "vacated_pixel_clicked",
                    "escape_cancelled",
                ),
                required_server_triggers=("spell_target_requested", "target_a_removed"),
                measured_checks=(
                    "actual_recipient_or_cancel",
                    "removed_serial_not_reused",
                ),
                visual_checks=("highlight_cursor_clear_together",),
                expected_triggers=("object_disappeared",),
            )
        },
    },
    "08": {
        "id": "08",
        "setup_id": "08",
        "name": "Poison at half health",
        "role_map": {"helper": "helper"},
        "variants": {
            "poison-cure-heal": _variant(
                "08",
                "poison-cure-heal",
                description="Keep the player bar open, tick poison at half health, cure and observe the delayed heal.",
                seconds=9,
                script=_build_08,
                required_triggers=("poison_tick", "cure_used", "heal_applied"),
                required_server_triggers=("poison_tick", "cure_used", "heal_applied"),
                measured_checks=("hp_progression",),
                visual_checks=("bar_switches_at_cure_not_heal",),
                expected_triggers=("health_update",),
            )
        },
    },
    "10": {
        "id": "10",
        "setup_id": "10",
        "name": "Loot before the corpse disappears",
        "role_map": {"corpse": "corpse", "item_a": "item-a", "item_b": "item-b"},
        "variants": {
            "corpse-decay-loot": _variant(
                "10",
                "corpse-decay-loot",
                description="Loot the first item, pick up the second immediately before corpse decay and attempt a drop.",
                seconds=12,
                script=_build_10,
                required_triggers=(
                    "first_item_looted",
                    "corpse_near_decay",
                    "second_item_picked_up",
                    "corpse_deleted",
                    "drop_attempted",
                ),
                required_server_triggers=(
                    "first_item_looted",
                    "corpse_near_decay",
                    "second_item_picked_up",
                    "corpse_deleted",
                    "drop_attempted",
                ),
                measured_checks=(
                    "held_state_and_action_order",
                    "item_ownership_after_decay",
                    "container_closed",
                ),
                visual_checks=("no_orphaned_loot_window",),
                expected_triggers=("object_disappeared",),
            )
        },
    },
    "03": {
        "id": "03",
        "setup_id": "03",
        "name": "The wrong side of the door",
        "role_map": {"door": "door", "object": "object"},
        "variants": {
            "diagonal-door": _variant(
                "03",
                "diagonal-door",
                description="Try the blocked diagonal route, open the door, move through and use the object beyond it.",
                seconds=11,
                script=_build_03,
                required_triggers=(
                    "diagonal_route_attempted",
                    "door_opened",
                    "moved_through_door",
                    "object_used",
                ),
                required_server_triggers=(
                    "diagonal_route_attempted",
                    "door_opened",
                    "moved_through_door",
                    "object_used",
                ),
                measured_checks=(
                    "position_facing_recover",
                    "single_object_use",
                    "door_use_serial",
                ),
                visual_checks=("open_door_footprint_no_intercept",),
            )
        },
    },
    "04": {
        "id": "04",
        "setup_id": "04",
        "name": "Dress in a hurry",
        "role_map": {
            "sword": "sword",
            "shield": "shield",
            "two_handed_weapon": "two-hand",
        },
        "variants": {
            "equip-conflict": _variant(
                "04",
                "equip-conflict",
                description="Attempt the two-handed weapon, follow the reference conflict outcome and restore the original sword and shield.",
                seconds=11,
                script=_build_04,
                required_triggers=(
                    "two_handed_equip_attempted",
                    "conflict_reported",
                    "gear_restored",
                ),
                required_server_triggers=(
                    "two_handed_equip_attempted",
                    "conflict_reported",
                    "gear_restored",
                ),
                measured_checks=(
                    "equip_action_order",
                    "item_equipped_serials",
                    "equipment_layers",
                    "displaced_items",
                ),
                visual_checks=("paperdoll_world_agree",),
            )
        },
    },
    "05": {
        "id": "05",
        "setup_id": "05",
        "name": "One coin short",
        "role_map": {"item_a": "item-a", "item_b": "item-b"},
        "variants": {
            "insufficient-funds-reject": _variant(
                "05",
                "insufficient-funds-reject",
                description="Submit the full basket with one gold short and observe the rejection.",
                seconds=11,
                script=_build_05_insufficient,
                required_triggers=(
                    "vendor_opened",
                    "purchase_submitted",
                    "insufficient_funds_reply",
                ),
                required_server_triggers=(
                    "vendor_opened",
                    "purchase_submitted",
                    "insufficient_funds_reply",
                ),
                measured_checks=(
                    "vendor_replies",
                    "gold_total",
                    "inventory_totals",
                ),
                visual_checks=("rejection_readable_and_quantities_usable",),
            ),
            "reduced-basket-purchase": _variant(
                "05",
                "reduced-basket-purchase",
                description="Reduce the basket by one item and complete the purchase once.",
                seconds=11,
                script=_build_05_reduced,
                required_triggers=(
                    "vendor_opened",
                    "basket_reduced",
                    "purchase_accepted",
                ),
                required_server_triggers=(
                    "vendor_opened",
                    "purchase_submitted",
                    "purchase_accepted",
                ),
                measured_checks=(
                    "vendor_replies",
                    "gold_and_inventory_delta",
                    "purchase_reply",
                ),
                visual_checks=("purchase_updates_once",),
            ),
        },
    },
    "11": {
        "id": "11",
        "setup_id": "11",
        "name": "The house that eats clicks",
        "role_map": {
            "chest": "chest",
            "sign": "sign",
            "roof": "roof",
            "door": "door",
        },
        "variants": {
            "roof-click-ownership": _variant(
                "11",
                "roof-click-ownership",
                description="Enter the house, use the chest under the roof, leave and use the exterior sign from outside.",
                seconds=14,
                script=_build_11,
                required_triggers=(
                    "entered_house",
                    "chest_used",
                    "left_house",
                    "sign_used",
                ),
                required_server_triggers=(
                    "entered_house",
                    "chest_used",
                    "left_house",
                    "sign_used",
                ),
                measured_checks=("chest_use_serial", "sign_use_serial"),
                visual_checks=("roof_clipping_and_click_ownership",),
            )
        },
    },
    "12": {
        "id": "12",
        "setup_id": "12",
        "name": "Craft with the last ingot",
        "role_map": {"tool": "tool", "ingot": "ingot"},
        "variants": {
            "craft-repeat-failure": _variant(
                "12",
                "craft-repeat-failure",
                description="Craft one guaranteed item, select the repeat action and close the resulting failure message.",
                seconds=12,
                script=_build_12,
                required_triggers=(
                    "craft_button_pressed",
                    "craft_succeeded",
                    "repeat_button_pressed",
                    "failure_message_shown",
                    "message_closed",
                ),
                required_server_triggers=(
                    "craft_succeeded",
                    "failure_message_shown",
                    "message_closed",
                ),
                measured_checks=(
                    "gump_button_replies",
                    "tool_uses",
                    "resource_deltas",
                ),
                visual_checks=("gump_updates_in_place_failure_visible",),
            )
        },
    },
}


def resolve(scenario_id, variant=None):
    """Return a merged variant definition for a catalog scenario ID."""
    key = str(scenario_id)
    if key not in SCENARIOS:
        raise ValueError(f"Unknown differential scenario {scenario_id!r}")
    scenario = SCENARIOS[key]
    variants = scenario["variants"]
    if variant is None:
        if len(variants) != 1:
            raise ValueError(
                f"Scenario {key} has variants {sorted(variants)}; choose --variant"
            )
        variant = next(iter(variants))
    if variant not in variants:
        raise ValueError(
            f"Unknown variant {variant!r} for scenario {key}; expected one of {sorted(variants)}"
        )
    merged = dict(variants[variant])
    merged["scenario"] = scenario
    merged["setup_id"] = scenario["setup_id"]
    return merged


def map_roles(setup_id, raw_roles, extra=None):
    """Map setup outcome snake_case roles to catalog/observation role names."""
    mapping = SCENARIOS.get(str(setup_id), {}).get("role_map", {})
    result = {}
    if isinstance(raw_roles, dict):
        for role, serial in raw_roles.items():
            if not isinstance(role, str):
                continue
            result[mapping.get(role, role)] = serial
    if isinstance(extra, dict):
        result.update(extra)
    return observations.normalize_roles(result)


def watch_payload(setup_id, outcome_doc, roles):
    """Return the runtime metadata written for the live ClassicUO script/driver.

    Roles stay flat for existing scenarios.  Scenarios 07, 10 and 21 also
    publish named points (and 21 the chest serial) without adding them to
    observation role aliases, so replay aliases stay stable across live and
    offline runs.
    """
    payload = dict(roles or {})
    setup_key = str(setup_id)
    if setup_key not in ("03", "07", "10", "11", "21"):
        return payload
    doc = outcome_doc if isinstance(outcome_doc, dict) else {}
    points = {}
    case = doc.get("case") if isinstance(doc.get("case"), dict) else {}

    def add_point(name, raw):
        if isinstance(raw, dict) and all(
            type(raw.get(key)) is int for key in ("x", "y", "z")
        ):
            points[name] = {
                "x": raw["x"],
                "y": raw["y"],
                "z": raw["z"],
            }

    if setup_key == "21":
        add_point("dig-site", case.get("dig_site"))
    elif setup_key == "07":
        add_point("vacated-pixel", case.get("vacated_pixel"))
    elif setup_key == "03":
        add_point("door-footprint", case.get("door_closed"))
        add_point("object-tile", case.get("object_location"))
        add_point("player-start", case.get("player_start"))
    elif setup_key == "11":
        add_point("door-tile", case.get("door_tile"))
        add_point("chest-tile", case.get("chest_tile"))
        add_point("sign-tile", case.get("sign_tile"))
        add_point("inside-stand", case.get("inside_stand"))
        add_point("outside-stand", case.get("outside_stand"))
    else:
        add_point("corpse-tile", case.get("corpse_location"))

    entities = {}
    if setup_key == "21":
        for trigger in doc.get("triggers_fired") or []:
            if not isinstance(trigger, dict):
                continue
            if trigger.get("name") not in ("chest_rising_started", "chest_risen"):
                continue
            details = trigger.get("details") if isinstance(trigger.get("details"), dict) else {}
            serial = details.get("chest_serial")
            if isinstance(serial, int) and not isinstance(serial, bool) and serial > 0:
                entities["chest"] = serial
                break
    if points or entities:
        result = {"roles": payload}
        if points:
            result["points"] = points
        if entities:
            result["entities"] = entities
        return result
    return payload


def required_triggers_for(setup_id, variant=None):
    if str(setup_id) in SCENARIOS and variant is not None:
        return resolve(setup_id, variant)["required_server_triggers"]
    return server_setups.required_triggers_for(setup_id, variant)


def variant_for(setup_id):
    scenario = SCENARIOS.get(str(setup_id))
    if not scenario:
        return None
    if len(scenario["variants"]) == 1:
        return next(iter(scenario["variants"]))
    return None


def validate_script(script):
    """Return human-readable problems with a live script document."""
    problems = []
    if not isinstance(script, dict):
        return ["script must be a JSON object"]
    if script.get("schema") != SCRIPT_SCHEMA:
        problems.append(f"script schema must be {SCRIPT_SCHEMA}")
    events = script.get("events")
    if not isinstance(events, list):
        return [*problems, "script events must be a list"]

    def check_target(target, where):
        if not isinstance(target, dict):
            problems.append(f"{where}: target must be an object")
            return
        kind = target.get("kind", "point")
        if kind not in TARGET_KINDS:
            problems.append(f"{where}: unknown target kind {kind!r}")
        for key in ("role", "container", "item", "button"):
            if key in target and not isinstance(target[key], str):
                problems.append(f"{where}: target {key} must be a string")
        if kind in (
            "entity",
            "mobile",
            "role",
            "item",
            "health_bar",
            "named_point",
            "script_entity",
        ) and not target.get("role"):
            problems.append(f"{where}: target kind {kind} needs role")
        if kind == "container_item" and not (target.get("container") and target.get("item")):
            problems.append(f"{where}: container_item needs container and item")
        if kind == "topbar_button" and not target.get("button"):
            problems.append(f"{where}: topbar_button needs button")
        if kind == "gump" and not target.get("gump_type"):
            problems.append(f"{where}: gump target needs gump_type")
        if kind == "gump_button":
            if not target.get("gump_type"):
                problems.append(f"{where}: gump_button needs gump_type")
            if type(target.get("button_id")) is not int:
                problems.append(f"{where}: gump_button needs integer button_id")
        if kind == "gump_control":
            if not isinstance(target.get("gump_type"), str) or not target.get("gump_type"):
                problems.append(f"{where}: gump_control needs string gump_type")
            control = target.get("control")
            if not isinstance(control, str) or control not in (
                "shop_item",
                "accept",
                "clear",
                "plus",
                "minus",
            ):
                problems.append(f"{where}: gump_control has invalid control {control!r}")
            elif control in ("shop_item", "plus", "minus") and not target.get("item"):
                problems.append(f"{where}: gump_control {control} needs item")
        if kind == "offset":
            if "of" not in target:
                problems.append(f"{where}: offset target needs of")
            else:
                check_target(target["of"], where + ".of")
            for key in ("dx", "dy"):
                if type(target.get(key)) is not int:
                    problems.append(f"{where}: offset target needs integer {key}")
        for key in ("x", "y", "z", "dx", "dy", "button_id"):
            if key in target and type(target[key]) is not int:
                problems.append(f"{where}: target {key} must be an integer")

    last_at = -1
    for index, event in enumerate(events):
        where = f"event[{index}]"
        if not isinstance(event, dict):
            problems.append(f"{where}: event must be an object")
            continue
        op = event.get("op")
        if op not in ALLOWED_OPS:
            problems.append(f"{where}: unsupported op {op!r}")
        at_ms = event.get("at_ms")
        if type(at_ms) is not int or at_ms < 0:
            problems.append(f"{where}: at_ms must be a non-negative integer")
        elif at_ms < last_at:
            problems.append(f"{where}: events must be ordered by at_ms")
        else:
            last_at = at_ms
        if "target" in event:
            check_target(event["target"], where + ".target")
        if "from" in event:
            check_target(event["from"], where + ".from")
        if "to" in event:
            check_target(event["to"], where + ".to")
        if op in ("click", "double_click", "pointer_move", "move") and "target" not in event:
            if not all(type(event.get(k)) is int for k in ("x", "y")):
                problems.append(f"{where}: {op} needs target or integer x/y")
        if op == "drag" and "from" not in event:
            problems.append(f"{where}: drag needs from")
        if op == "scroll":
            if event.get("button", "up") not in ("up", "down"):
                problems.append(f"{where}: scroll button must be up or down")
        elif op in ("pointer_down", "pointer_up", "down", "up", "click", "double_click", "drag"):
            if event.get("button", "left") not in ("left", "right"):
                problems.append(f"{where}: pointer button must be left or right")
        if op in ("key", "keydown", "keyup"):
            key = event.get("key")
            if not (
                (isinstance(key, int) and not isinstance(key, bool))
                or (isinstance(key, str) and key.lower() in ALLOWED_KEYS)
            ):
                problems.append(f"{where}: unsupported key {key!r}")
        if op == "trigger" and not (isinstance(event.get("name"), str) and event["name"]):
            problems.append(f"{where}: trigger needs a non-empty name")
    return problems


def build_script(variant_def, roles=None, outcome=None):
    script = variant_def["script_builder"](roles or {}, outcome or {})
    problems = validate_script(script)
    if problems:
        raise ValueError("Invalid scenario script: " + "; ".join(problems))
    return script


# ---------------------------------------------------------------------------
# Evidence extraction and checks


def _server_triggers(outcome):
    fired = {}
    for trigger in (outcome or {}).get("triggers_fired") or []:
        if isinstance(trigger, dict) and isinstance(trigger.get("name"), str):
            fired[trigger["name"]] = trigger
    return fired


def _markers(rows):
    markers = []
    for row in rows:
        for name in row.get("manual_triggers") or []:
            if isinstance(name, str) and name:
                markers.append(name)
    return markers


def _actions(rows):
    out = []
    for row in rows:
        index = row.get("index")
        for action in row.get("actions") or []:
            if isinstance(action, dict):
                out.append((index, action))
    return out


def _states(rows):
    return [row.get("state") or {} for row in rows if isinstance(row.get("state"), dict)]


def _mobile(state, role):
    for entry in state.get("mobiles") or []:
        if entry.get("role") == role:
            return entry
    return None


def _items(state, role):
    return [entry for entry in state.get("items") or [] if entry.get("role") == role]


def _health_bars(state):
    return [entry for entry in state.get("gumps") or [] if entry.get("gump_type") == "HealthBar"]


def _action_is(action, name, **fields):
    if action.get("action") != name:
        return False
    for key, value in fields.items():
        if action.get(key) != value:
            return False
    return True


def _action_events(rows, name, **fields):
    return [
        (index, action)
        for index, action in _actions(rows)
        if _action_is(action, name, **fields)
    ]


def _late_action_events(rows, name, **fields):
    # Ignore actions emitted on the world-entry checkpoint (automatic mobile
    # status/single-click handshake before recorded input starts).
    return [
        (index, action)
        for index, action in _action_events(rows, name, **fields)
        if isinstance(index, int) and index > 0
    ]


def _marker_index(rows, name):
    for row in rows:
        if name in (row.get("manual_triggers") or []):
            return row.get("index")
    return None


def _cumulative_ms(rows, target_index):
    total = 0
    for row in rows:
        total += int(row.get("delta") or 0)
        if row.get("index") == target_index:
            return total
    return None


def _input_events(rows, op=None, button=None):
    out = []
    for row in rows:
        index = row.get("index")
        for event in row.get("events") or []:
            if not isinstance(event, dict) or "op" not in event:
                continue
            if op is not None and event.get("op") != op:
                continue
            if button is not None and event.get("button") != button:
                continue
            out.append((index, event))
    return out


def _walk_actions(rows):
    return [
        (index, action)
        for index, action in _actions(rows)
        if action.get("action") == "walk" and isinstance(index, int) and index > 0
    ]


def _state_mobile(state, serial):
    for entry in state.get("mobiles") or []:
        try:
            if int(entry.get("serial") or 0) == int(serial):
                return entry
        except (TypeError, ValueError):
            continue
    return None


def _state_item(state, serial):
    for entry in state.get("items") or []:
        try:
            if int(entry.get("serial") or 0) == int(serial):
                return entry
        except (TypeError, ValueError):
            continue
    return None


def _state_has_gump(state, gump_type=None, *, absent_serial=None):
    for gump in state.get("gumps") or []:
        if gump_type is not None and str(gump.get("gump_type")) != str(gump_type):
            continue
        if absent_serial is not None and gump.get("serial") == absent_serial:
            continue
        return True
    return False


def _serial_alias(serial, roles):
    for role, value in (roles or {}).items():
        if value == serial:
            return role
    return f"serial-{int(serial):08x}"


def _target_reply_events(rows):
    return [
        (index, action)
        for index, action in _actions(rows)
        if action.get("action") in ("target_object", "target_xyz", "target_cancel")
        and isinstance(index, int)
        and index > 0
    ]


def _gump_reply_events(rows, button=None):
    return [
        (index, action)
        for index, action in _actions(rows)
        if action.get("action") == "gump_reply"
        and (button is None or action.get("button") == button)
        and isinstance(index, int)
        and index > 0
    ]


_TWO_HAND_ALIASES = (
    "two-hand",
    "two_hand",
    "two_handed_weapon",
    "two-handed-weapon",
)


def _role_ids(role, roles, outcome=None):
    names = {str(role), str(role).replace("-", "_"), str(role).replace("_", "-")}
    if names & set(_TWO_HAND_ALIASES):
        names.update(_TWO_HAND_ALIASES)
    ids = set()
    for name in names:
        ids.update(_identifiers_for(name, roles, outcome))
    return ids


def _named_role_serial(roles, outcome, *names):
    for name in names:
        serial = _role_serial(roles, outcome, name)
        if serial is not None:
            return serial
    return None


def _late_click_events(rows, role, roles, outcome=None, kinds=("double_click", "single_click")):
    ids = _role_ids(role, roles, outcome)
    matches = []
    for index, action in _actions(rows):
        if not isinstance(index, int) or index <= 0:
            continue
        if action.get("action") not in kinds:
            continue
        if _value_in_ids(action.get("entity"), ids):
            matches.append((index, action))
    return matches


def _direction_number(value):
    if type(value) is int and not isinstance(value, bool):
        return value & 7
    if isinstance(value, str):
        text = value.strip()
        if text in DIRECTION_VALUES:
            return DIRECTION_VALUES[text]
        low = text.lower()
        for name, number in DIRECTION_VALUES.items():
            if name.lower() == low:
                return number
        try:
            return int(text) & 7
        except ValueError:
            return None
    return None


def _point(value):
    if not isinstance(value, dict):
        return None
    if not all(type(value.get(key)) is int and not isinstance(value.get(key), bool) for key in ("x", "y", "z")):
        return None
    return {"x": value["x"], "y": value["y"], "z": value["z"]}


def _player_location(state):
    if not isinstance(state, dict):
        return None
    player = state.get("player") if isinstance(state.get("player"), dict) else {}
    values = {}
    for key in ("x", "y", "z"):
        value = player.get(key)
        if type(value) is not int or isinstance(value, bool):
            value = state.get(key)
        if type(value) is not int or isinstance(value, bool):
            return None
        values[key] = value
    return values


def _player_direction(state):
    if not isinstance(state, dict):
        return None
    player = state.get("player") if isinstance(state.get("player"), dict) else {}
    value = player.get("direction")
    if value is None:
        value = state.get("direction")
    return _direction_number(value)


def _item_parent_category(item, roles, outcome=None):
    if not isinstance(item, dict):
        return "world"
    parent = item.get("parent")
    if parent is None:
        return "world"
    if _value_in_ids(parent, _role_ids("player", roles, outcome)):
        return "player"
    if _value_in_ids(parent, _role_ids("backpack", roles, outcome)):
        return "backpack"
    return _client_parent_category(parent)


def _layer_number(value):
    if type(value) is int and not isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip()
        low = text.lower().replace("_", "")
        mapping = {
            "invalid": 0,
            "onehanded": 1,
            "twohanded": 2,
            "backpack": 21,
        }
        if low in mapping:
            return mapping[low]
        try:
            return int(text)
        except ValueError:
            return None
    return None


def _equipment_map(state, roles, outcome=None):
    result = {}
    if not isinstance(state, dict):
        return result
    for item in state.get("items") or []:
        if not isinstance(item, dict):
            continue
        if _item_parent_category(item, roles, outcome) != "player":
            continue
        layer = _layer_number(item.get("layer"))
        if layer not in (1, 2):
            continue
        role_name = None
        for candidate in ("sword", "shield", "two-hand"):
            ids = _role_ids(candidate, roles, outcome)
            if _value_in_ids(item.get("role"), ids) or _value_in_ids(
                item.get("serial"), ids
            ):
                role_name = candidate
                break
        result[layer] = role_name if role_name is not None else item.get("role")
    return result


def _graphic_int(value):
    if type(value) is int and not isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip()
        try:
            return int(text, 0)
        except ValueError:
            try:
                return int(text, 16)
            except ValueError:
                return None
    return None


def _item_amount(item):
    if not isinstance(item, dict):
        return 0
    amount = item.get("amount")
    if type(amount) is int and not isinstance(amount, bool):
        return amount
    if isinstance(amount, str):
        try:
            return int(amount)
        except ValueError:
            return 0
    return 1 if amount is None else 0


def _backpack_items(state, roles, outcome=None):
    return [
        item
        for item in (state.get("items") if isinstance(state, dict) else []) or []
        if isinstance(item, dict)
        and _item_parent_category(item, roles, outcome) == "backpack"
    ]


def _gold_total(state, roles, outcome=None):
    total = 0
    for item in _backpack_items(state, roles, outcome):
        if _graphic_int(item.get("graphic")) == 0x0EED:
            total += _item_amount(item)
    return total


def _inventory_totals(state, roles, outcome=None):
    totals = {}
    for item in _backpack_items(state, roles, outcome):
        graphic = _graphic_int(item.get("graphic"))
        if graphic is None or graphic == 0x0EED:
            continue
        totals[graphic] = totals.get(graphic, 0) + _item_amount(item)
    return totals


def _client_role_entries(state, role, roles, outcome=None):
    ids = _role_ids(role, roles, outcome)
    entries = []
    for item in (state.get("items") if isinstance(state, dict) else []) or []:
        if not isinstance(item, dict):
            continue
        if _value_in_ids(item.get("role"), ids) or _value_in_ids(
            item.get("serial"), ids
        ):
            entries.append(item)
    return entries


def _client_role_total(state, role, roles, outcome=None, *, parent=None):
    entries = _client_role_entries(state, role, roles, outcome)
    if parent is not None:
        entries = [
            entry
            for entry in entries
            if _item_parent_category(entry, roles, outcome) == parent
        ]
    return sum(_item_amount(entry) for entry in entries), entries


def _state_has_generic_shop_gump(state, roles, outcome=None):
    ids = _role_ids("vendor", roles, outcome)
    for gump in (state.get("gumps") if isinstance(state, dict) else []) or []:
        if not isinstance(gump, dict):
            continue
        if _gump_type_matches(gump, "None") and _value_in_ids(
            gump.get("serial"), ids
        ):
            return True
    return False


def _generic_shop_gump_frames(rows, roles, outcome=None):
    frames = []
    for row in rows:
        if _state_has_generic_shop_gump(row.get("state") or {}, roles, outcome):
            frames.append(row.get("index"))
    return frames


def _details_gold_after(details):
    if not isinstance(details, dict):
        return None
    if "gold_after" in details:
        return details.get("gold_after")
    return details.get("after")


def _stock_map(value):
    if isinstance(value, dict):
        result = {}
        for key, amount in value.items():
            if type(amount) is int and not isinstance(amount, bool):
                result[str(key)] = amount
            elif isinstance(amount, str):
                try:
                    result[str(key)] = int(amount)
                except ValueError:
                    return None
            else:
                return None
        return result
    if isinstance(value, list):
        result = {}
        for entry in value:
            if not isinstance(entry, dict):
                continue
            key = entry.get(
                "serial", entry.get("role", entry.get("item", entry.get("name")))
            )
            amount = entry.get(
                "stock",
                entry.get(
                    "amount",
                    entry.get("quantity", entry.get("count", entry.get("value"))),
                ),
            )
            if key is not None and type(amount) is int and not isinstance(amount, bool):
                result[str(key)] = amount
        return result if result else None
    return None


def _stock_lookup(stock, ids):
    if not isinstance(stock, dict):
        return None
    for key, value in stock.items():
        if _value_in_ids(key, ids):
            return value
        try:
            number = int(str(key), 0)
        except ValueError:
            number = None
        if number is not None and _value_in_ids(number, ids):
            return value
    return None


def _transition_counts(sequence):
    increases = 0
    decreases = 0
    for first, second in zip(sequence, sequence[1:]):
        if second > first:
            increases += 1
        elif second < first:
            decreases += 1
    return increases, decreases


def _raw_trigger_names(outcome):
    names = []
    for trigger in (outcome or {}).get("triggers_fired") or []:
        if isinstance(trigger, dict) and isinstance(trigger.get("name"), str):
            names.append(trigger["name"])
    return names


def _final_server_inventory_entry(outcome, *names):
    final_state = (outcome or {}).get("final_state") if isinstance(outcome, dict) else None
    inventory = final_state.get("inventory") if isinstance(final_state, dict) else None
    if not isinstance(inventory, list):
        return None
    aliases = set()
    for name in names:
        aliases.add(str(name))
        aliases.add(str(name).replace("-", "_"))
        aliases.add(str(name).replace("_", "-"))
    if aliases & set(_TWO_HAND_ALIASES):
        aliases.update(_TWO_HAND_ALIASES)
    for entry in inventory:
        if isinstance(entry, dict) and entry.get("role") in aliases:
            return entry
    return None


def _frame_order(row, fallback=0):
    index = row.get("index")
    return index if isinstance(index, int) and not isinstance(index, bool) else fallback


def _check(condition, evidence):
    return {"status": "passed" if condition else "failed", "evidence": evidence}


def _unavailable(evidence):
    return {"status": "unavailable", "evidence": evidence}


def _role_serial(roles, outcome, role):
    alt = str(role).replace("-", "_")
    sources = [roles]
    if isinstance(outcome, dict):
        sources.append(outcome.get("roles"))
    for source in sources:
        if not isinstance(source, dict):
            continue
        for key in (role, alt):
            value = source.get(key)
            if type(value) is int and value > 0:
                return value
    return None


def _identifiers_for(role, roles, outcome=None):
    ids = {role}
    alt = str(role).replace("-", "_")
    ids.add(alt)
    serial = _role_serial(roles, outcome, role)
    if serial is not None:
        ids.add(serial)
        ids.add(str(serial))
        ids.add(f"serial-{serial:08x}")
    return ids


def _value_in_ids(value, ids):
    if type(value) is int:
        return any(type(item) is int and item == value for item in ids)
    if isinstance(value, str):
        low = value.strip().lower()
        return any(isinstance(item, str) and item.lower() == low for item in ids)
    return False


def _find_mobile_entry(state, role, roles, outcome=None):
    ids = _identifiers_for(role, roles, outcome)
    for entry in state.get("mobiles") or []:
        if not isinstance(entry, dict):
            continue
        if _value_in_ids(entry.get("role"), ids) or _value_in_ids(
            entry.get("serial"), ids
        ):
            return entry
    return None


def _find_item_entries(state, role, roles, outcome=None):
    ids = _identifiers_for(role, roles, outcome)
    matches = []
    for entry in state.get("items") or []:
        if not isinstance(entry, dict):
            continue
        if _value_in_ids(entry.get("role"), ids) or _value_in_ids(
            entry.get("serial"), ids
        ):
            matches.append(entry)
    return matches


def _gump_type_matches(gump, gump_type):
    if not isinstance(gump, dict):
        return False
    return str(gump.get("gump_type") or "").strip().lower() == str(
        gump_type
    ).strip().lower()


def _gumps_of_type(state, gump_type):
    return [
        gump
        for gump in state.get("gumps") or []
        if _gump_type_matches(gump, gump_type)
    ]


def _is_escape_key(key):
    if type(key) is int:
        return key == 27
    if isinstance(key, str):
        return key.strip().lower() in ("escape", "esc", "27")
    return False


def _target_a_removal_frame(rows, roles, outcome):
    seen = False
    state_frame = None
    for row in rows:
        state = row.get("state") or {}
        present = _find_mobile_entry(state, "target-a", roles, outcome) is not None
        if present:
            seen = True
        elif seen:
            state_frame = row.get("index")
            break
    marker_frame = _marker_index(rows, "target_a_removed")
    candidates = [
        frame
        for frame in (state_frame, marker_frame)
        if isinstance(frame, int)
    ]
    return min(candidates) if candidates else None


def _detail_serial(details, *keys):
    if not isinstance(details, dict):
        return None

    def extract(value):
        if type(value) is int and value > 0:
            return value
        if isinstance(value, str):
            text = value.strip()
            if text.isdigit():
                number = int(text)
                return number if number > 0 else None
            if text.lower().startswith("0x"):
                try:
                    number = int(text, 16)
                except ValueError:
                    return None
                return number if number > 0 else None
        if isinstance(value, dict):
            for sub in ("serial", "value"):
                number = extract(value.get(sub))
                if number is not None:
                    return number
        return None

    for key in keys:
        if key in details:
            number = extract(details[key])
            if number is not None:
                return number
    for nested in ("target", "removed", "mobile", "item", "corpse", "player"):
        if isinstance(details.get(nested), dict):
            for key in keys:
                number = extract(details[nested].get(key))
                if number is not None:
                    return number
            number = extract(details[nested].get("serial"))
            if number is not None:
                return number
    return None


def _hits_pair(details):
    if not isinstance(details, dict):
        return None, None

    def as_int(value):
        return value if type(value) is int else None

    def from_dict(container):
        if not isinstance(container, dict):
            return None
        for key in ("hits", "hp", "health", "hitpoints", "value"):
            value = as_int(container.get(key))
            if value is not None:
                return value
        return None

    before = None
    after = None
    for key in (
        "hits_before",
        "before_hits",
        "hp_before",
        "health_before",
        "hits_from",
        "from_hits",
        "hitpoints_before",
    ):
        before = as_int(details.get(key))
        if before is not None:
            break
    for key in (
        "hits_after",
        "after_hits",
        "hp_after",
        "health_after",
        "hits_to",
        "to_hits",
        "hitpoints_after",
    ):
        after = as_int(details.get(key))
        if after is not None:
            break
    if before is None:
        for key in ("before", "from"):
            before = from_dict(details.get(key))
            if before is not None:
                break
    if after is None:
        for key in ("after", "to"):
            after = from_dict(details.get(key))
            if after is not None:
                break
    if before is None:
        for key, value in details.items():
            if (
                isinstance(key, str)
                and key.lower().endswith("_before")
                and "max" not in key.lower()
            ):
                before = as_int(value)
                if before is not None:
                    break
    if after is None:
        for key, value in details.items():
            if (
                isinstance(key, str)
                and key.lower().endswith("_after")
                and "max" not in key.lower()
            ):
                after = as_int(value)
                if after is not None:
                    break
    if after is None:
        for key in ("hits", "hp", "health", "hitpoints"):
            after = as_int(details.get(key))
            if after is not None:
                break
    if before is None and after is not None:
        if any(key in details for key in ("hits", "hp", "health", "hitpoints")):
            before = after
    return before, after


def _player_hits(state):
    if not isinstance(state, dict):
        return None
    player = state.get("player")
    if isinstance(player, dict):
        hits = player.get("hits")
        if type(hits) is int:
            return hits
    hits = state.get("hits")
    return hits if type(hits) is int else None


def _ordered_server_triggers(outcome):
    records = []
    raw = (outcome or {}).get("triggers_fired") if isinstance(outcome, dict) else []
    for index, trigger in enumerate(raw or []):
        if not isinstance(trigger, dict) or not isinstance(trigger.get("name"), str):
            continue
        step = trigger.get("step")
        at = trigger.get("at")
        if type(step) is int:
            key = (0, step, "" if at is None else str(at), index)
        elif isinstance(at, str) and at:
            key = (1, 0, at, index)
        else:
            key = (2, 0, "", index)
        records.append((key, trigger["name"], trigger))
    records.sort(key=lambda item: item[0])
    return records


def _normalize_parent_role(value, roles):
    if value is None or isinstance(value, bool):
        return None
    if type(value) is int:
        if value in (0, 0xFFFFFFFF, 0xFFFF):
            return "world"
        for role in ("backpack", "player", "corpse", "item-a", "item-b"):
            if _role_serial(roles, None, role) == value:
                return role
        return f"serial-{value & 0xFFFFFFFF:08x}"
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        low = text.lower()
        if low in (
            "none",
            "null",
            "world",
            "ground",
            "0",
            "0xffffffff",
            "ffffffff",
            "0xffff",
            "serial-ffffffff",
            "serial-0000ffff",
        ):
            return "world"
        if low.startswith("serial-"):
            try:
                serial = int(low[7:], 16)
            except ValueError:
                return low
            return _normalize_parent_role(serial, roles)
        return low
    return None


def _final_inventory_entry(outcome, role):
    if not isinstance(outcome, dict):
        return None
    final_state = outcome.get("final_state")
    inventory = final_state.get("inventory") if isinstance(final_state, dict) else None
    if not isinstance(inventory, list):
        return None
    aliases = {
        role,
        str(role).replace("-", "_"),
        str(role).replace("_", "-"),
    }
    for entry in inventory:
        if isinstance(entry, dict) and entry.get("role") in aliases:
            return entry
    return None


def _inventory_parent(entry, roles):
    if not isinstance(entry, dict):
        return None
    for key in ("parent_role", "parent", "container_role", "container"):
        if key in entry:
            parent = _normalize_parent_role(entry.get(key), roles)
            if parent is not None:
                return parent
    if "parent_serial" in entry:
        return _normalize_parent_role(entry.get("parent_serial"), roles)
    return None


def _entry_deleted(entry):
    if not isinstance(entry, dict):
        return None
    value = entry.get("deleted")
    return value if isinstance(value, bool) else None


def _details_parent_role(details, roles):
    if not isinstance(details, dict):
        return None
    for key in (
        "item_parent_role",
        "parent_role",
        "dropped_parent_role",
        "drop_parent_role",
        "to_parent_role",
        "target_parent_role",
        "new_parent_role",
        "destination_role",
        "container_role",
        "final_parent_role",
        "parent",
        "destination",
        "container",
    ):
        if key not in details:
            continue
        value = details[key]
        if isinstance(value, dict):
            for sub in ("role", "parent_role", "serial"):
                if sub in value:
                    parent = _normalize_parent_role(value[sub], roles)
                    if parent is not None:
                        return parent
        else:
            parent = _normalize_parent_role(value, roles)
            if parent is not None:
                return parent
    for key in ("parent_serial", "container_serial", "destination_serial"):
        if key in details:
            parent = _normalize_parent_role(details[key], roles)
            if parent is not None:
                return parent
    for nested in ("final", "item", "destination"):
        if isinstance(details.get(nested), dict):
            parent = _details_parent_role(details[nested], roles)
            if parent is not None:
                return parent
    return None


def _details_deleted(details):
    if not isinstance(details, dict):
        return None
    value = details.get("deleted")
    if isinstance(value, bool):
        return value
    for nested in ("final", "item"):
        if isinstance(details.get(nested), dict):
            value = details[nested].get("deleted")
            if isinstance(value, bool):
                return value
    return None


def _client_parent_category(parent):
    if parent is None:
        return "world"
    if isinstance(parent, str):
        low = parent.strip().lower()
        if low in (
            "world",
            "ground",
            "serial-ffffffff",
            "serial-0000ffff",
            "0xffffffff",
            "",
        ):
            return "world"
        return low
    if type(parent) is int:
        if parent in (0, 0xFFFFFFFF, 0xFFFF):
            return "world"
    return str(parent).lower()


def _valid_point(value):
    return isinstance(value, dict) and all(
        type(value.get(key)) is int for key in ("x", "y", "z")
    )


def _container_is_player(value, roles, outcome=None):
    return _value_in_ids(value, _identifiers_for("player", roles, outcome))


def _container_is_ground(value):
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip().lower() in (
            "world",
            "ground",
            "none",
            "serial-ffffffff",
            "serial-0000ffff",
            "0xffffffff",
            "",
        )
    if type(value) is int:
        return value in (0, 0xFFFFFFFF, 0xFFFF)
    return False


def _corpse_disappearance_frame(rows, roles, outcome):
    seen = False
    for row in rows:
        state = row.get("state") or {}
        entries = _find_item_entries(state, "corpse", roles, outcome)
        if entries:
            seen = True
        elif seen:
            return row.get("index")
    return None


def _state_has_corpse_container_gump(state, roles, outcome):
    ids = _identifiers_for("corpse", roles, outcome)
    for gump in _gumps_of_type(state, "Container"):
        if _value_in_ids(gump.get("serial"), ids):
            return True
    return False


def _held_item_matches(state, role, roles, outcome):
    if not isinstance(state, dict) or state.get("held") is not True:
        return False
    held = state.get("held_item")
    if not isinstance(held, dict):
        return False
    ids = _identifiers_for(role, roles, outcome)
    return _value_in_ids(held.get("role"), ids) or _value_in_ids(
        held.get("serial"), ids
    )


def _trigger_evidence(scenario_id, variant_def, outcome, rows, roles):
    server = _server_triggers(outcome)
    markers = _markers(rows)
    marker_set = set(markers)
    actions = [action for _, action in _actions(rows)]
    states = _states(rows)
    final = states[-1] if states else {}
    evidence = {}

    def entry(name, *, server_names=(), client=()):
        server_present = [s for s in server_names if s in server]
        client_present = list(client)
        evidence[name] = {
            "server": server_present,
            "client": client_present,
            "satisfied": bool(server_present or client_present),
        }

    if scenario_id == "01":
        bar_gump = any(
            g.get("serial") == "sheep-a" and g.get("gump_type") == "HealthBar"
            for state in states
            for g in state.get("gumps") or []
        )
        status_req = bool(
            _late_action_events(rows, "status_request", entity="sheep-a")
        )
        entry(
            "bar_drag_created",
            server_names=("bar_requested",),
            client=(
                [marker for marker in ("bar_drag_created",) if marker in marker_set]
                + (["status_request:sheep-a"] if status_req else [])
                + (["health_bar:sheep-a"] if bar_gump else [])
            ),
        )
        # The server evidence plus client status request/gump must all exist.
        evidence["bar_drag_created"]["satisfied"] = bool(
            "bar_requested" in server and status_req and bar_gump
        )
        entry("crossing_completed", server_names=("sheep_crossed",))
        entry(
            "bar_selected",
            client=[m for m in ("bar_selected",) if m in marker_set],
        )
        world_click = bool(
            _late_action_events(rows, "single_click", entity="sheep-b")
            or _late_action_events(rows, "double_click", entity="sheep-b")
        )
        entry(
            "sheep_b_world_clicked",
            client=(
                [m for m in ("sheep_b_world_clicked",) if m in marker_set]
                + (["click:sheep-b"] if world_click else [])
            ),
        )
    elif scenario_id == "02":
        pickup = bool(_action_events(rows, "pick_up", entity="item"))
        drop_full = bool(_action_events(rows, "drop", entity="item", container="bag-full"))
        drop_empty = bool(_action_events(rows, "drop", entity="item", container="bag-empty"))
        entry(
            "pickup_item",
            client=([m for m in ("pickup_item",) if m in marker_set] + (["pick_up:item"] if pickup else [])),
        )
        entry(
            "drop_into_full_bag",
            client=(
                [m for m in ("drop_into_full_bag",) if m in marker_set]
                + (["drop:item->bag-full"] if drop_full else [])
            ),
        )
        entry("rejection_received", server_names=("full_bag_rejected",))
        entry(
            "drop_into_empty_bag",
            client=(
                [m for m in ("drop_into_empty_bag",) if m in marker_set]
                + (["drop:item->bag-empty"] if drop_empty else [])
            ),
        )
        entry("drop_accepted", server_names=("empty_bag_drop",))
    elif scenario_id == "06":
        bandage_click = bool(
            _action_events(rows, "double_click", entity="bandage")
        )
        target_reply = bool(_action_events(rows, "target_object", entity="player"))
        entry(
            "bandage_double_clicked",
            server_names=("bandage_target_requested",),
            client=(
                [m for m in ("bandage_double_clicked",) if m in marker_set]
                + (["double_click:bandage"] if bandage_click else [])
            ),
        )
        evidence["bandage_double_clicked"]["satisfied"] = bool(
            "bandage_target_requested" in server and bandage_click
        )
        entry(
            "player_bar_targeted",
            client=(
                [m for m in ("player_bar_targeted",) if m in marker_set]
                + (["target_object:player"] if target_reply else [])
            ),
        )
        target_cleared = final.get("target", {}).get("active") is False and any(
            (state.get("target") or {}).get("active") for state in states
        )
        entry(
            "target_cursor_cleared",
            client=(
                [m for m in ("target_cursor_cleared",) if m in marker_set]
                + (["target_active:false"] if target_cleared else [])
            ),
        )
        start_hits = ((outcome or {}).get("player") or {}).get("hits")
        final_hits = (final.get("player") or {}).get("hits")
        healed = (
            isinstance(start_hits, int)
            and isinstance(final_hits, int)
            and final_hits > start_hits
        )
        client_heal = any(
            t.get("trigger") == "health_update" and "player" in (t.get("entities") or [])
            for row in rows
            for t in row.get("trigger_evidence") or []
        )
        entry(
            "heal_applied",
            server_names=("heal_applied",),
            client=(["health_update:player"] if client_heal else []) + (["hp_after>hp_before"] if healed else []),
        )
        evidence["heal_applied"]["satisfied"] = bool(
            "heal_applied" in server and healed
        )
    elif scenario_id == "09":
        walks = _walk_actions(rows)
        walk_directions = [a.get("direction") for _, a in walks]
        down_right = _input_events(rows, "pointer_down", "right")
        up_right = _input_events(rows, "pointer_up", "right")
        entry(
            "movement_requested",
            server_names=("first_walk",),
            client=(
                [m for m in ("movement_requested",) if m in marker_set]
                + (["pointer_down:right"] if down_right else [])
                + ([f"walk:{d}" for d in walk_directions[:3]])
            ),
        )
        evidence["movement_requested"]["satisfied"] = bool(
            "first_walk" in server and walks and down_right
        )
        rejected = server.get("movement_rejected")
        rejected_info = (rejected or {}).get("details") or {}
        entry(
            "scripted_rejection",
            server_names=("movement_rejected",),
            client=[m for m in ("scripted_rejection",) if m in marker_set],
        )
        evidence["scripted_rejection"]["satisfied"] = bool(
            rejected and rejected_info.get("direction")
            and rejected_info.get("direction") != rejected_info.get("previous_direction")
        )
        entry(
            "direction_changed",
            client=(
                [m for m in ("direction_changed",) if m in marker_set]
                + ([f"walk_directions:{sorted(set(walk_directions))}"] if walks else [])
            ),
        )
        evidence["direction_changed"]["satisfied"] = bool(
            "direction_changed" in marker_set
            and len({d for d in walk_directions if d is not None}) >= 2
        )
        final_states = _states(rows)[-2:]
        positions = [(s.get("x"), s.get("y"), s.get("z")) for s in final_states]
        stopped = bool(
            up_right
            and len(positions) == 2
            and positions[0] == positions[1]
            and not any(index == rows[-1].get("index") for index, _ in walks)
        )
        entry(
            "movement_stopped",
            client=(
                [m for m in ("movement_stopped",) if m in marker_set]
                + (["pointer_up:right"] if up_right else [])
                + (["final_tile_stable"] if stopped else [])
            ),
        )
        evidence["movement_stopped"]["satisfied"] = bool(
            "movement_stopped" in marker_set and stopped
        )
    elif scenario_id == "13":
        target_active_states = [
            row.get("index")
            for row in rows
            if ((row.get("state") or {}).get("target") or {}).get("active") is True
        ]
        target_cancels = [
            (index, action)
            for index, action in _actions(rows)
            if action.get("action") == "target_cancel" and isinstance(index, int) and index > 0
        ]
        scroll_clicks = _action_events(rows, "double_click", entity="spell-scroll")
        entry(
            "cursor_armed",
            server_names=("spell_cursor_active",),
            client=(
                [m for m in ("cursor_armed",) if m in marker_set]
                + (["double_click:spell-scroll"] if scroll_clicks else [])
                + (["target_active"] if target_active_states else [])
                + ([f"target_cancel:{target_cancels[0][0]}"] if target_cancels else [])
            ),
        )
        evidence["cursor_armed"]["satisfied"] = bool(
            "spell_cursor_active" in server
            and scroll_clicks
            and (target_active_states or target_cancels)
        )
        lethal = server.get("lethal_damage")
        lethal_details = (lethal or {}).get("details") or {}
        zero_hits_frames = [
            row.get("index")
            for row in rows
            if ((row.get("state") or {}).get("player") or {}).get("hits") == 0
            or (row.get("state") or {}).get("hits") == 0
        ]
        entry(
            "lethal_damage",
            server_names=("lethal_damage",),
            client=(
                [m for m in ("lethal_damage",) if m in marker_set]
                + (["hits:0"] if zero_hits_frames else [])
                + (["client_health_update"] if any(
                    t.get("trigger") == "health_update" and "player" in (t.get("entities") or [])
                    for row in rows for t in row.get("trigger_evidence") or []
                ) else [])
            ),
        )
        evidence["lethal_damage"]["satisfied"] = bool(
            lethal and lethal_details.get("hits_after") == 0 and zero_hits_frames
        )
        dead_frames = [
            row.get("index")
            for row in rows
            if ((row.get("state") or {}).get("player") or {}).get("dead") is True
        ]
        entry(
            "death_state_entered",
            server_names=("death_state_entered",),
            client=(
                [m for m in ("death_state_entered",) if m in marker_set]
                + (["player_dead"] if dead_frames else [])
            ),
        )
        evidence["death_state_entered"]["satisfied"] = bool(
            dead_frames and "lethal_damage" in server
        )
        death_frame = dead_frames[0] if dead_frames else None
        pointer_down_after_death = [
            (index, event)
            for index, event in _input_events(rows, "pointer_down", "left")
            if death_frame is not None
            and isinstance(index, int)
            and index > death_frame
        ]
        pending_input = pointer_down_after_death[0] if pointer_down_after_death else None
        entry(
            "pending_target_attempted",
            client=(
                [m for m in ("pending_target_attempted",) if m in marker_set]
                + (
                    [f"pointer_click_after_death:{pending_input[0]}"]
                    if pending_input
                    else []
                )
            ),
        )
        evidence["pending_target_attempted"]["satisfied"] = bool(
            "pending_target_attempted" in marker_set and pending_input
        )
        offered = server.get("resurrection_offered")
        generic_gump_frames = [
            row.get("index")
            for row in rows
            if death_frame is not None
            and isinstance(row.get("index"), int)
            and row.get("index") > death_frame
            and _state_has_gump(row.get("state") or {}, "None")
        ]
        entry(
            "resurrection_offered",
            server_names=("resurrection_offered",),
            client=(
                [m for m in ("resurrection_offered",) if m in marker_set]
                + (["gump:None"] if generic_gump_frames else [])
            ),
        )
        evidence["resurrection_offered"]["satisfied"] = bool(
            offered and generic_gump_frames
        )
        gump_replies = _gump_reply_events(rows, button=1)
        post_death_replies = [
            (index, action)
            for index, action in gump_replies
            if death_frame is not None and isinstance(index, int) and index > death_frame
        ]
        resurrected = server.get("resurrected")
        final_state = _states(rows)[-1] if _states(rows) else {}
        final_player = final_state.get("player") or {}
        entry(
            "resurrection_accepted",
            server_names=("resurrected",),
            client=(
                [m for m in ("resurrection_accepted",) if m in marker_set]
                + ([f"gump_reply:1"] if post_death_replies else [])
                + (["player_alive"] if final_player.get("dead") is False else [])
            ),
        )
        evidence["resurrection_accepted"]["satisfied"] = bool(
            resurrected and post_death_replies and final_player.get("dead") is False
        )
        paperdoll_after = [
            row.get("index")
            for row in rows
            if death_frame is not None
            and isinstance(row.get("index"), int)
            and row.get("index") > death_frame
            and ((row.get("state") or {}).get("player") or {}).get("dead") is False
            and _state_has_gump(row.get("state") or {}, "PaperDoll")
        ]
        entry(
            "paperdoll_reopened",
            server_names=("paperdoll_requested",),
            client=(
                [m for m in ("paperdoll_reopened",) if m in marker_set]
                + (["gump:PaperDoll"] if paperdoll_after else [])
            ),
        )
        evidence["paperdoll_reopened"]["satisfied"] = bool(
            "paperdoll_requested" in server and paperdoll_after
        )
    elif scenario_id == "21":
        dig = server.get("dig_target_requested")
        dig_details = (dig or {}).get("details") or {}
        dig_site = dig_details.get("dig_site") or ((outcome or {}).get("case") or {}).get("dig_site")
        target_xyzs = [
            (index, action)
            for index, action in _late_action_events(rows, "target_xyz")
        ]
        matching_targets = [
            (index, action)
            for index, action in target_xyzs
            if isinstance(dig_site, dict)
            and action.get("x") == dig_site.get("x")
            and action.get("y") == dig_site.get("y")
            and action.get("z") == dig_site.get("z")
        ]
        map_targets = _late_action_events(rows, "target_object", entity="treasure-map")
        entry(
            "digging_started",
            server_names=("dig_target_requested",),
            client=(
                [m for m in ("digging_started",) if m in marker_set]
                + (["target_object:treasure-map"] if map_targets else [])
                + ([f"target_xyz:{dig_site}"] if matching_targets else [])
            ),
        )
        evidence["digging_started"]["satisfied"] = bool(
            dig and map_targets and matching_targets
        )
        rising = server.get("chest_rising_started")
        rising_details = (rising or {}).get("details") or {}
        chest_serial = rising_details.get("chest_serial")
        chest_below_frames = []
        chest_by_frame = {}
        if isinstance(chest_serial, int):
            for row in rows:
                state = row.get("state") or {}
                item = _state_item(state, chest_serial)
                if item is not None:
                    z = item.get("z")
                    if isinstance(z, int):
                        chest_by_frame.setdefault(row.get("index"), []).append(z)
                        if isinstance(dig_site, dict) and isinstance(dig_site.get("z"), int) and z < dig_site["z"]:
                            chest_below_frames.append(row.get("index"))
        entry(
            "chest_rising_started",
            server_names=("chest_rising_started",),
            client=(
                [m for m in ("chest_rising_started",) if m in marker_set]
                + (["chest_below_surface"] if chest_below_frames else [])
            ),
        )
        evidence["chest_rising_started"]["satisfied"] = bool(
            rising and isinstance(chest_serial, int) and chest_below_frames
        )
        risen = server.get("chest_risen")
        risen_details = (risen or {}).get("details") or {}
        surfaced_serial = risen_details.get("chest_serial") or chest_serial
        chest_surface_frames = []
        if isinstance(surfaced_serial, int) and isinstance(dig_site, dict):
            for row in rows:
                item = _state_item(row.get("state") or {}, surfaced_serial)
                if item is not None:
                    z = item.get("z")
                    if isinstance(z, int) and isinstance(dig_site.get("z"), int) and z >= dig_site["z"]:
                        chest_surface_frames.append(row.get("index"))
        entry(
            "chest_surfaced",
            server_names=("chest_risen",),
            client=(
                [m for m in ("chest_surfaced",) if m in marker_set]
                + (["chest_at_surface"] if chest_surface_frames else [])
            ),
        )
        evidence["chest_surfaced"]["satisfied"] = bool(
            risen and chest_surface_frames
        )
        guardians = server.get("guardians_spawned")
        guardian_details = (guardians or {}).get("details") or {}
        guardian_serials = [
            s for s in guardian_details.get("serials") or [] if isinstance(s, int)
        ]
        guardian_frames = []
        if guardian_serials:
            for row in rows:
                state = row.get("state") or {}
                observed = [
                    s for s in guardian_serials if _state_mobile(state, s) is not None
                ]
                if observed:
                    guardian_frames.append({"index": row.get("index"), "serials": observed})
        entry(
            "guardians_spawned",
            server_names=("guardians_spawned",),
            client=(
                [m for m in ("guardians_spawned",) if m in marker_set]
                + ([f"guardians_observed:{len(guardian_frames)}"] if guardian_frames else [])
            ),
        )
        evidence["guardians_spawned"]["satisfied"] = bool(
            guardians and guardian_serials and guardian_frames
        )
        expected_alias = _serial_alias(surfaced_serial, roles) if isinstance(surfaced_serial, int) else None
        use_actions = [
            (index, action)
            for index, action in _actions(rows)
            if isinstance(index, int)
            and index > 0
            and action.get("action") in ("double_click", "single_click")
            and expected_alias is not None
            and action.get("entity") == expected_alias
            and (not chest_surface_frames or index >= chest_surface_frames[0])
        ]
        entry(
            "chest_use_clicked",
            client=(
                [m for m in ("chest_use_clicked",) if m in marker_set]
                + ([f"use:{expected_alias}"] if use_actions else [])
            ),
        )
        evidence["chest_use_clicked"]["satisfied"] = bool(use_actions)
    elif scenario_id == "07":
        removal_frame = _target_a_removal_frame(rows, roles, outcome)
        final_target = final.get("target") or {}
        final_target_inactive = final_target.get("active") is False
        spell_clicks = _action_events(rows, "double_click", entity="spell-scroll")
        entry(
            "spell_target_requested",
            server_names=("spell_target_requested",),
            client=(
                [m for m in ("spell_target_requested",) if m in marker_set]
                + (["double_click:spell-scroll"] if spell_clicks else [])
            ),
        )
        evidence["spell_target_requested"]["satisfied"] = bool(
            "spell_target_requested" in server
            or "spell_target_requested" in marker_set
        )
        removal_states = []
        seen_target = False
        for row in rows:
            state = row.get("state") or {}
            present = _find_mobile_entry(state, "target-a", roles, outcome) is not None
            if present:
                seen_target = True
            elif seen_target:
                removal_states.append(row.get("index"))
        entry(
            "target_a_removed",
            server_names=("target_a_removed",),
            client=(
                [m for m in ("target_a_removed",) if m in marker_set]
                + ([f"mobile_removed:{removal_states[0]}"] if removal_states else [])
            ),
        )
        evidence["target_a_removed"]["satisfied"] = "target_a_removed" in server
        left_pointer_frames = [
            index
            for op in ("pointer_down", "pointer_up", "click", "double_click")
            for index, _event_doc in _input_events(rows, op, "left")
            if removal_frame is None
            or (isinstance(index, int) and index >= removal_frame)
        ]
        vacated_marker = "vacated_pixel_clicked" in marker_set
        entry(
            "vacated_pixel_clicked",
            client=(
                [m for m in ("vacated_pixel_clicked",) if m in marker_set]
                + [f"pointer_down:left:{index}" for index in left_pointer_frames]
            ),
        )
        evidence["vacated_pixel_clicked"]["satisfied"] = bool(
            vacated_marker or left_pointer_frames
        )
        escape_frames = [
            index
            for op in ("keydown", "key")
            for index, event_doc in _input_events(rows, op)
            if _is_escape_key(event_doc.get("key"))
        ]
        escape_marker = "escape_cancelled" in marker_set
        entry(
            "escape_cancelled",
            client=(
                [m for m in ("escape_cancelled",) if m in marker_set]
                + [f"escape:{index}" for index in escape_frames]
                + (["target_active:false"] if final_target_inactive else [])
            ),
        )
        evidence["escape_cancelled"]["satisfied"] = bool(
            escape_marker and (escape_frames or final_target_inactive)
        )
    elif scenario_id == "08":
        client_heal = any(
            t.get("trigger") == "health_update" and "player" in (t.get("entities") or [])
            for row in rows
            for t in row.get("trigger_evidence") or []
        )
        for name in ("poison_tick", "cure_used", "heal_applied"):
            client = [m for m in (name,) if m in marker_set]
            if name == "heal_applied" and client_heal:
                client.append("health_update:player")
            entry(name, server_names=(name,), client=client)
            evidence[name]["satisfied"] = name in server
    elif scenario_id == "10":
        for name in (
            "first_item_looted",
            "corpse_near_decay",
            "second_item_picked_up",
            "corpse_deleted",
            "drop_attempted",
        ):
            client = [m for m in (name,) if m in marker_set]
            if name == "drop_attempted":
                drops_b = [
                    index
                    for index, action in _actions(rows)
                    if action.get("action") == "drop"
                    and _value_in_ids(
                        action.get("entity"),
                        _identifiers_for("item-b", roles, outcome),
                    )
                ]
                client.extend(f"drop:item-b:{index}" for index in drops_b)
            entry(name, server_names=(name,), client=client)
            evidence[name]["satisfied"] = name in server
    elif scenario_id == "03":
        diag_details = (server.get("diagonal_route_attempted") or {}).get("details") or {}
        attempt_dir = _direction_number(diag_details.get("direction"))
        if attempt_dir is None:
            attempt_dir = _direction_number(diag_details.get("facing"))
        walks = _walk_actions(rows)
        walk_dirs = [action.get("direction") for _, action in walks]
        diagonal_walk = bool(walks) and (
            any(direction == attempt_dir for direction in walk_dirs)
            if attempt_dir is not None
            else any(direction in (1, 3, 5, 7) for direction in walk_dirs)
        )
        door_clicks = _late_click_events(
            rows, "door", roles, outcome, kinds=("double_click",)
        )
        object_clicks = _late_click_events(
            rows, "object", roles, outcome, kinds=("double_click",)
        )
        entry(
            "diagonal_route_attempted",
            server_names=("diagonal_route_attempted",),
            client=(
                [m for m in ("diagonal_route_attempted",) if m in marker_set]
                + ([f"walk:{d}" for d in walk_dirs[:4]] if walks else [])
            ),
        )
        evidence["diagonal_route_attempted"]["satisfied"] = bool(
            "diagonal_route_attempted" in server
            and (diagonal_walk or "diagonal_route_attempted" in marker_set)
        )
        entry(
            "door_opened",
            server_names=("door_opened",),
            client=(
                [m for m in ("door_opened",) if m in marker_set]
                + (["double_click:door"] if door_clicks else [])
            ),
        )
        evidence["door_opened"]["satisfied"] = bool(
            "door_opened" in server and door_clicks
        )
        entry(
            "moved_through_door",
            server_names=("moved_through_door",),
            client=[m for m in ("moved_through_door",) if m in marker_set],
        )
        evidence["moved_through_door"]["satisfied"] = bool(
            "moved_through_door" in server and "moved_through_door" in marker_set
        )
        entry(
            "object_used",
            server_names=("object_used",),
            client=(
                [m for m in ("object_used",) if m in marker_set]
                + (["double_click:object"] if object_clicks else [])
            ),
        )
        evidence["object_used"]["satisfied"] = bool(
            "object_used" in server and object_clicks
        )
    elif scenario_id == "04":
        for name in (
            "two_handed_equip_attempted",
            "conflict_reported",
            "gear_restored",
        ):
            client = [m for m in (name,) if m in marker_set]
            if name == "two_handed_equip_attempted":
                actions = [
                    action
                    for _, action in _late_action_events(rows, "equip")
                    if _value_in_ids(
                        action.get("entity"),
                        _role_ids("two-hand", roles, outcome),
                    )
                ]
                if actions:
                    client.append("equip:two-hand")
            entry(name, server_names=(name,), client=client)
            evidence[name]["satisfied"] = name in server
    elif scenario_id == "05":
        variant = variant_def["variant"]
        generic_frames = _generic_shop_gump_frames(rows, roles, outcome)
        for name in variant_def["required_triggers"]:
            client = [m for m in (name,) if m in marker_set]
            if name == "vendor_opened":
                entry(
                    name,
                    server_names=("vendor_opened",),
                    client=client + (["gump:None:vendor"] if generic_frames else []),
                )
                evidence[name]["satisfied"] = "vendor_opened" in server
            elif name == "purchase_submitted":
                submitted_marker = "purchase_submitted" in marker_set
                entry(
                    name,
                    server_names=("purchase_submitted",),
                    client=client + (["marker:purchase_submitted"] if submitted_marker else []),
                )
                evidence[name]["satisfied"] = bool(
                    "purchase_submitted" in server
                    and (
                        variant != "insufficient-funds-reject"
                        or submitted_marker
                    )
                )
            elif name == "insufficient_funds_reply":
                entry(name, server_names=(name,), client=client)
                evidence[name]["satisfied"] = name in server
            elif name == "basket_reduced":
                accepted = server.get("purchase_accepted")
                accepted_details = (accepted or {}).get("details") or {}
                case = (outcome or {}).get("case") if isinstance(outcome, dict) else {}
                reduced_cost = (
                    case.get("reduced_basket_cost")
                    if isinstance(case, dict)
                    else None
                )
                if type(reduced_cost) is not int:
                    reduced_cost = 6
                accepted_reduced = bool(
                    variant == "reduced-basket-purchase"
                    and accepted
                    and accepted_details.get("total_cost") == reduced_cost
                )
                entry(
                    name,
                    client=client
                    + (["accepted_reduced_order"] if accepted_reduced else []),
                )
                evidence[name]["satisfied"] = bool(
                    "basket_reduced" in marker_set
                    and (variant != "reduced-basket-purchase" or accepted_reduced)
                )
            elif name == "purchase_accepted":
                entry(
                    name,
                    server_names=("purchase_accepted",),
                    client=client + (["gump:None:vendor"] if generic_frames else []),
                )
                evidence[name]["satisfied"] = "purchase_accepted" in server
    elif scenario_id == "11":
        door_clicks = _late_click_events(
            rows, "door", roles, outcome, kinds=("double_click",)
        )
        chest_clicks = _late_click_events(
            rows, "chest", roles, outcome, kinds=("double_click",)
        )
        sign_clicks = _late_click_events(
            rows, "sign", roles, outcome, kinds=("double_click",)
        )
        entry(
            "entered_house",
            server_names=("entered_house",),
            client=(
                [m for m in ("entered_house",) if m in marker_set]
                + (["double_click:door"] if door_clicks else [])
            ),
        )
        evidence["entered_house"]["satisfied"] = bool(
            "entered_house" in server and "entered_house" in marker_set
        )
        entry(
            "chest_used",
            server_names=("chest_used",),
            client=(
                [m for m in ("chest_used",) if m in marker_set]
                + (["double_click:chest"] if chest_clicks else [])
            ),
        )
        evidence["chest_used"]["satisfied"] = bool(
            "chest_used" in server
            and chest_clicks
            and "chest_used" in marker_set
        )
        entry(
            "left_house",
            server_names=("left_house",),
            client=[m for m in ("left_house",) if m in marker_set],
        )
        evidence["left_house"]["satisfied"] = bool(
            "left_house" in server and "left_house" in marker_set
        )
        entry(
            "sign_used",
            server_names=("sign_used",),
            client=(
                [m for m in ("sign_used",) if m in marker_set]
                + (["double_click:sign"] if sign_clicks else [])
            ),
        )
        evidence["sign_used"]["satisfied"] = bool(
            "sign_used" in server
            and sign_clicks
            and "sign_used" in marker_set
        )
    elif scenario_id == "12":
        replies = _gump_reply_events(rows)
        reply_buttons = [action.get("button") for _, action in replies]
        final = states[-1] if states else {}
        final_generic = _state_has_gump(final, "None")
        has9 = 9 in reply_buttons
        has21 = 21 in reply_buttons
        has0 = 0 in reply_buttons
        entry(
            "craft_button_pressed",
            server_names=("craft_succeeded",),
            client=(
                [m for m in ("craft_button_pressed",) if m in marker_set]
                + (["gump_reply:9"] if has9 else [])
            ),
        )
        evidence["craft_button_pressed"]["satisfied"] = bool(
            "craft_succeeded" in server
            and (has9 or "craft_button_pressed" in marker_set)
        )
        entry(
            "craft_succeeded",
            server_names=("craft_succeeded",),
            client=(["gump_reply:9"] if has9 else []),
        )
        evidence["craft_succeeded"]["satisfied"] = "craft_succeeded" in server
        entry(
            "repeat_button_pressed",
            client=(
                [m for m in ("repeat_button_pressed",) if m in marker_set]
                + (["gump_reply:21"] if has21 else [])
            ),
        )
        evidence["repeat_button_pressed"]["satisfied"] = bool(
            has21 or "repeat_button_pressed" in marker_set
        )
        entry(
            "failure_message_shown",
            server_names=("failure_message_shown",),
            client=[m for m in ("failure_message_shown",) if m in marker_set],
        )
        evidence["failure_message_shown"]["satisfied"] = (
            "failure_message_shown" in server
        )
        entry(
            "message_closed",
            server_names=("message_closed",),
            client=(
                [m for m in ("message_closed",) if m in marker_set]
                + (["gump_reply:0"] if has0 else [])
                + (["generic_gump_closed"] if not final_generic else [])
            ),
        )
        evidence["message_closed"]["satisfied"] = bool(
            "message_closed" in server
            and (has0 or "message_closed" in marker_set)
            and not final_generic
        )
    else:
        for name in variant_def["required_triggers"]:
            entry(name, server_names=variant_def["required_server_triggers"])
    return evidence


def _canonical_triggers(variant_def, evidence):
    fired = []
    for name in variant_def["required_triggers"]:
        if evidence.get(name, {}).get("satisfied"):
            fired.append(name)
    return fired


def _evaluate_01(variant_def, outcome, rows, roles):
    states = _states(rows)
    final = states[-1] if states else {}
    checks = {}
    bar_serials = sorted(
        {
            g.get("serial")
            for state in states
            for g in _health_bars(state)
            if g.get("serial")
        }
    )
    final_bars = _health_bars(final)
    health_count_ok = (
        final.get("health_bars") == 1
        and len(final_bars) == 1
        and final_bars[0].get("serial") == "sheep-a"
        and bar_serials == ["sheep-a"]
    )
    checks["health_bar_count"] = _check(
        health_count_ok,
        {
            "final_health_bars": final.get("health_bars"),
            "final_bar_serials": [g.get("serial") for g in final_bars],
            "observed_bar_serials": bar_serials,
        },
    )
    bar_selected = _marker_index(rows, "bar_selected")
    bar_actions = [
        (index, action)
        for name in ("single_click", "double_click")
        for index, action in _late_action_events(rows, name, entity="sheep-a")
    ]
    bar_actions.sort(key=lambda entry: entry[0])
    bar_ok = (
        "bar_selected" in _markers(rows)
        and len(final_bars) == 1
        and final_bars[0].get("serial") == "sheep-a"
        and "sheep-b" not in bar_serials
        and bool(bar_actions)
    )
    checks["bar_target_serial"] = _check(
        bar_ok,
        {
            "bar_selected_frame": bar_selected,
            "final_bar_serials": [g.get("serial") for g in final_bars],
            "observed_bar_serials": bar_serials,
            "bar_click_actions": [action for _, action in bar_actions],
            "bar_click_frames": [index for index, _ in bar_actions],
        },
    )
    clicks = [
        (index, action)
        for name in ("single_click", "double_click")
        for index, action in _late_action_events(rows, name, entity="sheep-b")
    ]
    clicks.sort(key=lambda entry: entry[0])
    click_on_a = [
        (index, action)
        for name in ("single_click", "double_click")
        for index, action in _late_action_events(rows, name, entity="sheep-a")
    ]
    world_ok = bool(clicks) and bool(bar_actions)
    if clicks and bar_selected is not None:
        world_ok = world_ok and clicks[0][0] >= bar_selected
    if clicks and bar_actions:
        world_ok = (
            world_ok
            and clicks[0][0] > bar_actions[0][0]
            and clicks[0][1].get("entity") != bar_actions[0][1].get("entity")
        )
    checks["world_target_serial"] = _check(
        world_ok,
        {
            "world_click_sheep_b_frames": [index for index, _ in clicks],
            "world_click_actions": [action for _, action in clicks],
            "sheep_a_click_frames": [index for index, _ in click_on_a],
            "bar_selected_frame": bar_selected,
            "bar_click_frames": [index for index, _ in bar_actions],
        },
    )
    return checks


def _item_parent_evidence(final, role):
    matches = _items(final, role)
    return {
        "item_entries": len(matches),
        "parent": matches[0].get("parent") if len(matches) == 1 else [m.get("parent") for m in matches],
        "amount": matches[0].get("amount") if len(matches) == 1 else [m.get("amount") for m in matches],
    }


def _held_clears(rows):
    states = _states(rows)
    held_ever = any(state.get("held") is True for state in states)
    held_final = bool(states[-1].get("held")) if states else None
    return held_ever and held_final is False, {
        "held_ever": held_ever,
        "final_held": held_final,
    }


def _evaluate_02(variant, variant_def, outcome, rows, roles):
    server = _server_triggers(outcome)
    states = _states(rows)
    final = states[-1] if states else {}
    checks = {}
    pickups = _action_events(rows, "pick_up", entity="item")
    drops_full = _action_events(rows, "drop", entity="item", container="bag-full")
    drops_empty = _action_events(rows, "drop", entity="item", container="bag-empty")
    held_ok, held_evidence = _held_clears(rows)
    if variant == "full-bag-rejected":
        ordered = bool(pickups and drops_full and pickups[0][0] < drops_full[0][0])
        checks["pickup_drop_order"] = _check(
            ordered,
            {
                "pickup_frames": [index for index, _ in pickups],
                "drop_full_frames": [index for index, _ in drops_full],
            },
        )
        trigger = server.get("full_bag_rejected")
        details = (trigger or {}).get("details") or {}
        parent_info = _item_parent_evidence(final, "item")
        trigger_ok = bool(trigger) and (
            not details.get("item_serial")
            or not roles.get("item")
            or details.get("item_serial") == roles.get("item")
        )
        restored = (
            trigger_ok
            and parent_info["item_entries"] == 1
            and parent_info["parent"] == "backpack"
            and parent_info["amount"] == 1
        )
        checks["rejected_drop_restores_parent"] = _check(
            restored,
            {
                "server_trigger": "full_bag_rejected" if trigger else None,
                "trigger_details": details,
                **parent_info,
            },
        )
        checks["held_flag_clears"] = _check(held_ok, held_evidence)
    else:
        second_pickup = len(pickups) >= 2
        drop_empty_after = bool(
            second_pickup
            and drops_empty
            and drops_empty[0][0] > pickups[1][0]
        )
        checks["second_pickup_succeeds"] = _check(
            second_pickup and drop_empty_after,
            {
                "pickup_frames": [index for index, _ in pickups],
                "drop_empty_frames": [index for index, _ in drops_empty],
            },
        )
        trigger = server.get("empty_bag_drop")
        details = (trigger or {}).get("details") or {}
        parent_info = _item_parent_evidence(final, "item")
        parent_ok = (
            bool(trigger)
            and parent_info["item_entries"] == 1
            and parent_info["parent"] == "bag-empty"
            and parent_info["amount"] == 1
            and (not details.get("item_serial") or not roles.get("item") or details.get("item_serial") == roles.get("item"))
        )
        checks["item_parent_correct"] = _check(
            parent_ok,
            {
                "server_trigger": "empty_bag_drop" if trigger else None,
                "trigger_details": details,
                **parent_info,
            },
        )
        checks["held_flag_clears"] = _check(held_ok, held_evidence)
    return checks


def _evaluate_06(variant_def, outcome, rows, roles):
    server = _server_triggers(outcome)
    states = _states(rows)
    final = states[-1] if states else {}
    checks = {}
    double_clicks = _action_events(rows, "double_click", entity="bandage")
    target_replies = _action_events(rows, "target_object", entity="player")
    target_cancels = _action_events(rows, "target_cancel")
    checks["one_use_one_target_reply"] = _check(
        len(double_clicks) == 1 and len(target_replies) == 1 and not target_cancels,
        {
            "double_click_bandage_count": len(double_clicks),
            "double_click_frames": [index for index, _ in double_clicks],
            "target_object_player_count": len(target_replies),
            "target_reply_frames": [index for index, _ in target_replies],
            "target_cancel_count": len(target_cancels),
        },
    )
    bandage_items = _items(final, "bandage")
    bandage_left = [item for item in bandage_items if int(item.get("amount") or 0) > 0]
    final_inventory = ((outcome or {}).get("final_state") or {}).get("inventory") or []
    server_bandage = next(
        (entry for entry in final_inventory if isinstance(entry, dict) and entry.get("role") == "last_bandage"),
        None,
    )
    consumed_trigger = server.get("bandage_consumed")
    server_consumed = bool(consumed_trigger) and (
        server_bandage is None
        or server_bandage.get("deleted") is True
        or int(server_bandage.get("amount") or 0) == 0
    )
    checks["bandage_consumed"] = _check(
        not bandage_left and server_consumed,
        {
            "final_client_bandage_amounts": [item.get("amount") for item in bandage_items],
            "server_bandage_entry": server_bandage,
            "server_trigger": "bandage_consumed" if consumed_trigger else None,
        },
    )
    active_states = [
        state.get("target", {}).get("active")
        for state in states
    ]
    target_active_ever = any(active_states)
    target_cleared_final = (final.get("target") or {}).get("active") is False
    checks["target_cursor_clears"] = _check(
        target_active_ever and target_cleared_final,
        {
            "target_active_ever": target_active_ever,
            "final_target_active": (final.get("target") or {}).get("active"),
        },
    )
    start_hits = ((outcome or {}).get("player") or {}).get("hits")
    if not isinstance(start_hits, int):
        first_player = (states[0].get("player") or {}) if states else {}
        start_hits = first_player.get("hits")
    heal_frame = None
    heal_hits = None
    for row in rows:
        player = (row.get("state") or {}).get("player") or {}
        hits = player.get("hits")
        if isinstance(start_hits, int) and isinstance(hits, int) and hits > start_hits:
            heal_frame = row.get("index")
            heal_hits = hits
            break
    target_frame = target_replies[0][0] if target_replies else None
    delay_ms = None
    delayed = False
    if target_frame is not None and heal_frame is not None and heal_frame > target_frame:
        t0 = _cumulative_ms(rows, target_frame)
        t1 = _cumulative_ms(rows, heal_frame)
        if t0 is not None and t1 is not None:
            delay_ms = t1 - t0
            delayed = delay_ms > 0
    heal_trigger = server.get("heal_applied")
    details = (heal_trigger or {}).get("details") or {}
    trigger_ok = bool(heal_trigger) and (
        not isinstance(details.get("hits_after"), int)
        or not isinstance(start_hits, int)
        or details["hits_after"] > start_hits
    )
    checks["hp_changes_delayed"] = _check(
        delayed and trigger_ok,
        {
            "start_hits": start_hits,
            "final_hits": (final.get("player") or {}).get("hits"),
            "heal_frame": heal_frame,
            "heal_hits": heal_hits,
            "target_reply_frame": target_frame,
            "delay_ms": delay_ms,
            "server_heal_trigger": details if heal_trigger else None,
        },
    )
    return checks


def _evaluate_09(variant_def, outcome, rows, roles):
    server = _server_triggers(outcome)
    states = _states(rows)
    final = states[-1] if states else {}
    final_player = final.get("player") or {}
    start_player = ((outcome or {}).get("player") or {})
    walks = _walk_actions(rows)
    directions = [action.get("direction") for _, action in walks]
    first_walk = (server.get("first_walk") or {}).get("details") or {}
    rejected = (server.get("movement_rejected") or {}).get("details") or {}
    first_dir = DIRECTION_VALUES.get(str(first_walk.get("direction")))
    previous_dir = DIRECTION_VALUES.get(str(rejected.get("previous_direction")))
    rejected_dir = DIRECTION_VALUES.get(str(rejected.get("direction")))
    checks = {}
    rejected_index = next(
        (i for i, d in enumerate(directions) if rejected_dir is not None and d == rejected_dir),
        None,
    )
    recovery_after = (
        [
            (i, action)
            for i, (_, action) in enumerate(walks)
            if rejected_index is not None
            and i > rejected_index
            and action.get("direction") != rejected_dir
        ]
        if rejected_index is not None
        else []
    )
    order_ok = bool(
        walks
        and first_dir is not None
        and directions[0] == first_dir
        and previous_dir == first_dir
        and rejected_dir is not None
        and rejected_index is not None
        and recovery_after
    )
    checks["walk_order"] = _check(
        order_ok,
        {
            "walk_count": len(walks),
            "walk_directions": directions,
            "walk_sequences": [action.get("sequence") for _, action in walks],
            "walk_frames": [index for index, _ in walks],
            "server_first_walk": first_walk,
            "server_movement_rejected": rejected,
            "first_direction": first_dir,
            "rejected_direction": rejected_dir,
            "rejected_walk_index": rejected_index,
            "recovery_walk_count": len(recovery_after),
        },
    )
    final_dir = final_player.get("direction")
    server_final_dir = DIRECTION_VALUES.get(
        str(((outcome or {}).get("final_state") or {}).get("player", {}).get("direction"))
    )
    last_walk_dir = directions[-1] if directions else None
    facing_ok = bool(
        isinstance(final_dir, int)
        and final_dir == server_final_dir
        and final_dir == last_walk_dir
        and rejected_dir is not None
        and final_dir != rejected_dir
        and recovery_after
    )
    checks["facing_recovery"] = _check(
        facing_ok,
        {
            "final_client_direction": final_dir,
            "server_final_direction": server_final_dir,
            "last_walk_direction": last_walk_dir,
            "rejected_direction": rejected_dir,
            "recovery_directions": [
                action.get("direction") for _, action in recovery_after
            ],
        },
    )
    final_loc = {
        "x": final_player.get("x"),
        "y": final_player.get("y"),
        "z": final_player.get("z"),
    }
    server_final_loc = (
        (((outcome or {}).get("final_state") or {}).get("player") or {}).get("location")
    )
    start_loc = start_player.get("location")
    tile_ok = bool(
        isinstance(server_final_loc, dict)
        and final_loc == {
            "x": server_final_loc.get("x"),
            "y": server_final_loc.get("y"),
            "z": server_final_loc.get("z"),
        }
        and isinstance(start_loc, dict)
        and final_loc != start_loc
    )
    checks["final_tile"] = _check(
        tile_ok,
        {
            "start_location": start_loc,
            "final_client_location": final_loc,
            "server_final_location": server_final_loc,
        },
    )
    pairs = [(action.get("direction"), action.get("sequence")) for _, action in walks]
    recovery_frames = [index for index, _ in walks[-len(recovery_after):]] if recovery_after else []
    final_rows = rows[-2:]
    final_indices = [row.get("index") for row in final_rows]
    walk_frame_set = {index for index, _ in walks}
    final_stable = (
        len(final_rows) == 2
        and ((final_rows[0].get("state") or {}).get("player") or {}).get("x")
        == ((final_rows[1].get("state") or {}).get("player") or {}).get("x")
        and ((final_rows[0].get("state") or {}).get("player") or {}).get("y")
        == ((final_rows[1].get("state") or {}).get("player") or {}).get("y")
        and ((final_rows[0].get("state") or {}).get("player") or {}).get("z")
        == ((final_rows[1].get("state") or {}).get("player") or {}).get("z")
    )
    no_final_walk = not any(index in walk_frame_set for index in final_indices if isinstance(index, int))
    recovery_ok = bool(
        recovery_after
        and all(
            action.get("direction") != rejected_dir
            for _, action in recovery_after
        )
        and final_stable
        and no_final_walk
    )
    checks["recovery_walk_requests"] = _check(
        recovery_ok,
        {
            "walk_pairs_direction_sequence": pairs,
            "recovery_walk_frames": recovery_frames,
            "recovery_directions": [
                action.get("direction") for _, action in recovery_after
            ],
            "final_stable": final_stable,
            "final_walk_frames": sorted(index for index in final_indices if index in walk_frame_set),
        },
    )
    return checks


def _evaluate_13(variant_def, outcome, rows, roles):
    server = _server_triggers(outcome)
    states = _states(rows)
    final = states[-1] if states else {}
    final_player = final.get("player") or {}
    start_player = (outcome or {}).get("player") or {}
    lethal = (server.get("lethal_damage") or {}).get("details") or {}
    resurrected = (server.get("resurrected") or {}).get("details") or {}
    checks = {}
    death_frames = [
        row.get("index")
        for row in rows
        if ((row.get("state") or {}).get("player") or {}).get("dead") is True
    ]
    death_frame = death_frames[0] if death_frames else None
    zero_frames = [
        row.get("index")
        for row in rows
        if ((row.get("state") or {}).get("player") or {}).get("hits") == 0
        or (row.get("state") or {}).get("hits") == 0
    ]
    hp_death_ok = bool(
        lethal
        and lethal.get("hits_after") == 0
        and lethal.get("alive") is False
        and zero_frames
        and death_frame is not None
    )
    checks["hp_after_death"] = _check(
        hp_death_ok,
        {
            "server_lethal_details": lethal,
            "client_zero_hits_frames": zero_frames,
            "client_death_frame": death_frame,
            "death_frames": death_frames[:5],
        },
    )
    target_active_frames = [
        row.get("index")
        for row in rows
        if ((row.get("state") or {}).get("target") or {}).get("active") is True
    ]
    target_cancels = [
        (index, action)
        for index, action in _actions(rows)
        if action.get("action") == "target_cancel" and isinstance(index, int) and index > 0
    ]
    final_target = final.get("target") or {}
    cleared_frames = [
        row.get("index")
        for row in rows
        if target_active_frames
        and isinstance(row.get("index"), int)
        and row.get("index") >= target_active_frames[0]
        and ((row.get("state") or {}).get("target") or {}).get("active") is False
    ]
    if target_active_frames and cleared_frames:
        cleared_frame = cleared_frames[0]
    elif target_cancels:
        cleared_frame = target_cancels[0][0]
    else:
        cleared_frame = None
    cursor_was_active = bool(target_active_frames or target_cancels)
    cursor_ok = bool(
        server.get("spell_cursor_active")
        and cursor_was_active
        and final_target.get("active") is False
        and cleared_frame is not None
    )
    checks["cursor_state_cleared"] = _check(
        cursor_ok,
        {
            "server_spell_cursor_active": (server.get("spell_cursor_active") or {}).get("details"),
            "target_active_frames": target_active_frames[:5],
            "target_cancel_actions": [
                {"frame": index, "action": action} for index, action in target_cancels
            ],
            "cleared_frame": cleared_frame,
            "death_frame": death_frame,
            "final_target_active": final_target.get("active"),
        },
    )
    target_replies = _target_reply_events(rows)
    post_death_target_replies = [
        (index, action)
        for index, action in target_replies
        if death_frame is not None and index > death_frame
    ]
    post_clear_target_replies = [
        (index, action)
        for index, action in target_replies
        if cleared_frame is not None and index > cleared_frame
    ]
    pending_inputs = [
        (index, event)
        for index, event in _input_events(rows, "pointer_down", "left")
        if death_frame is not None and isinstance(index, int) and index > death_frame
    ]
    pending_actions = [
        (index, action)
        for index, action in _actions(rows)
        if death_frame is not None
        and isinstance(index, int)
        and index > death_frame
        and action.get("action")
        in ("single_click", "double_click", "attack", "target_object", "target_xyz")
        and action.get("entity") == "attacker"
    ]
    stale_ok = bool(pending_inputs and not post_clear_target_replies)
    checks["no_stale_target_reply"] = _check(
        stale_ok,
        {
            "death_frame": death_frame,
            "cleared_frame": cleared_frame,
            "pending_target_input_frames": [index for index, _ in pending_inputs],
            "pending_target_actions": [action for _, action in pending_actions],
            "pending_target_frames": [index for index, _ in pending_actions],
            "post_death_target_replies": [
                {"frame": index, "action": action}
                for index, action in post_death_target_replies
            ],
            "post_clear_target_replies": [
                {"frame": index, "action": action}
                for index, action in post_clear_target_replies
            ],
        },
    )
    final_hits = final_player.get("hits")
    server_final_hits = ((outcome or {}).get("final_state") or {}).get("player", {}).get("hits")
    health_ok = bool(
        resurrected
        and isinstance(resurrected.get("hits"), int)
        and resurrected["hits"] > 0
        and isinstance(final_hits, int)
        and final_hits > 0
        and final_hits == server_final_hits
        and final_player.get("dead") is False
    )
    checks["health_restored"] = _check(
        health_ok,
        {
            "server_resurrected_details": resurrected,
            "final_client_hits": final_hits,
            "server_hits": server_final_hits,
            "final_dead": final_player.get("dead"),
        },
    )
    start_body = start_player.get("body")
    dead_graphics = sorted(
        {
            ((row.get("state") or {}).get("player") or {}).get("graphic")
            for row in rows
            if ((row.get("state") or {}).get("player") or {}).get("dead") is True
        }
    )
    final_graphic = final_player.get("graphic")
    body_ok = bool(
        start_body is not None
        and final_graphic == start_body
        and final_player.get("dead") is False
        and resurrected.get("body") == start_body
        and any(g != start_body for g in dead_graphics if g is not None)
    )
    checks["body_graphic_restored"] = _check(
        body_ok,
        {
            "start_body": start_body,
            "dead_graphics": dead_graphics,
            "final_client_graphic": final_graphic,
            "server_resurrected_body": resurrected.get("body"),
            "final_dead": final_player.get("dead"),
        },
    )
    death_flag_ok = bool(
        death_frames
        and lethal.get("alive") is False
        and final_player.get("dead") is False
        and resurrected.get("alive") is True
    )
    checks["death_flag"] = _check(
        death_flag_ok,
        {
            "client_dead_frames": death_frames[:5],
            "client_dead_ever": bool(death_frames),
            "final_client_dead": final_player.get("dead"),
            "server_lethal_alive": lethal.get("alive"),
            "server_resurrected_alive": resurrected.get("alive"),
        },
    )
    gump_replies = _gump_reply_events(rows, button=1)
    post_death_gump_replies = [
        (index, action)
        for index, action in gump_replies
        if death_frame is not None and index > death_frame
    ]
    generic_gump_frames = [
        row.get("index")
        for row in rows
        if death_frame is not None
        and isinstance(row.get("index"), int)
        and row.get("index") > death_frame
        and _state_has_gump(row.get("state") or {}, "None")
    ]
    gump_reply_ok = bool(
        len(post_death_gump_replies) == 1
        and resurrected
        and generic_gump_frames
    )
    checks["resurrection_gump_reply"] = _check(
        gump_reply_ok,
        {
            "gump_reply_count_button1": len(post_death_gump_replies),
            "gump_replies": [
                {"frame": index, "action": action}
                for index, action in post_death_gump_replies
            ],
            "generic_gump_frames": generic_gump_frames[:5],
            "server_resurrected": bool(resurrected),
        },
    )
    return checks


def _treasure_details(outcome):
    outcome = outcome or {}
    final_state = outcome.get("final_state") or {}
    treasure = final_state.get("treasure") if isinstance(final_state.get("treasure"), dict) else {}
    server = _server_triggers(outcome)
    digs = (server.get("dig_target_requested") or {}).get("details") or {}
    risen = (server.get("chest_risen") or {}).get("details") or {}
    rising = (server.get("chest_rising_started") or {}).get("details") or {}
    dig_site = (
        treasure.get("dig_site")
        or digs.get("dig_site")
        or (outcome.get("case") or {}).get("dig_site")
    )
    serial = treasure.get("chest_serial") or risen.get("chest_serial") or rising.get("chest_serial")
    samples = treasure.get("chest_z_samples")
    if not samples:
        samples = risen.get("chest_z_samples")
    parsed_samples = []
    for value in samples or []:
        try:
            parsed_samples.append(int(value))
        except (TypeError, ValueError):
            continue
    return {
        "dig_site": dig_site,
        "chest_serial": serial,
        "server_z_samples": parsed_samples,
        "treasure": treasure,
        "dig_details": digs,
        "rising_details": rising,
        "risen_details": risen,
        "server": server,
    }


def _evaluate_21(variant_def, outcome, rows, roles):
    info = _treasure_details(outcome)
    dig_site = info["dig_site"] if isinstance(info["dig_site"], dict) else {}
    chest_serial = info["chest_serial"]
    server = info["server"]
    states = _states(rows)
    checks = {}
    expected_alias = (
        _serial_alias(chest_serial, roles)
        if isinstance(chest_serial, int) and not isinstance(chest_serial, bool)
        else None
    )
    client_chest_frames = []
    client_chest_z_values = []
    if isinstance(chest_serial, int):
        for row in rows:
            item = _state_item(row.get("state") or {}, chest_serial)
            if item is None:
                continue
            client_chest_frames.append(row.get("index"))
            z = item.get("z")
            if isinstance(z, int) and (not client_chest_z_values or client_chest_z_values[-1] != z):
                client_chest_z_values.append(z)
    surfaced_frames = [
        row.get("index")
        for row in rows
        if isinstance(chest_serial, int)
        and isinstance(dig_site.get("z"), int)
        and (_state_item(row.get("state") or {}, chest_serial) or {}).get("z") is not None
        and isinstance((_state_item(row.get("state") or {}, chest_serial) or {}).get("z"), int)
        and (_state_item(row.get("state") or {}, chest_serial) or {}).get("z") >= dig_site["z"]
    ]
    surface_frame = surfaced_frames[0] if surfaced_frames else None
    use_actions = [
        (index, action)
        for index, action in _actions(rows)
        if isinstance(index, int)
        and index > 0
        and action.get("action") in ("double_click", "single_click")
        and expected_alias is not None
        and action.get("entity") == expected_alias
    ]
    use_after_surface = [
        (index, action)
        for index, action in use_actions
        if surface_frame is None or index >= surface_frame
    ]
    final_item = (
        _state_item(states[-1], chest_serial)
        if states and isinstance(chest_serial, int)
        else None
    )
    serial_ok = bool(
        isinstance(chest_serial, int)
        and expected_alias is not None
        and use_actions
        and use_after_surface
        and final_item is not None
        and final_item.get("parent") is None
    )
    checks["final_use_serial"] = _check(
        serial_ok,
        {
            "chest_serial": chest_serial,
            "expected_entity_alias": expected_alias,
            "use_actions": [
                {"frame": index, "action": action}
                for index, action in use_actions
            ],
            "use_after_surface_frames": [index for index, _ in use_after_surface],
            "surface_frame": surface_frame,
            "final_chest_item": final_item,
            "server_chest_trigger": info["risen_details"],
        },
    )
    target_xyzs = [
        (index, action)
        for index, action in _late_action_events(rows, "target_xyz")
    ]
    matching_xyzs = [
        (index, action)
        for index, action in target_xyzs
        if action.get("x") == dig_site.get("x")
        and action.get("y") == dig_site.get("y")
        and action.get("z") == dig_site.get("z")
    ]
    map_targets = _late_action_events(rows, "target_object", entity="treasure-map")
    coords_ok = bool(
        dig_site
        and matching_xyzs
        and map_targets
        and (not map_targets or matching_xyzs[0][0] >= map_targets[0][0])
    )
    checks["target_coordinates"] = _check(
        coords_ok,
        {
            "expected_dig_site": dig_site,
            "target_xyz_actions": [
                {"frame": index, "action": action}
                for index, action in target_xyzs
            ],
            "matching_target_xyz_frames": [index for index, _ in matching_xyzs],
            "treasure_map_target_frames": [index for index, _ in map_targets],
            "server_dig_trigger": info["dig_details"],
        },
    )
    server_samples = info["server_z_samples"]
    distinct_server = sorted(set(server_samples))
    client_distinct = sorted(set(client_chest_z_values))
    surface_z = dig_site.get("z")
    z_ok = bool(
        isinstance(chest_serial, int)
        and len(distinct_server) >= 2
        and isinstance(surface_z, int)
        and min(distinct_server) < surface_z
        and max(distinct_server) >= surface_z
        and info["risen_details"].get("chest_serial") == chest_serial
        and isinstance(info["risen_details"].get("chest_z"), int)
        and info["risen_details"]["chest_z"] >= surface_z
        and client_chest_frames
        and final_item is not None
        and len(client_distinct) >= 2
        and min(client_distinct) < surface_z
        and max(client_distinct) >= surface_z
    )
    checks["chest_z_identity_samples"] = _check(
        z_ok,
        {
            "chest_serial": chest_serial,
            "surface_z": surface_z,
            "server_z_samples": server_samples,
            "distinct_server_z": distinct_server,
            "client_z_samples": client_chest_z_values,
            "distinct_client_z": client_distinct,
            "client_chest_first_frame": client_chest_frames[0] if client_chest_frames else None,
            "client_chest_last_frame": client_chest_frames[-1] if client_chest_frames else None,
            "surface_frame": surface_frame,
            "server_risen_trigger": info["risen_details"],
            "server_rising_trigger": info["rising_details"],
            "treasure_final_state": info["treasure"],
        },
    )
    return checks


def _evaluate_07(variant_def, outcome, rows, roles):
    server = _server_triggers(outcome)
    states = _states(rows)
    final = states[-1] if states else {}
    checks = {}
    spell = server.get("spell_target_requested")
    removed = server.get("target_a_removed")
    spell_details = (spell or {}).get("details") or {}
    removed_details = (removed or {}).get("details") or {}
    removal_frame = _target_a_removal_frame(rows, roles, outcome)
    target_a_ids = _identifiers_for("target-a", roles, outcome)
    target_b_ids = _identifiers_for("target-b", roles, outcome)
    replies = _target_reply_events(rows)
    post_removal_replies = [
        (index, action)
        for index, action in replies
        if removal_frame is None
        or (isinstance(index, int) and index >= removal_frame)
    ]
    accepted = []
    for index, action in post_removal_replies:
        kind = action.get("action")
        if kind == "target_object":
            if _value_in_ids(action.get("entity"), target_b_ids):
                accepted.append((index, action))
        elif kind in ("target_xyz", "target_cancel"):
            accepted.append((index, action))
    final_target = final.get("target") or {}
    final_inactive = final_target.get("active") is False
    actual_ok = bool(spell and removed and accepted and final_inactive)
    target_cancels = [
        {"frame": index, "action": action}
        for index, action in post_removal_replies
        if action.get("action") == "target_cancel"
    ]
    checks["actual_recipient_or_cancel"] = _check(
        actual_ok,
        {
            "server_spell_target_requested": spell_details if spell else None,
            "server_target_a_removed": removed_details if removed else None,
            "removal_frame": removal_frame,
            "target_reply_actions": [
                {"frame": index, "action": action}
                for index, action in post_removal_replies
            ],
            "accepted_reply_actions": [
                {"frame": index, "action": action} for index, action in accepted
            ],
            "target_cancel_actions": target_cancels,
            "final_target": final_target,
            "final_target_active": final_target.get("active"),
        },
    )
    removed_serial = _detail_serial(
        removed_details,
        "target_a_serial",
        "targeta_serial",
        "target_serial",
        "removed_serial",
        "mobile_serial",
        "a_serial",
        "serial",
    )
    removed_ids = set(target_a_ids)
    if removed_serial is not None:
        removed_ids.update(
            {removed_serial, str(removed_serial), f"serial-{removed_serial:08x}"}
        )
    scan_rows = [
        row
        for row in rows
        if removal_frame is None
        or (
            isinstance(row.get("index"), int)
            and row.get("index") >= removal_frame
        )
    ]
    mobile_posts = []
    for row in scan_rows:
        state = row.get("state") or {}
        for mobile in state.get("mobiles") or []:
            if not isinstance(mobile, dict):
                continue
            if _value_in_ids(mobile.get("role"), removed_ids) or _value_in_ids(
                mobile.get("serial"), removed_ids
            ):
                mobile_posts.append(
                    {
                        "frame": row.get("index"),
                        "role": mobile.get("role"),
                        "serial": mobile.get("serial"),
                    }
                )
    action_posts = []
    for index, action in _actions(rows):
        if removal_frame is not None and (
            not isinstance(index, int) or index < removal_frame
        ):
            continue
        if action.get("action") == "close_status":
            continue
        if _value_in_ids(action.get("entity"), removed_ids):
            action_posts.append({"frame": index, "action": action})
    reuse_ok = removed_serial is not None and not mobile_posts and not action_posts
    checks["removed_serial_not_reused"] = _check(
        reuse_ok,
        {
            "removed_serial": removed_serial,
            "server_target_a_removed": removed_details if removed else None,
            "removal_frame": removal_frame,
            "scanned_frames": [row.get("index") for row in scan_rows],
            "post_removal_mobile_entries": mobile_posts,
            "post_removal_target_actions": action_posts,
        },
    )
    return checks


def _evaluate_08(variant_def, outcome, rows, roles):
    server = _server_triggers(outcome)
    states = _states(rows)
    final = states[-1] if states else {}
    checks = {}
    poison = server.get("poison_tick")
    cure = server.get("cure_used")
    heal = server.get("heal_applied")
    poison_details = (poison or {}).get("details") or {}
    cure_details = (cure or {}).get("details") or {}
    heal_details = (heal or {}).get("details") or {}
    poison_before, poison_after = _hits_pair(poison_details)
    cure_before, cure_after = _hits_pair(cure_details)
    heal_before, heal_after = _hits_pair(heal_details)
    if cure_before is None and cure_after is not None:
        cure_before = cure_after
    if cure_after is None and cure_before is not None:
        cure_after = cure_before
    ordered_names = [name for _key, name, _trigger in _ordered_server_triggers(outcome)]
    positions = {}
    for pos, name in enumerate(ordered_names):
        positions.setdefault(name, pos)
    order_ok = (
        all(name in positions for name in ("poison_tick", "cure_used", "heal_applied"))
        and positions["poison_tick"] < positions["cure_used"] < positions["heal_applied"]
    )
    continuity = True
    if poison_after is not None and cure_before is not None:
        continuity = continuity and poison_after == cure_before
    if cure_after is not None and heal_before is not None:
        continuity = continuity and cure_after == heal_before
    server_ok = bool(
        poison
        and cure
        and heal
        and isinstance(poison_before, int)
        and isinstance(poison_after, int)
        and poison_after < poison_before
        and isinstance(cure_before, int)
        and isinstance(cure_after, int)
        and cure_after == cure_before
        and isinstance(heal_before, int)
        and isinstance(heal_after, int)
        and heal_after > heal_before
        and continuity
        and order_ok
    )
    expected_values = []
    for value in (poison_before, poison_after, cure_after, heal_after):
        if value is None:
            continue
        if not expected_values or expected_values[-1] != value:
            expected_values.append(value)
    observed = []
    for row in rows:
        hits = _player_hits(row.get("state") or {})
        if hits is None:
            continue
        if not observed or observed[-1][1] != hits:
            observed.append((row.get("index"), hits))
    observed_values = [value for _index, value in observed]
    sequence_ok = bool(expected_values) and observed_values == expected_values
    poison_marker = _marker_index(rows, "poison_tick")
    cure_marker = _marker_index(rows, "cure_used")
    heal_marker = _marker_index(rows, "heal_applied")

    def frame_with_hits(target, anchor=None):
        if not isinstance(target, int):
            return None
        for row in rows:
            index = row.get("index")
            if anchor is not None and (
                not isinstance(index, int) or index < anchor
            ):
                continue
            if _player_hits(row.get("state") or {}) == target:
                return index
        return None

    poison_frame = frame_with_hits(poison_after, poison_marker)
    cure_frame = frame_with_hits(cure_after, cure_marker)
    heal_frame = frame_with_hits(heal_after, heal_marker)
    frames_ok = (
        isinstance(poison_frame, int)
        and isinstance(cure_frame, int)
        and isinstance(heal_frame, int)
        and poison_frame <= cure_frame <= heal_frame
    )
    player_ids = _identifiers_for("player", roles, outcome)
    if isinstance(poison_marker, int):
        marker_pos = next(
            (
                pos
                for pos, row in enumerate(rows)
                if row.get("index") == poison_marker
            ),
            None,
        )
        if marker_pos is None:
            start_pos = 0
        else:
            start_pos = max(0, marker_pos - 1)
    else:
        start_pos = next(
            (
                pos
                for pos, row in enumerate(rows)
                if _player_hits(row.get("state") or {}) == poison_before
            ),
            0,
        )
    bar_rows = rows[start_pos:] if rows else []
    good_bar_frames = []
    bad_bar_frames = []
    for row in bar_rows:
        state = row.get("state") or {}
        bars = _gumps_of_type(state, "HealthBar")
        ok = (
            state.get("health_bars") == 1
            and len(bars) == 1
            and _value_in_ids(bars[0].get("serial"), player_ids)
        )
        if ok:
            good_bar_frames.append(row.get("index"))
        else:
            bad_bar_frames.append(
                {
                    "frame": row.get("index"),
                    "health_bars": state.get("health_bars"),
                    "bar_serials": [g.get("serial") for g in bars],
                }
            )
    bar_ok = bool(bar_rows) and not bad_bar_frames
    final_hits = _player_hits(final)
    server_final_hits = (
        ((outcome or {}).get("final_state") or {}).get("player") or {}
    ).get("hits")
    if type(server_final_hits) is not int:
        server_final_hits = heal_after
    final_ok = bool(
        isinstance(heal_after, int)
        and isinstance(heal_before, int)
        and final_hits == heal_after
        and final_hits == server_final_hits
    )
    progression_ok = bool(
        server_ok and sequence_ok and frames_ok and bar_ok and final_ok
    )
    checks["hp_progression"] = _check(
        progression_ok,
        {
            "server_poison_tick": poison_details if poison else None,
            "server_cure_used": cure_details if cure else None,
            "server_heal_applied": heal_details if heal else None,
            "server_hits": {
                "poison": {"before": poison_before, "after": poison_after},
                "cure": {"before": cure_before, "after": cure_after},
                "heal": {"before": heal_before, "after": heal_after},
            },
            "server_trigger_order": ordered_names,
            "server_checks": {
                "triggers_present": bool(poison and cure and heal),
                "poison_reduces_hits": bool(
                    isinstance(poison_before, int)
                    and isinstance(poison_after, int)
                    and poison_after < poison_before
                ),
                "cure_preserves_hits": bool(
                    isinstance(cure_before, int)
                    and isinstance(cure_after, int)
                    and cure_after == cure_before
                ),
                "heal_increases_hits": bool(
                    isinstance(heal_before, int)
                    and isinstance(heal_after, int)
                    and heal_after > heal_before
                ),
                "continuity": continuity,
                "order": order_ok,
            },
            "expected_hits_sequence": expected_values,
            "client_hits_sequence": [
                {"frame": index, "hits": hits} for index, hits in observed
            ],
            "client_sequence_matches": sequence_ok,
            "marker_frames": {
                "poison_tick": poison_marker,
                "cure_used": cure_marker,
                "heal_applied": heal_marker,
            },
            "observed_frames": {
                "poison_after": poison_frame,
                "cure_after": cure_frame,
                "heal_after": heal_frame,
            },
            "health_bar_range": {
                "first_frame": bar_rows[0].get("index") if bar_rows else None,
                "last_frame": bar_rows[-1].get("index") if bar_rows else None,
                "row_count": len(bar_rows),
            },
            "health_bar_good_frames": good_bar_frames[:5],
            "health_bar_bad_frames": bad_bar_frames,
            "health_bar_ok": bar_ok,
            "final_client_hits": final_hits,
            "server_final_hits": server_final_hits,
            "final_hits_match": final_ok,
        },
    )
    return checks


def _evaluate_10(variant_def, outcome, rows, roles):
    server = _server_triggers(outcome)
    states = _states(rows)
    final = states[-1] if states else {}
    checks = {}
    order_names = [
        "first_item_looted",
        "corpse_near_decay",
        "second_item_picked_up",
        "corpse_deleted",
        "drop_attempted",
    ]
    ordered = _ordered_server_triggers(outcome)
    ordered_names = [name for _key, name, _trigger in ordered]
    positions = {}
    for pos, name in enumerate(ordered_names):
        positions.setdefault(name, pos)
    server_present = all(name in server for name in order_names)
    server_order_ok = bool(
        server_present
        and all(name in positions for name in order_names)
        and all(
            positions[first] < positions[second]
            for first, second in zip(order_names, order_names[1:])
        )
    )
    item_a_ids = _identifiers_for("item-a", roles, outcome)
    item_b_ids = _identifiers_for("item-b", roles, outcome)
    stages = [
        (
            "pick_up_item_a",
            lambda action: action.get("action") == "pick_up"
            and _value_in_ids(action.get("entity"), item_a_ids),
        ),
        (
            "drop_item_a_player",
            lambda action: action.get("action") == "drop"
            and _value_in_ids(action.get("entity"), item_a_ids)
            and (
                _container_is_player(action.get("container"), roles, outcome)
                or _value_in_ids(
                    action.get("container"),
                    _identifiers_for("backpack", roles, outcome),
                )
            ),
        ),
        (
            "pick_up_item_b",
            lambda action: action.get("action") == "pick_up"
            and _value_in_ids(action.get("entity"), item_b_ids),
        ),
        (
            "drop_item_b_ground",
            lambda action: action.get("action") == "drop"
            and _value_in_ids(action.get("entity"), item_b_ids)
            and _container_is_ground(action.get("container")),
        ),
    ]
    stage = 0
    matched_actions = []
    for index, action in _actions(rows):
        if stage < len(stages) and stages[stage][1](action):
            matched_actions.append(
                {"frame": index, "stage": stages[stage][0], "action": action}
            )
            stage += 1
    actions_ok = stage == len(stages)
    pickup_frame = (
        matched_actions[2]["frame"]
        if len(matched_actions) >= 3
        else _marker_index(rows, "second_item_picked_up")
    )
    deletion_marker = _marker_index(rows, "corpse_deleted")
    deletion_state = _corpse_disappearance_frame(rows, roles, outcome)
    deletion_frame = (
        deletion_marker if deletion_marker is not None else deletion_state
    )
    held_rows = [
        row
        for row in rows
        if isinstance(pickup_frame, int)
        and isinstance(deletion_frame, int)
        and isinstance(row.get("index"), int)
        and pickup_frame <= row.get("index") <= deletion_frame
    ]
    held_bad = []
    held_good = []
    for row in held_rows:
        state = row.get("state") or {}
        if _held_item_matches(state, "item-b", roles, outcome):
            held_good.append(row.get("index"))
        else:
            held_bad.append(
                {
                    "frame": row.get("index"),
                    "held": state.get("held"),
                    "held_item": state.get("held_item"),
                }
            )
    held_range_ok = bool(
        isinstance(pickup_frame, int)
        and isinstance(deletion_frame, int)
        and pickup_frame <= deletion_frame
        and held_rows
        and not held_bad
    )
    final_held = final.get("held")
    final_held_item = final.get("held_item")
    final_released = final_held is False and final_held_item is None
    held_ok = bool(
        server_order_ok and actions_ok and held_range_ok and final_released
    )
    checks["held_state_and_action_order"] = _check(
        held_ok,
        {
            "server_trigger_order": ordered_names,
            "server_trigger_positions": positions,
            "server_trigger_details": {
                name: ((server.get(name) or {}).get("details") or {})
                for name in order_names
            },
            "server_order_ok": server_order_ok,
            "expected_action_sequence": [name for name, _match in stages],
            "matched_actions": matched_actions,
            "actions_ok": actions_ok,
            "pickup_frame": pickup_frame,
            "deletion_marker_frame": deletion_marker,
            "deletion_state_frame": deletion_state,
            "deletion_frame": deletion_frame,
            "held_good_frames": held_good[:5],
            "held_bad_frames": held_bad,
            "held_range_ok": held_range_ok,
            "final_held": final_held,
            "final_held_item": final_held_item,
            "final_released": final_released,
        },
    )

    case = (outcome or {}).get("case") if isinstance(outcome, dict) else {}
    corpse_location = case.get("corpse_location") if isinstance(case, dict) else None
    corpse_trigger = server.get("corpse_deleted")
    item_a_entry = _final_inventory_entry(outcome, "item_a")
    if item_a_entry is not None:
        parent_a = _inventory_parent(item_a_entry, roles)
        deleted_a = _entry_deleted(item_a_entry)
        source_a = "final_state"
    else:
        first_details = (server.get("first_item_looted") or {}).get("details") or {}
        parent_a = _details_parent_role(first_details, roles)
        deleted_a = _details_deleted(first_details)
        source_a = "first_item_looted"
    item_b_entry = _final_inventory_entry(outcome, "item_b")
    drop_details = (server.get("drop_attempted") or {}).get("details") or {}
    if item_b_entry is not None:
        parent_b = _inventory_parent(item_b_entry, roles)
        deleted_b = _entry_deleted(item_b_entry)
        source_b = "final_state"
    else:
        parent_b = _details_parent_role(drop_details, roles)
        deleted_b = _details_deleted(drop_details)
        source_b = "drop_attempted"
    corpse_entry = _final_inventory_entry(outcome, "corpse")
    if corpse_entry is not None and "deleted" in corpse_entry:
        corpse_deleted_state = corpse_entry.get("deleted") is True
    else:
        corpse_details = (corpse_trigger or {}).get("details") or {}
        details_deleted = (
            corpse_details.get("deleted")
            if isinstance(corpse_details, dict)
            else None
        )
        corpse_deleted_state = bool(corpse_trigger) and details_deleted is not False
    server_item_ok = bool(
        parent_a == "backpack"
        and deleted_a is not True
        and parent_b == "world"
        and deleted_b is not True
        and corpse_deleted_state
    )
    final_a = _find_item_entries(final, "item-a", roles, outcome)
    final_b = _find_item_entries(final, "item-b", roles, outcome)
    final_corpse = _find_item_entries(final, "corpse", roles, outcome)
    client_a_ok = (
        len(final_a) == 1
        and _client_parent_category(final_a[0].get("parent")) == "backpack"
    )
    corpse_location_valid = _valid_point(corpse_location)
    drop_location = (
        drop_details.get("item_b_location")
        if isinstance(drop_details, dict)
        else None
    )
    if not _valid_point(drop_location):
        drop_location = corpse_location
    drop_location_valid = _valid_point(drop_location)
    coordinates_ok = True
    if drop_location_valid and len(final_b) == 1:
        item_b = final_b[0]
        coordinates_ok = all(
            item_b.get(key) == drop_location.get(key) for key in ("x", "y", "z")
        )
    client_b_ok = (
        len(final_b) == 1
        and _client_parent_category(final_b[0].get("parent")) == "world"
        and coordinates_ok
    )
    client_corpse_absent = len(final_corpse) == 0
    drop_parent = _details_parent_role(drop_details, roles)
    drop_parent_ok = drop_parent == "world"
    ownership_ok = bool(
        server_item_ok
        and client_a_ok
        and client_b_ok
        and client_corpse_absent
        and drop_parent_ok
    )
    checks["item_ownership_after_decay"] = _check(
        ownership_ok,
        {
            "server_item_a": {
                "source": source_a,
                "entry": item_a_entry,
                "parent": parent_a,
                "deleted": deleted_a,
            },
            "server_item_b": {
                "source": source_b,
                "entry": item_b_entry,
                "parent": parent_b,
                "deleted": deleted_b,
            },
            "server_corpse": {
                "entry": corpse_entry,
                "deleted": corpse_deleted_state,
                "trigger_details": (corpse_trigger or {}).get("details"),
            },
            "server_item_ok": server_item_ok,
            "drop_attempted_details": drop_details,
            "drop_attempted_parent": drop_parent,
            "drop_attempted_parent_ok": drop_parent_ok,
            "client_final_items": {
                "item-a": final_a,
                "item-b": final_b,
                "corpse": final_corpse,
            },
            "corpse_location": corpse_location,
            "item_b_drop_location": drop_location,
            "item_b_at_drop_tile": coordinates_ok,
            "client_item_a_ok": client_a_ok,
            "client_item_b_ok": client_b_ok,
            "client_corpse_absent": client_corpse_absent,
        },
    )

    corpse_gump_frames = [
        row.get("index")
        for row in rows
        if _state_has_corpse_container_gump(
            row.get("state") or {}, roles, outcome
        )
    ]
    container_deletion_marker = _marker_index(rows, "corpse_deleted")
    container_deletion_state = _corpse_disappearance_frame(rows, roles, outcome)
    container_deletion_frame = (
        container_deletion_marker
        if container_deletion_marker is not None
        else container_deletion_state
    )
    opened_before_deletion = [
        frame
        for frame in corpse_gump_frames
        if container_deletion_frame is None
        or (isinstance(frame, int) and frame < container_deletion_frame)
    ]
    if container_deletion_frame is not None:
        after_rows = [
            row
            for row in rows
            if isinstance(row.get("index"), int)
            and row.get("index") >= container_deletion_frame
        ]
    else:
        after_rows = [rows[-1]] if rows else []
    orphan_gump_frames = []
    corpse_item_frames = []
    for row in after_rows:
        state = row.get("state") or {}
        if _state_has_corpse_container_gump(state, roles, outcome):
            orphan_gump_frames.append(row.get("index"))
        if _find_item_entries(state, "corpse", roles, outcome):
            corpse_item_frames.append(row.get("index"))
    final_corpse_gump = _state_has_corpse_container_gump(final, roles, outcome)
    final_corpse_items = _find_item_entries(final, "corpse", roles, outcome)
    final_container_serials = [
        gump.get("serial") for gump in _gumps_of_type(final, "Container")
    ]
    closed_ok = bool(
        opened_before_deletion
        and not orphan_gump_frames
        and not corpse_item_frames
        and not final_corpse_gump
        and not final_corpse_items
    )
    checks["container_closed"] = _check(
        closed_ok,
        {
            "corpse_container_gump_frames": corpse_gump_frames,
            "opened_before_deletion_frames": opened_before_deletion,
            "deletion_marker_frame": container_deletion_marker,
            "deletion_state_frame": container_deletion_state,
            "deletion_frame": container_deletion_frame,
            "orphan_container_gump_frames_after_deletion": orphan_gump_frames,
            "corpse_item_frames_after_deletion": corpse_item_frames,
            "final_corpse_container_gump": final_corpse_gump,
            "final_corpse_items": final_corpse_items,
            "final_container_gump_serials": final_container_serials,
            "final_other_container_gump": _state_has_gump(
                final, "Container", absent_serial="corpse"
            ),
        },
    )
    return checks


def _evaluate_03(variant_def, outcome, rows, roles):
    server = _server_triggers(outcome)
    states = _states(rows)
    final = states[-1] if states else {}
    case = (outcome or {}).get("case") if isinstance(outcome, dict) else {}
    case = case if isinstance(case, dict) else {}
    checks = {}
    diag = server.get("diagonal_route_attempted")
    diag_details = (diag or {}).get("details") or {}
    blocked = diag_details.get("blocked") is True
    outcome_player = ((outcome or {}).get("player") or {}) if isinstance(outcome, dict) else {}
    initial_server = _point(outcome_player.get("location")) or _point(
        case.get("player_start")
    )
    attempt_from = _point(diag_details.get("from")) or initial_server
    from_matches = bool(
        initial_server is not None
        and attempt_from is not None
        and initial_server == attempt_from
    )
    attempted_tile = _point(diag_details.get("attempted_tile")) or _point(
        case.get("door_closed")
    )
    attempt_dir = _direction_number(diag_details.get("direction"))
    if attempt_dir is None:
        attempt_dir = _direction_number(diag_details.get("facing"))
    walks = _walk_actions(rows)
    walk_dirs = [action.get("direction") for _, action in walks]
    if attempt_dir is not None:
        walk_ok = any(direction == attempt_dir for direction in walk_dirs)
    else:
        walk_ok = any(direction in (1, 3, 5, 7) for direction in walk_dirs)
    attempt_marker = _marker_index(rows, "diagonal_route_attempted")
    attempt_frame = attempt_marker
    if not isinstance(attempt_frame, int):
        for index, action in walks:
            if attempt_dir is None or action.get("direction") == attempt_dir:
                attempt_frame = index
                break
    door_marker = _marker_index(rows, "door_opened")
    closed_rows = []
    if isinstance(attempt_frame, int):
        for row in rows:
            index = row.get("index")
            if not isinstance(index, int) or index < attempt_frame:
                continue
            if isinstance(door_marker, int) and index >= door_marker:
                continue
            closed_rows.append(row)
        if not closed_rows:
            closed_rows = [
                row
                for row in rows
                if isinstance(row.get("index"), int) and row.get("index") >= attempt_frame
            ]
    closed_locs = []
    for row in closed_rows:
        location = _player_location(row.get("state") or {})
        if location is not None:
            closed_locs.append((row.get("index"), location))
    returned = bool(attempt_from) and any(
        location == attempt_from for _index, location in closed_locs
    )
    not_on_door_tile = bool(closed_locs) and (
        attempted_tile is None
        or all(location != attempted_tile for _index, location in closed_locs)
    )
    closed_ok = bool(closed_locs) and not_on_door_tile
    final_loc = _player_location(final)
    final_state = (outcome or {}).get("final_state") if isinstance(outcome, dict) else None
    server_final_player = (
        final_state.get("player") if isinstance(final_state, dict) else None
    )
    server_final_player = server_final_player if isinstance(server_final_player, dict) else {}
    server_final_loc = _point(server_final_player.get("location"))
    start_location = attempt_from or initial_server
    final_loc_ok = bool(
        final_loc is not None
        and server_final_loc is not None
        and final_loc == server_final_loc
    )
    final_differs = bool(
        final_loc is not None
        and start_location is not None
        and final_loc != start_location
    )
    final_dir = _player_direction(final)
    server_final_dir = _direction_number(server_final_player.get("direction"))
    last_walk_dir = walk_dirs[-1] if walk_dirs else None
    direction_ok = bool(
        final_dir is not None
        and server_final_dir is not None
        and final_dir == server_final_dir
        and (last_walk_dir is None or final_dir == last_walk_dir)
    )
    position_ok = bool(
        diag
        and blocked
        and from_matches
        and walk_ok
        and closed_ok
        and final_loc_ok
        and final_differs
        and direction_ok
    )
    checks["position_facing_recover"] = _check(
        position_ok,
        {
            "server_trigger": diag_details if diag else None,
            "blocked": blocked,
            "initial_server_location": initial_server,
            "attempt_from": attempt_from,
            "from_matches_initial": from_matches,
            "attempted_tile": attempted_tile,
            "attempted_direction": attempt_dir,
            "walk_directions": walk_dirs,
            "walk_in_attempted_direction": walk_ok,
            "attempt_marker_frame": attempt_marker,
            "attempt_frame": attempt_frame,
            "door_marker_frame": door_marker,
            "closed_locations": [
                {"frame": index, "location": location}
                for index, location in closed_locs[:8]
            ],
            "returned_to_from": returned,
            "not_on_attempted_tile_while_closed": not_on_door_tile,
            "final_client_location": final_loc,
            "server_final_location": server_final_loc,
            "final_location_matches": final_loc_ok,
            "final_differs_from_start": final_differs,
            "final_client_direction": final_dir,
            "server_final_direction": server_final_dir,
            "last_walk_direction": last_walk_dir,
            "direction_ok": direction_ok,
        },
    )

    object_trigger = server.get("object_used")
    object_details = (object_trigger or {}).get("details") or {}
    expected_object = _named_role_serial(roles, outcome, "object")
    object_serial = object_details.get("object_serial")
    if object_serial is None:
        object_serial = _detail_serial(object_details, "object_serial", "serial")
    object_serial_ok = bool(
        object_trigger is not None
        and expected_object is not None
        and object_serial == expected_object
    )
    object_clicks = _late_click_events(
        rows, "object", roles, outcome, kinds=("double_click", "single_click")
    )
    single_use_ok = bool(
        len(object_clicks) == 1
        and object_clicks[0][1].get("action") == "double_click"
    )
    checks["single_object_use"] = _check(
        single_use_ok and object_serial_ok,
        {
            "object_click_actions": [
                {"frame": index, "action": action}
                for index, action in object_clicks
            ],
            "expected_object_serial": expected_object,
            "server_object_serial": object_serial,
            "server_object_used": object_details if object_trigger else None,
        },
    )

    expected_door = _named_role_serial(roles, outcome, "door")
    door_trigger = server.get("door_opened")
    door_details = (door_trigger or {}).get("details") or {}
    door_serial = door_details.get("door_serial")
    if door_serial is None:
        door_serial = _detail_serial(door_details, "door_serial", "serial")
    door_serial_ok = bool(
        door_trigger is not None
        and expected_door is not None
        and door_serial == expected_door
    )
    door_clicks = _late_click_events(
        rows, "door", roles, outcome, kinds=("double_click",)
    )
    final_door = _find_item_entries(final, "door", roles, outcome)
    final_object = _find_item_entries(final, "object", roles, outcome)
    final_has_door = bool(final_door) and (
        expected_door is None
        or any(entry.get("serial") == expected_door for entry in final_door)
    )
    final_has_object = bool(final_object) and (
        expected_object is None
        or any(entry.get("serial") == expected_object for entry in final_object)
    )
    checks["door_use_serial"] = _check(
        bool(
            door_serial_ok
            and object_serial_ok
            and door_clicks
            and final_has_door
            and final_has_object
        ),
        {
            "expected_door_serial": expected_door,
            "server_door_serial": door_serial,
            "server_door_opened": door_details if door_trigger else None,
            "expected_object_serial": expected_object,
            "server_object_serial": object_serial,
            "door_click_actions": [
                {"frame": index, "action": action}
                for index, action in door_clicks
            ],
            "final_door_entries": final_door,
            "final_object_entries": final_object,
        },
    )
    return checks


def _server_conflict_details_ok(trigger):
    if not trigger:
        return False
    details = trigger.get("details") or {}
    cliloc = details.get("cliloc")
    message = details.get("message")
    return (
        (cliloc is None or cliloc == 500215)
        and (
            message is None
            or message == "You can only wield one weapon at a time."
        )
    )


def _evaluate_04(variant_def, outcome, rows, roles):
    server = _server_triggers(outcome)
    states = _states(rows)
    final = states[-1] if states else {}
    checks = {}
    expected_equipment = {1: "sword", 2: "shield"}
    sword_serial = _named_role_serial(roles, outcome, "sword")
    shield_serial = _named_role_serial(roles, outcome, "shield")
    two_serial = _named_role_serial(
        roles, outcome, "two-hand", "two_hand", "two_handed_weapon"
    )
    final_equipment = _equipment_map(final, roles, outcome)
    final_sword = _find_item_entries(final, "sword", roles, outcome)
    final_shield = _find_item_entries(final, "shield", roles, outcome)
    final_two = _find_item_entries(final, "two-hand", roles, outcome)
    sword_serial_ok = bool(final_sword) and (
        sword_serial is None
        or any(entry.get("serial") == sword_serial for entry in final_sword)
    )
    shield_serial_ok = bool(final_shield) and (
        shield_serial is None
        or any(entry.get("serial") == shield_serial for entry in final_shield)
    )
    two_serial_ok = bool(final_two) and (
        two_serial is None
        or any(entry.get("serial") == two_serial for entry in final_two)
    )
    two_parent_observations = []
    two_violations = []
    two_present_states = 0
    for row in rows:
        state = row.get("state") or {}
        entries = _find_item_entries(state, "two-hand", roles, outcome)
        if entries:
            two_present_states += 1
        for entry in entries:
            parent = _item_parent_category(entry, roles, outcome)
            layer = _layer_number(entry.get("layer"))
            item = {
                "frame": row.get("index"),
                "parent": parent,
                "layer": layer,
                "serial": entry.get("serial"),
            }
            two_parent_observations.append(item)
            if parent != "backpack" or layer in (1, 2):
                two_violations.append(item)
    final_two_backpack = bool(final_two) and all(
        _item_parent_category(entry, roles, outcome) == "backpack"
        for entry in final_two
    )
    two_always_backpack = (
        two_present_states > 0 and not two_violations and final_two_backpack
    )
    checks["item_equipped_serials"] = _check(
        bool(
            final_equipment == expected_equipment
            and sword_serial_ok
            and shield_serial_ok
            and two_serial_ok
            and two_always_backpack
        ),
        {
            "final_equipment": final_equipment,
            "expected_equipment": expected_equipment,
            "expected_serials": {
                "sword": sword_serial,
                "shield": shield_serial,
                "two-hand": two_serial,
            },
            "final_sword_entries": final_sword,
            "final_shield_entries": final_shield,
            "final_two_hand_entries": final_two,
            "sword_serial_ok": sword_serial_ok,
            "shield_serial_ok": shield_serial_ok,
            "two_hand_serial_ok": two_serial_ok,
            "two_hand_states_observed": two_present_states,
            "two_hand_parent_observations": two_parent_observations[:20],
            "two_hand_violations": two_violations,
        },
    )

    initial_state = next(
        (
            row.get("state") or {}
            for row in rows
            if _find_item_entries(row.get("state") or {}, "sword", roles, outcome)
        ),
        states[0] if states else {},
    )
    initial_equipment = _equipment_map(initial_state, roles, outcome)
    intermediate_frames = []
    for row in rows:
        state = row.get("state") or {}
        state_equipment = _equipment_map(state, roles, outcome)
        shield_in_pack = any(
            _item_parent_category(entry, roles, outcome) == "backpack"
            for entry in _find_item_entries(state, "shield", roles, outcome)
        )
        if shield_in_pack and 2 not in state_equipment:
            intermediate_frames.append(row.get("index"))
    rejection_marker = _marker_index(rows, "conflict_reported")
    rejection_row = None
    if isinstance(rejection_marker, int):
        rejection_row = next(
            (row for row in rows if row.get("index") == rejection_marker), None
        )
        if rejection_row is None:
            rejection_row = next(
                (
                    row
                    for row in rows
                    if isinstance(row.get("index"), int)
                    and row.get("index") >= rejection_marker
                ),
                None,
            )
    if rejection_row is None:
        rejection_row = next(
            (
                row
                for row in rows
                if any(
                    _item_parent_category(entry, roles, outcome) == "backpack"
                    for entry in _find_item_entries(
                        row.get("state") or {}, "shield", roles, outcome
                    )
                )
            ),
            None,
        )
    rejection_state = (rejection_row or {}).get("state") or {}
    rejection_equipment = _equipment_map(rejection_state, roles, outcome)
    rejection_two = _find_item_entries(
        rejection_state, "two-hand", roles, outcome
    )
    rejection_sword_ok = rejection_equipment.get(1) == "sword"
    rejection_layer2_absent = 2 not in rejection_equipment
    rejection_two_ok = bool(rejection_two) and all(
        _item_parent_category(entry, roles, outcome) == "backpack"
        for entry in rejection_two
    )
    conflict_trigger = server.get("conflict_reported")
    conflict_ok = _server_conflict_details_ok(conflict_trigger)
    server_triggers_present = all(
        name in server
        for name in (
            "two_handed_equip_attempted",
            "conflict_reported",
            "gear_restored",
        )
    )
    layers_ok = bool(
        initial_equipment == final_equipment == expected_equipment
        and intermediate_frames
        and rejection_row is not None
        and rejection_sword_ok
        and rejection_layer2_absent
        and rejection_two_ok
        and conflict_ok
        and server_triggers_present
    )
    checks["equipment_layers"] = _check(
        layers_ok,
        {
            "initial_equipment": initial_equipment,
            "final_equipment": final_equipment,
            "expected_equipment": expected_equipment,
            "shield_in_backpack_frames": intermediate_frames,
            "rejection_marker_frame": rejection_marker,
            "rejection_frame": (
                rejection_row.get("index") if isinstance(rejection_row, dict) else None
            ),
            "rejection_equipment": rejection_equipment,
            "rejection_two_hand_entries": rejection_two,
            "rejection_sword_layer1": rejection_sword_ok,
            "rejection_layer2_absent": rejection_layer2_absent,
            "rejection_two_hand_backpack": rejection_two_ok,
            "server_conflict_trigger": (
                conflict_trigger.get("details") if conflict_trigger else None
            ),
            "server_triggers_present": server_triggers_present,
        },
    )

    shield_parents = []
    two_parents = set()
    two_parent_details = []
    expected_parent_sequence = ["player", "backpack", "player"]
    sequence_stage = 0
    sequence_matches = []
    for row in rows:
        state = row.get("state") or {}
        shield_entries = _find_item_entries(state, "shield", roles, outcome)
        if shield_entries:
            parent = _item_parent_category(shield_entries[0], roles, outcome)
            shield_parents.append({"frame": row.get("index"), "parent": parent})
            if (
                sequence_stage < len(expected_parent_sequence)
                and parent == expected_parent_sequence[sequence_stage]
            ):
                sequence_matches.append(
                    {"frame": row.get("index"), "parent": parent}
                )
                sequence_stage += 1
        two_entries = _find_item_entries(state, "two-hand", roles, outcome)
        for entry in two_entries:
            parent = _item_parent_category(entry, roles, outcome)
            two_parents.add(parent)
            two_parent_details.append(
                {
                    "frame": row.get("index"),
                    "parent": parent,
                    "serial": entry.get("serial"),
                }
            )
    shield_order_ok = sequence_stage == len(expected_parent_sequence)
    two_parents_ok = two_parents == {"backpack"}
    final_items_exist = bool(final_sword and final_shield and final_two)
    server_sword = _final_server_inventory_entry(outcome, "sword")
    server_shield = _final_server_inventory_entry(outcome, "shield")
    server_two = _final_server_inventory_entry(
        outcome, "two-hand", "two_handed_weapon"
    )
    server_items_exist = all(
        entry is not None and entry.get("deleted") is not True
        for entry in (server_sword, server_shield, server_two)
    )
    checks["displaced_items"] = _check(
        bool(
            shield_order_ok
            and two_parents_ok
            and final_items_exist
            and server_items_exist
        ),
        {
            "shield_parent_sequence": shield_parents,
            "shield_expected_subsequence": expected_parent_sequence,
            "shield_sequence_matches": sequence_matches,
            "shield_order_ok": shield_order_ok,
            "two_hand_parents": sorted(two_parents),
            "two_hand_parent_observations": two_parent_details[:20],
            "final_client_items": {
                "sword": final_sword,
                "shield": final_shield,
                "two-hand": final_two,
            },
            "server_final_items": {
                "sword": server_sword,
                "shield": server_shield,
                "two-hand": server_two,
            },
            "items_exist_undeleted": server_items_exist,
        },
    )

    player_ids = _role_ids("player", roles, outcome)
    backpack_ids = _role_ids("backpack", roles, outcome)
    shield_ids = _role_ids("shield", roles, outcome)
    two_ids = _role_ids("two-hand", roles, outcome)

    def targets_player(action):
        container = action.get("container")
        return container is None or _value_in_ids(container, player_ids)

    stages = [
        (
            "pick_up_shield",
            lambda action: action.get("action") == "pick_up"
            and _value_in_ids(action.get("entity"), shield_ids),
        ),
        (
            "drop_shield_backpack",
            lambda action: action.get("action") == "drop"
            and _value_in_ids(action.get("entity"), shield_ids)
            and _value_in_ids(action.get("container"), backpack_ids),
        ),
        (
            "two_hand_equip_attempt",
            lambda action: (
                action.get("action") == "equip"
                and _value_in_ids(action.get("entity"), two_ids)
                and targets_player(action)
            )
            or (
                action.get("action") == "drop"
                and _value_in_ids(action.get("entity"), two_ids)
                and _value_in_ids(action.get("container"), player_ids)
            ),
        ),
        (
            "pick_up_shield_restore",
            lambda action: action.get("action") == "pick_up"
            and _value_in_ids(action.get("entity"), shield_ids),
        ),
        (
            "equip_shield_restore",
            lambda action: (
                action.get("action") == "equip"
                and _value_in_ids(action.get("entity"), shield_ids)
                and targets_player(action)
            )
            or (
                action.get("action") == "drop"
                and _value_in_ids(action.get("entity"), shield_ids)
                and _value_in_ids(action.get("container"), player_ids)
            ),
        ),
    ]
    action_stage = 0
    matched_actions = []
    equipment_actions = []
    for index, action in _actions(rows):
        if not isinstance(index, int) or index <= 0:
            continue
        if action.get("action") in ("pick_up", "drop", "equip"):
            equipment_actions.append({"frame": index, "action": action})
        if action_stage < len(stages) and stages[action_stage][1](action):
            matched_actions.append(
                {
                    "frame": index,
                    "stage": stages[action_stage][0],
                    "action": action,
                }
            )
            action_stage += 1
    action_order_ok = action_stage == len(stages)
    ordered = _ordered_server_triggers(outcome)
    ordered_names = [name for _key, name, _trigger in ordered]
    positions = {}
    for position, name in enumerate(ordered_names):
        positions.setdefault(name, position)
    trigger_order = (
        "two_handed_equip_attempted",
        "conflict_reported",
        "gear_restored",
    )
    server_order_ok = bool(
        all(name in positions for name in trigger_order)
        and positions[trigger_order[0]]
        < positions[trigger_order[1]]
        < positions[trigger_order[2]]
    )
    checks["equip_action_order"] = _check(
        bool(action_order_ok and server_order_ok),
        {
            "expected_stages": [name for name, _match in stages],
            "matched_actions": matched_actions,
            "action_order_ok": action_order_ok,
            "equipment_actions": equipment_actions,
            "server_trigger_order": ordered_names,
            "server_order_ok": server_order_ok,
        },
    )
    return checks


def _evaluate_05(variant, variant_def, outcome, rows, roles):
    server = _server_triggers(outcome)
    states = _states(rows)
    final = states[-1] if states else {}
    case = (outcome or {}).get("case") if isinstance(outcome, dict) else {}
    case = case if isinstance(case, dict) else {}
    markers = set(_markers(rows))
    checks = {}
    raw_names = _raw_trigger_names(outcome)
    ordered = _ordered_server_triggers(outcome)
    ordered_names = [name for _key, name, _trigger in ordered]
    positions = {}
    for position, name in enumerate(ordered_names):
        positions.setdefault(name, position)
    generic_frames = _generic_shop_gump_frames(rows, roles, outcome)

    def count(name):
        return sum(1 for value in raw_names if value == name)

    def order_ok(names):
        return all(name in positions for name in names) and all(
            positions[first] < positions[second]
            for first, second in zip(names, names[1:])
        )

    if variant == "insufficient-funds-reject":
        rejection = server.get("insufficient_funds_reply")
        rejection_details = (rejection or {}).get("details") or {}
        full_cost = case.get("full_basket_cost")
        if type(full_cost) is not int:
            full_cost = 14
        trigger_order = (
            "vendor_opened",
            "purchase_submitted",
            "insufficient_funds_reply",
        )
        order_counts_ok = bool(
            all(count(name) == 1 for name in trigger_order)
            and order_ok(trigger_order)
        )
        reply_cliloc = rejection_details.get("reply_cliloc")
        total_cost = rejection_details.get("total_cost")
        gold_before = rejection_details.get(
            "gold_before", rejection_details.get("before")
        )
        gold_after = _details_gold_after(rejection_details)
        stock_before = rejection_details.get("stock_before")
        stock_after = rejection_details.get("stock_after")
        normalized_before = _stock_map(stock_before)
        normalized_after = _stock_map(stock_after)
        stock_unchanged = bool(
            stock_before is not None
            and stock_after is not None
            and (
                (
                    normalized_before is not None
                    and normalized_after is not None
                    and normalized_before == normalized_after
                )
                or stock_before == stock_after
            )
        )
        rejection_ok = bool(
            rejection
            and reply_cliloc == 500192
            and total_cost == full_cost
            and type(gold_before) is int
            and type(gold_after) is int
            and gold_before == gold_after
            and stock_unchanged
        )
        marker_ok = bool(
            {"insufficient_funds_reply", "vendor_opened"} & markers
        )
        vendor_ok = bool(
            order_counts_ok and rejection_ok and generic_frames and marker_ok
        )
        checks["vendor_replies"] = _check(
            vendor_ok,
            {
                "server_trigger_order": ordered_names,
                "trigger_counts": {name: count(name) for name in trigger_order},
                "order_ok": order_ok(trigger_order),
                "expected_reply_cliloc": 500192,
                "expected_total_cost": full_cost,
                "rejection_details": rejection_details if rejection else None,
                "rejection_ok": rejection_ok,
                "stock_unchanged": stock_unchanged,
                "generic_shop_gump_frames": generic_frames[:10],
                "markers": sorted(markers),
            },
        )

        gold_start = case.get("gold_start")
        if type(gold_start) is not int:
            gold_start = 13
        gold_rows = []
        for row in rows:
            state = row.get("state")
            if isinstance(state, dict) and row.get("active") is not False:
                gold_rows.append(
                    (_frame_order(row), _gold_total(state, roles, outcome))
                )
        marker_frame = _marker_index(rows, "insufficient_funds_reply")
        before_values = [
            value for frame, value in gold_rows if marker_frame is not None and frame < marker_frame
        ]
        after_values = [
            value for frame, value in gold_rows if marker_frame is not None and frame >= marker_frame
        ]
        meaningful_before = [value for value in before_values if value > 0]
        initial_gold = (
            meaningful_before[0]
            if meaningful_before
            else (before_values[0] if before_values else None)
        )
        final_gold = _gold_total(final, roles, outcome)
        before_gold = before_values[-1] if before_values else initial_gold
        after_gold = after_values[0] if after_values else final_gold
        rejection_details = (server.get("insufficient_funds_reply") or {}).get("details") or {}
        server_before = rejection_details.get(
            "gold_before", rejection_details.get("before")
        )
        server_after = _details_gold_after(rejection_details)
        gold_ok = bool(
            marker_frame is not None
            and initial_gold == gold_start
            and before_gold == gold_start
            and after_gold == gold_start
            and final_gold == gold_start
            and after_values
            and all(value == gold_start for value in after_values)
            and server_before == gold_start
            and server_after == gold_start
        )
        checks["gold_total"] = _check(
            gold_ok,
            {
                "expected_gold": gold_start,
                "initial_gold": initial_gold,
                "final_gold": final_gold,
                "marker_frame": marker_frame,
                "gold_before_rejection": before_gold,
                "gold_after_rejection": after_gold,
                "server_gold_before": server_before,
                "server_gold_after": server_after,
                "observed_gold": [
                    {"frame": frame, "gold": value} for frame, value in gold_rows[:20]
                ],
            },
        )

        totals_rows = []
        for row in rows:
            state = row.get("state")
            if isinstance(state, dict):
                totals_rows.append(
                    (
                        _frame_order(row),
                        _inventory_totals(state, roles, outcome),
                    )
                )
        before_totals_rows = [
            totals
            for frame, totals in totals_rows
            if marker_frame is not None and frame < marker_frame
        ]
        after_totals_rows = [
            totals
            for frame, totals in totals_rows
            if marker_frame is not None and frame >= marker_frame
        ]
        initial_totals = totals_rows[0][1] if totals_rows else {}
        final_totals = _inventory_totals(final, roles, outcome)
        before_totals = before_totals_rows[-1] if before_totals_rows else initial_totals
        after_totals = after_totals_rows[0] if after_totals_rows else final_totals
        totals_ok = bool(
            marker_frame is not None
            and before_totals == after_totals == final_totals
            and initial_totals == before_totals
        )
        checks["inventory_totals"] = _check(
            totals_ok,
            {
                "initial_totals": {str(k): v for k, v in sorted(initial_totals.items())},
                "before_rejection_totals": {
                    str(k): v for k, v in sorted(before_totals.items())
                },
                "after_rejection_totals": {
                    str(k): v for k, v in sorted(after_totals.items())
                },
                "final_totals": {str(k): v for k, v in sorted(final_totals.items())},
            },
        )
        return checks

    reduced_cost = case.get("reduced_basket_cost")
    if type(reduced_cost) is not int:
        reduced_cost = 6
    accepted = server.get("purchase_accepted")
    accepted_details = (accepted or {}).get("details") or {}
    trigger_order = ("vendor_opened", "purchase_submitted", "purchase_accepted")
    rejection_count = count("insufficient_funds_reply")
    order_counts_ok = bool(
        all(count(name) == 1 for name in trigger_order)
        and rejection_count == 0
        and order_ok(trigger_order)
    )
    reply_cliloc = accepted_details.get("reply_cliloc")
    reply_args = accepted_details.get("reply_args")
    total_cost = accepted_details.get("total_cost")
    accepted_ok = bool(
        accepted
        and reply_cliloc == 1151639
        and type(total_cost) is int
        and total_cost == reduced_cost
        and str(reply_args) == str(total_cost)
    )
    marker_ok = bool({"basket_reduced", "purchase_accepted"} <= markers)
    vendor_ok = bool(
        order_counts_ok and accepted_ok and generic_frames and marker_ok
    )
    checks["vendor_replies"] = _check(
        vendor_ok,
        {
            "server_trigger_order": ordered_names,
            "trigger_counts": {
                name: count(name) for name in (*trigger_order, "insufficient_funds_reply")
            },
            "order_ok": order_ok(trigger_order),
            "expected_reply_cliloc": 1151639,
            "expected_total_cost": reduced_cost,
            "accepted_details": accepted_details if accepted else None,
            "accepted_ok": accepted_ok,
            "generic_shop_gump_frames": generic_frames[:10],
            "markers": sorted(markers),
        },
    )

    active_rows = [
        row
        for row in rows
        if row.get("active") is not False and isinstance(row.get("state"), dict)
    ]
    if not active_rows:
        active_rows = [row for row in rows if isinstance(row.get("state"), dict)]
    baseline_state = next(
        (
            row.get("state") or {}
            for row in active_rows
            if _gold_total(row.get("state") or {}, roles, outcome) > 0
        ),
        (active_rows[0].get("state") or {}) if active_rows else {},
    )
    final_state = (active_rows[-1].get("state") or {}) if active_rows else final
    case_items = case.get("items") if isinstance(case.get("items"), dict) else {}
    item_a_case = case_items.get("item_a") or case_items.get("item-a") or {}
    item_a_graphic = _graphic_int(
        item_a_case.get("graphic") if isinstance(item_a_case, dict) else None
    )
    baseline_gold = _gold_total(baseline_state, roles, outcome)
    final_gold = _gold_total(final_state, roles, outcome)
    gold_delta_ok = final_gold - baseline_gold == -reduced_cost
    baseline_totals = _inventory_totals(baseline_state, roles, outcome)
    final_totals = _inventory_totals(final_state, roles, outcome)
    item_a_delta = (
        final_totals.get(item_a_graphic, 0)
        - baseline_totals.get(item_a_graphic, 0)
        if item_a_graphic is not None
        else None
    )
    other_graphics = (set(baseline_totals) | set(final_totals)) - {item_a_graphic}
    other_deltas = {
        graphic: final_totals.get(graphic, 0) - baseline_totals.get(graphic, 0)
        for graphic in sorted(other_graphics)
    }
    gold_sequence = [
        _gold_total(row.get("state") or {}, roles, outcome) for row in active_rows
    ]
    item_a_sequence = [
        _inventory_totals(row.get("state") or {}, roles, outcome).get(
            item_a_graphic, 0
        )
        if item_a_graphic is not None
        else 0
        for row in active_rows
    ]
    gold_increases, gold_drops = _transition_counts(gold_sequence)
    item_a_increases, item_a_drops = _transition_counts(item_a_sequence)
    gold_before = accepted_details.get(
        "gold_before", accepted_details.get("before")
    )
    gold_after = _details_gold_after(accepted_details)
    stock_before = _stock_map(accepted_details.get("stock_before"))
    stock_after = _stock_map(accepted_details.get("stock_after"))
    lines = accepted_details.get("lines")
    if not isinstance(lines, list):
        submitted = server.get("purchase_submitted")
        lines = ((submitted or {}).get("details") or {}).get("lines")
    lines = lines if isinstance(lines, list) else []
    purchased_total = sum(
        line.get("amount", 0)
        for line in lines
        if isinstance(line, dict) and type(line.get("amount")) is int
    )
    item_a_ids = _role_ids("item-a", roles, outcome)
    item_b_ids = _role_ids("item-b", roles, outcome)
    stock_ok = False
    stock_evidence = {
        "stock_before": stock_before,
        "stock_after": stock_after,
        "lines": lines,
        "purchased_total": purchased_total,
    }
    if stock_before is not None and stock_after is not None and purchased_total > 0:
        total_before = sum(stock_before.values())
        total_after = sum(stock_after.values())
        item_a_before = _stock_lookup(stock_before, item_a_ids)
        item_a_after = _stock_lookup(stock_after, item_a_ids)
        item_b_before = _stock_lookup(stock_before, item_b_ids)
        item_b_after = _stock_lookup(stock_after, item_b_ids)
        stock_evidence.update(
            {
                "total_before": total_before,
                "total_after": total_after,
                "item_a_delta": (
                    item_a_before - item_a_after
                    if item_a_before is not None and item_a_after is not None
                    else None
                ),
                "item_b_delta": (
                    item_b_before - item_b_after
                    if item_b_before is not None and item_b_after is not None
                    else None
                ),
            }
        )
        stock_ok = bool(
            total_before - total_after == purchased_total
            and (
                item_a_before is None
                or item_a_after is None
                or item_a_before - item_a_after == 1
            )
            and (
                item_b_before is None
                or item_b_after is None
                or item_b_before == item_b_after
            )
        )
    server_gold_ok = bool(
        type(gold_before) is int
        and type(gold_after) is int
        and gold_before - gold_after == reduced_cost
        and gold_before == baseline_gold
        and gold_after == final_gold
    )
    delta_ok = bool(
        gold_delta_ok
        and item_a_graphic is not None
        and item_a_delta == 1
        and all(delta == 0 for delta in other_deltas.values())
        and gold_drops == 1
        and item_a_increases == 1
        and server_gold_ok
        and stock_ok
    )
    checks["gold_and_inventory_delta"] = _check(
        delta_ok,
        {
            "baseline_gold": baseline_gold,
            "final_gold": final_gold,
            "expected_gold_delta": -reduced_cost,
            "actual_gold_delta": final_gold - baseline_gold,
            "item_a_graphic": item_a_graphic,
            "baseline_totals": {
                str(k): v for k, v in sorted(baseline_totals.items())
            },
            "final_totals": {str(k): v for k, v in sorted(final_totals.items())},
            "item_a_delta": item_a_delta,
            "other_graphics_deltas": {
                str(k): v for k, v in other_deltas.items()
            },
            "gold_transition_increases": gold_increases,
            "gold_transition_drops": gold_drops,
            "item_a_transition_increases": item_a_increases,
            "item_a_transition_drops": item_a_drops,
            "server_gold_before": gold_before,
            "server_gold_after": gold_after,
            "server_gold_ok": server_gold_ok,
            "stock": stock_evidence,
            "stock_ok": stock_ok,
        },
    )

    submitted_count = count("purchase_submitted")
    accepted_count = count("purchase_accepted")
    rejection_count = count("insufficient_funds_reply")
    accepted_position_ok = bool(
        "purchase_submitted" in positions
        and "purchase_accepted" in positions
        and positions["purchase_submitted"] < positions["purchase_accepted"]
    )
    final_shop_gump = _state_has_generic_shop_gump(final, roles, outcome)
    purchase_reply_ok = bool(
        accepted_count == 1
        and submitted_count == 1
        and rejection_count == 0
        and order_ok(("purchase_submitted", "purchase_accepted"))
        and accepted_details.get("reply_cliloc") == 1151639
        and accepted_details.get("total_cost") == reduced_cost
        and accepted_position_ok
        and not final_shop_gump
    )
    checks["purchase_reply"] = _check(
        purchase_reply_ok,
        {
            "accepted_count": accepted_count,
            "submitted_count": submitted_count,
            "rejection_count": rejection_count,
            "server_trigger_order": ordered_names,
            "accepted_after_submitted": accepted_position_ok,
            "accepted_details": accepted_details if accepted else None,
            "expected_reply_cliloc": 1151639,
            "expected_total_cost": reduced_cost,
            "final_generic_shop_gump_present": final_shop_gump,
        },
    )
    return checks


def _evaluate_11(variant_def, outcome, rows, roles):
    server = _server_triggers(outcome)
    states = _states(rows)
    final = states[-1] if states else {}
    markers = set(_markers(rows))
    checks = {}
    expected_chest = _named_role_serial(roles, outcome, "chest")
    expected_sign = _named_role_serial(roles, outcome, "sign")
    entered_marker = _marker_index(rows, "entered_house")
    left_marker = _marker_index(rows, "left_house")
    chest_trigger = server.get("chest_used")
    chest_details = (chest_trigger or {}).get("details") or {}
    chest_serial = chest_details.get("chest_serial")
    if chest_serial is None:
        chest_serial = _detail_serial(chest_details, "chest_serial", "serial")
    chest_clicks = _late_click_events(
        rows, "chest", roles, outcome, kinds=("double_click",)
    )
    chest_clicks_after_entry = [
        (index, action)
        for index, action in chest_clicks
        if not isinstance(entered_marker, int) or index >= entered_marker
    ]
    final_chest = _find_item_entries(final, "chest", roles, outcome)
    final_chest_ok = bool(final_chest) and (
        expected_chest is None
        or any(entry.get("serial") == expected_chest for entry in final_chest)
    )
    chest_ok = bool(
        chest_trigger is not None
        and expected_chest is not None
        and chest_serial == expected_chest
        and len(chest_clicks_after_entry) == 1
        and final_chest_ok
        and "chest_used" in markers
    )
    checks["chest_use_serial"] = _check(
        chest_ok,
        {
            "expected_chest_serial": expected_chest,
            "server_chest_serial": chest_serial,
            "server_chest_used": chest_details if chest_trigger else None,
            "entered_house_marker_frame": entered_marker,
            "chest_double_click_actions": [
                {"frame": index, "action": action}
                for index, action in chest_clicks
            ],
            "chest_double_click_after_entry": [
                {"frame": index, "action": action}
                for index, action in chest_clicks_after_entry
            ],
            "final_chest_entries": final_chest,
            "markers": sorted(markers),
        },
    )

    sign_trigger = server.get("sign_used")
    sign_details = (sign_trigger or {}).get("details") or {}
    sign_serial = sign_details.get("sign_serial")
    if sign_serial is None:
        sign_serial = _detail_serial(sign_details, "sign_serial", "serial")
    sign_clicks = _late_click_events(
        rows, "sign", roles, outcome, kinds=("double_click",)
    )
    sign_clicks_after_exit = [
        (index, action)
        for index, action in sign_clicks
        if not isinstance(left_marker, int) or index >= left_marker
    ]
    final_sign = _find_item_entries(final, "sign", roles, outcome)
    final_sign_ok = bool(final_sign) and (
        expected_sign is None
        or any(entry.get("serial") == expected_sign for entry in final_sign)
    )
    player_inside_false = sign_details.get("player_inside") is False
    sign_ok = bool(
        sign_trigger is not None
        and expected_sign is not None
        and sign_serial == expected_sign
        and player_inside_false
        and len(sign_clicks_after_exit) == 1
        and final_sign_ok
        and "sign_used" in markers
    )
    checks["sign_use_serial"] = _check(
        sign_ok,
        {
            "expected_sign_serial": expected_sign,
            "server_sign_serial": sign_serial,
            "server_player_inside": sign_details.get("player_inside"),
            "server_sign_used": sign_details if sign_trigger else None,
            "left_house_marker_frame": left_marker,
            "sign_double_click_actions": [
                {"frame": index, "action": action}
                for index, action in sign_clicks
            ],
            "sign_double_click_after_exit": [
                {"frame": index, "action": action}
                for index, action in sign_clicks_after_exit
            ],
            "final_sign_entries": final_sign,
            "markers": sorted(markers),
        },
    )
    return checks


def _crafted_entries(state, crafted_serial, roles, outcome):
    entries = []
    for item in _backpack_items(state, roles, outcome):
        if isinstance(crafted_serial, int) and item.get("serial") == crafted_serial:
            entries.append(item)
            continue
        if _graphic_int(item.get("graphic")) == 0x104F:
            entries.append(item)
    return entries


def _evaluate_12(variant_def, outcome, rows, roles):
    server = _server_triggers(outcome)
    states = _states(rows)
    final = states[-1] if states else {}
    checks = {}
    replies = _gump_reply_events(rows)
    reply_buttons = [action.get("button") for _, action in replies]
    relevant_buttons = [button for button in reply_buttons if button in (15, 9, 21, 0)]
    checks["gump_button_replies"] = _check(
        relevant_buttons == [15, 9, 21, 0],
        {
            "expected_relevant_buttons": [15, 9, 21, 0],
            "all_gump_reply_buttons": reply_buttons,
            "relevant_gump_reply_buttons": relevant_buttons,
            "gump_reply_actions": [
                {"frame": index, "action": action}
                for index, action in replies
            ],
        },
    )

    craft = server.get("craft_succeeded")
    craft_details = (craft or {}).get("details") or {}
    failure = server.get("failure_message_shown")
    failure_details = (failure or {}).get("details") or {}
    tool_uses_ok = bool(
        craft
        and craft_details.get("tool_uses_before") == 2
        and craft_details.get("tool_uses_after") == 1
        and failure
        and failure_details.get("tool_uses") == 1
    )
    final_tool_entries = _find_item_entries(final, "tool", roles, outcome)
    final_tool_backpack = bool(final_tool_entries) and all(
        _item_parent_category(entry, roles, outcome) == "backpack"
        for entry in final_tool_entries
    )
    server_tool = _final_server_inventory_entry(outcome, "tool")
    server_tool_ok = False
    uses_remaining_values = []
    if isinstance(final_tool_entries, list):
        for entry in final_tool_entries:
            if "uses_remaining" in entry:
                uses_remaining_values.append(entry.get("uses_remaining"))
    if isinstance(server_tool, dict):
        if "uses_remaining" in server_tool:
            uses_remaining_values.append(server_tool.get("uses_remaining"))
        server_tool_ok = (
            server_tool.get("deleted") is not True
            and _normalize_parent_role(server_tool.get("parent_role"), roles)
            in (None, "backpack")
        )
    uses_remaining_ok = all(value == 1 for value in uses_remaining_values)
    tool_ok = bool(
        tool_uses_ok
        and final_tool_backpack
        and server_tool_ok
        and uses_remaining_ok
    )
    checks["tool_uses"] = _check(
        tool_ok,
        {
            "server_craft_details": craft_details if craft else None,
            "server_failure_details": failure_details if failure else None,
            "tool_uses_ok": tool_uses_ok,
            "final_client_tool_entries": final_tool_entries,
            "final_client_tool_backpack": final_tool_backpack,
            "server_final_tool": server_tool,
            "server_tool_ok": server_tool_ok,
            "uses_remaining_values": uses_remaining_values,
            "uses_remaining_ok": uses_remaining_ok,
        },
    )

    craft_succeeded_marker = _marker_index(rows, "craft_succeeded")
    failure_marker = _marker_index(rows, "failure_message_shown")
    crafted_serial = craft_details.get("crafted_serial")
    crafted_graphic = _graphic_int(craft_details.get("crafted_graphic"))
    if crafted_graphic is None:
        crafted_graphic = 0x104F
    crafted_amount = craft_details.get("crafted_amount")
    if type(crafted_amount) is not int:
        crafted_amount = 1
    before_state = None
    before_frame = None
    for row in rows:
        state = row.get("state") or {}
        total, entries = _client_role_total(
            state, "ingot", roles, outcome, parent="backpack"
        )
        if total == 1 and entries:
            frame = _frame_order(row)
            if not isinstance(craft_succeeded_marker, int) or frame <= craft_succeeded_marker:
                before_state = state
                before_frame = frame
                if not isinstance(craft_succeeded_marker, int):
                    break
    after_craft_frames = []
    after_craft_ok = False
    after_craft_evidence = None
    if isinstance(craft_succeeded_marker, int):
        candidate_rows = [
            row
            for row in rows
            if isinstance(row.get("index"), int)
            and row.get("index") >= craft_succeeded_marker
        ]
    else:
        candidate_rows = rows
    for row in candidate_rows:
        state = row.get("state") or {}
        ingot_total, _ingot_entries = _client_role_total(
            state, "ingot", roles, outcome, parent="backpack"
        )
        crafted = _crafted_entries(state, crafted_serial, roles, outcome)
        crafted_total = sum(_item_amount(entry) for entry in crafted)
        if ingot_total == 0 and crafted_total == crafted_amount:
            after_craft_frames.append(row.get("index"))
            if not after_craft_ok:
                after_craft_ok = True
                after_craft_evidence = {
                    "frame": row.get("index"),
                    "ingot_total": ingot_total,
                    "crafted_total": crafted_total,
                    "crafted": crafted,
                }
    failure_rows = [
        row
        for row in rows
        if (
            not isinstance(failure_marker, int)
            or (
                isinstance(row.get("index"), int)
                and row.get("index") >= failure_marker
            )
        )
    ]
    failure_state = (failure_rows[-1].get("state") or {}) if failure_rows else final
    failure_ingot_total, _ = _client_role_total(
        failure_state, "ingot", roles, outcome, parent="backpack"
    )
    failure_crafted = _crafted_entries(failure_state, crafted_serial, roles, outcome)
    failure_crafted_total = sum(_item_amount(entry) for entry in failure_crafted)
    failure_tool_entries = _find_item_entries(failure_state, "tool", roles, outcome)
    failure_tool_ok = bool(failure_tool_entries) and all(
        _item_parent_category(entry, roles, outcome) == "backpack"
        for entry in failure_tool_entries
    )
    failure_client_ok = bool(
        failure_ingot_total == 0
        and failure_crafted_total == crafted_amount
        and len(failure_crafted) == 1
        and failure_tool_ok
    )
    server_ingot_before = craft_details.get("ingot_amount_before")
    server_ingot_after = craft_details.get("ingot_amount_after")
    failure_ingot_count = failure_details.get("ingot_count")
    server_resource_ok = bool(
        craft
        and server_ingot_before == 1
        and server_ingot_after == 0
        and failure
        and failure_ingot_count == 0
        and crafted_serial is not None
        and crafted_graphic == 0x104F
    )
    resource_ok = bool(
        server_resource_ok
        and before_state is not None
        and after_craft_ok
        and failure_client_ok
    )
    checks["resource_deltas"] = _check(
        resource_ok,
        {
            "server_ingot_amount_before": server_ingot_before,
            "server_ingot_amount_after": server_ingot_after,
            "server_failure_ingot_count": failure_ingot_count,
            "server_crafted_serial": crafted_serial,
            "server_crafted_graphic": craft_details.get("crafted_graphic"),
            "expected_crafted_graphic": 0x104F,
            "crafted_amount": crafted_amount,
            "server_resource_ok": server_resource_ok,
            "client_before_craft_frame": before_frame,
            "client_before_ingot_ok": before_state is not None,
            "after_craft_frames": after_craft_frames[:10],
            "after_craft_evidence": after_craft_evidence,
            "failure_marker_frame": failure_marker,
            "failure_repeat_ingot_total": failure_ingot_total,
            "failure_repeat_crafted_total": failure_crafted_total,
            "failure_repeat_crafted_entries": failure_crafted,
            "failure_repeat_tool_entries": failure_tool_entries,
            "failure_repeat_client_ok": failure_client_ok,
        },
    )
    return checks


def evaluate_checks(variant_def, outcome, rows, roles):
    scenario_id = variant_def["scenario_id"]
    variant = variant_def["variant"]
    if scenario_id == "01":
        measured = _evaluate_01(variant_def, outcome, rows, roles)
    elif scenario_id == "02":
        measured = _evaluate_02(variant, variant_def, outcome, rows, roles)
    elif scenario_id == "06":
        measured = _evaluate_06(variant_def, outcome, rows, roles)
    elif scenario_id == "09":
        measured = _evaluate_09(variant_def, outcome, rows, roles)
    elif scenario_id == "13":
        measured = _evaluate_13(variant_def, outcome, rows, roles)
    elif scenario_id == "21":
        measured = _evaluate_21(variant_def, outcome, rows, roles)
    elif scenario_id == "07":
        measured = _evaluate_07(variant_def, outcome, rows, roles)
    elif scenario_id == "08":
        measured = _evaluate_08(variant_def, outcome, rows, roles)
    elif scenario_id == "10":
        measured = _evaluate_10(variant_def, outcome, rows, roles)
    elif scenario_id == "03":
        measured = _evaluate_03(variant_def, outcome, rows, roles)
    elif scenario_id == "04":
        measured = _evaluate_04(variant_def, outcome, rows, roles)
    elif scenario_id == "05":
        measured = _evaluate_05(variant, variant_def, outcome, rows, roles)
    elif scenario_id == "11":
        measured = _evaluate_11(variant_def, outcome, rows, roles)
    elif scenario_id == "12":
        measured = _evaluate_12(variant_def, outcome, rows, roles)
    else:
        measured = {
            check_id: _unavailable("scenario evaluator not implemented yet")
            for check_id in variant_def["measured_checks"]
        }
    checks = {}
    for check_id in variant_def["measured_checks"]:
        checks[check_id] = measured.get(
            check_id, _unavailable("measured check was not evaluated")
        )
    for check_id in variant_def["visual_checks"]:
        checks[check_id] = {
            "status": "review_required",
            "evidence": "visual review required; measured state does not certify visual parity",
        }
    return checks


def _missing_actors(variant_def, outcome):
    setup = server_setups.definition(variant_def["scenario_id"])
    required = list(setup["required_actors"]) + list(setup["required_inventory"])
    roles = (outcome or {}).get("roles") if isinstance(outcome, dict) else {}
    if not isinstance(roles, dict):
        roles = {}
    actor_roles = {
        actor.get("role")
        for actor in ((outcome or {}).get("actors") or [])
        if isinstance(actor, dict)
    }
    missing = []
    for role in required:
        if not isinstance(roles.get(role), int):
            missing.append(role)
        elif role in setup["required_actors"] and role not in actor_roles:
            missing.append(role)
    return missing


def build_case_and_checks(variant_def, outcome, rows, roles, setup_meta=None, script=None):
    scenario_id = variant_def["scenario_id"]
    variant = variant_def["variant"]
    setup_id = variant_def["scenario"]["setup_id"]
    definition = server_setups.definition(setup_id)
    missing = _missing_actors(variant_def, outcome)
    problems = server_setups.validate_outcome(
        outcome,
        setup_id,
        required_triggers=variant_def["required_server_triggers"],
    ) if isinstance(outcome, dict) else ["setup outcome missing"]
    setup_verified = not problems and not missing
    trigger_evidence = _trigger_evidence(scenario_id, variant_def, outcome, rows, roles)
    canonical = _canonical_triggers(variant_def, trigger_evidence)
    server_raw = [
        t["name"]
        for t in (outcome or {}).get("triggers_fired") or []
        if isinstance(t, dict) and isinstance(t.get("name"), str)
    ]
    markers = _markers(rows)
    revision = definition["revision"]
    try:
        revision = int(revision)
    except (TypeError, ValueError):
        pass
    case_doc = {
        "schema": CASE_SCHEMA,
        "scenario_id": scenario_id,
        "variant": variant,
        "setup_id": setup_id,
        "setup_selector": scenario_id,
        "setup_revision": revision,
        "setup_verified": bool(setup_verified),
        "setup_problems": problems,
        "missing_actors": missing,
        "triggers_fired": canonical,
        "required_triggers": list(variant_def["required_triggers"]),
        "server_triggers": server_raw,
        "client_triggers": markers,
        "trigger_evidence": trigger_evidence,
        "roles": observations.normalize_roles(roles or {}),
        "setup_outcome": setup_meta,
        "script": script,
    }
    checks = evaluate_checks(variant_def, outcome, rows, roles)
    checks_doc = {
        "schema": "blooduo-differential-checks-v1",
        "scenario_id": scenario_id,
        "variant": variant,
        "checks": checks,
    }
    return case_doc, checks_doc


def write_artifacts(case_dir, variant_def, outcome, rows, roles, setup_meta=None, script=None):
    case_dir = Path(case_dir)
    case_doc, checks_doc = build_case_and_checks(
        variant_def, outcome, rows, roles, setup_meta=setup_meta, script=script
    )
    (case_dir / "case.json").write_text(
        json.dumps(case_doc, indent=2, sort_keys=True) + "\n"
    )
    (case_dir / "checks.json").write_text(
        json.dumps(checks_doc, indent=2, sort_keys=True) + "\n"
    )
    return case_doc, checks_doc
