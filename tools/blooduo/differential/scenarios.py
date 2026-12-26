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

    Roles stay flat for existing scenarios.  Scenario 21 also publishes the
    dig-site point and the chest serial (without adding it to observation role
    aliases, so replay aliases stay stable across live and offline runs).
    """
    payload = dict(roles or {})
    if str(setup_id) != "21":
        return payload
    doc = outcome_doc if isinstance(outcome_doc, dict) else {}
    points = {}
    case = doc.get("case") if isinstance(doc.get("case"), dict) else {}
    dig_site = case.get("dig_site")
    if isinstance(dig_site, dict) and all(
        type(dig_site.get(key)) is int for key in ("x", "y", "z")
    ):
        points["dig-site"] = {
            "x": dig_site["x"],
            "y": dig_site["y"],
            "z": dig_site["z"],
        }
    entities = {}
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
        return {"roles": payload, "points": points, "entities": entities}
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


def _check(condition, evidence):
    return {"status": "passed" if condition else "failed", "evidence": evidence}


def _unavailable(evidence):
    return {"status": "unavailable", "evidence": evidence}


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
