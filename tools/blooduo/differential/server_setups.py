"""Setup definitions and outcome verification for the local ModernUO lab.

The server-side staging lives in ``server_src/LabSetup.cs`` and is injected into
the ignored ModernUO checkout by ``modernuo.py``.  This module is the Python
contract used by the launcher and by tests: it names the first six recordings,
their revision, required actors, roles, inventory roles and observable triggers,
and validates the private ``setup.json`` outcome written by the server.
"""

from pathlib import Path

SETUP_SCHEMA = "blooduo-setup-outcome-v1"
SETUP_REVISION = "1"
SERVER_PIN = "ad44b97a5866980a979b342c2ddaefdfcaf0e074"
ORDER = (
    "01",
    "02",
    "06",
    "09",
    "13",
    "21",
    "07",
    "08",
    "10",
    "03",
    "04",
    "05",
    "11",
    "12",
)

COMMON_CHECKS = (
    "required_actors_present",
    "player_permissions_player",
    "player_alive_at_setup",
    "player_backpack_present",
    "player_on_expected_facet",
    "player_has_expected_serial",
    "world_was_clean",
)


def _definition(
    setup_id,
    *,
    order,
    name,
    required_actors=(),
    required_triggers=(),
    required_inventory=(),
    optional_triggers=(),
    note="",
    blocked_reason=None,
):
    return {
        "id": setup_id,
        "order": order,
        "name": name,
        "revision": SETUP_REVISION,
        "required_actors": tuple(required_actors),
        "required_triggers": tuple(required_triggers),
        "optional_triggers": tuple(optional_triggers),
        "required_inventory": tuple(required_inventory),
        "note": note,
        "blocked_reason": blocked_reason,
    }


SETUP_DEFINITIONS = {
    "01": _definition(
        "01",
        order=1,
        name="Two identical sheep cross",
        required_actors=("sheep_a", "sheep_b"),
        required_triggers=("bar_requested", "sheep_crossed"),
        note=(
            "Two frozen Sheep are staged one tile apart. Opening sheep_a's health bar "
            "sends a 0x34 status query; the server swaps their tiles and damages sheep_a."
        ),
    ),
    "02": _definition(
        "02",
        order=2,
        name="Full backpack",
        required_triggers=("full_bag_rejected", "empty_bag_drop"),
        required_inventory=("full_bag", "empty_bag", "unstackable_item"),
        note=(
            "A Bag at its 125-item limit, an empty Bag and one unstackable Dagger are "
            "staged in the backpack. Server observes the rejected and accepted drops."
        ),
    ),
    "06": _definition(
        "06",
        order=3,
        name="Last bandage",
        required_triggers=("bandage_target_requested", "bandage_consumed", "heal_applied"),
        required_inventory=("last_bandage",),
        note=(
            "Player starts injured with Healing/Anatomy 100, Dex 120 and exactly one "
            "Bandage. The server observes target request, consumption and delayed heal."
        ),
    ),
    "09": _definition(
        "09",
        order=4,
        name="Movement correction on a bridge",
        required_triggers=("first_walk", "movement_rejected"),
        note=(
            "Player is staged on a narrow bridge (found in Trammel or constructed as a "
            "fallback). The first walk after a direction change is rejected through the "
            "normal movement event, producing a movement rejection."
        ),
    ),
    "13": _definition(
        "13",
        order=5,
        name="Death with an active spell cursor",
        required_actors=("attacker", "healer"),
        required_triggers=("spell_cursor_active", "lethal_damage"),
        required_inventory=("spell_scroll",),
        optional_triggers=("resurrected", "paperdoll_requested"),
        note=(
            "A Magic Arrow scroll, a scripted attacker and a Healer beside the player "
            "are staged. When the player's target cursor becomes active, the attacker "
            "deals lethal damage through the normal damage/death path."
        ),
    ),
    "21": _definition(
        "21",
        order=6,
        name="Rising treasure chest",
        required_triggers=("dig_target_requested", "chest_risen"),
        required_inventory=("treasure_map", "shovel"),
        note=(
            "A decoded level-2 TreasureMap at a known Trammel treasure.cfg site and a "
            "Shovel are staged. Digging is normal TreasureMap DigTimer mechanics; the "
            "outcome samples chest Z and records the surfaced chest serial. Expect a "
            "clip of roughly 30 seconds for the chest to surface."
        ),
    ),
    "07": _definition(
        "07",
        order=7,
        name="The disappearing target",
        required_actors=("target_a", "target_b"),
        required_triggers=("spell_target_requested", "target_a_removed"),
        required_inventory=("spell_scroll",),
        note=(
            "A Magic Arrow scroll is staged with target_a and target_b. After the spell "
            "target request, target_a is removed; the player clicks the vacated pixel "
            "and then presses Escape."
        ),
    ),
    "08": _definition(
        "08",
        order=8,
        name="Poison at half health",
        required_actors=("helper",),
        required_triggers=("poison_tick", "cure_used", "heal_applied"),
        note=(
            "The player is staged poisoned at half health with a helper beside them. A "
            "controlled poison tick, cure and delayed heal are observed while the player "
            "health bar stays open."
        ),
    ),
    "10": _definition(
        "10",
        order=9,
        name="Loot before the corpse disappears",
        required_triggers=(
            "first_item_looted",
            "corpse_near_decay",
            "second_item_picked_up",
            "corpse_deleted",
            "drop_attempted",
        ),
        required_inventory=("corpse", "item_a", "item_b"),
        note=(
            "A nearly decayed corpse containing item_a and item_b is staged beside the "
            "player. Looting item_a, picking up item_b just before decay and dropping it "
            "as the corpse is deleted are observed."
        ),
    ),
    "03": _definition(
        "03",
        order=10,
        name="The wrong side of the door",
        required_triggers=(
            "diagonal_route_attempted",
            "door_opened",
            "moved_through_door",
            "object_used",
        ),
        required_inventory=("door", "object"),
        note=(
            "A closed door blocks a diagonal route to a usable object just beyond it. "
            "The blocked diagonal attempt, door open, move through and object use are "
            "observed."
        ),
    ),
    "04": _definition(
        "04",
        order=11,
        name="Dress in a hurry",
        required_triggers=(
            "two_handed_equip_attempted",
            "conflict_reported",
            "gear_restored",
        ),
        required_inventory=("sword", "shield", "two_handed_weapon"),
        note=(
            "A sword and shield are equipped while a two-handed weapon sits in the "
            "backpack. The rejected two-handed equip attempt and the restored gear are "
            "observed."
        ),
    ),
    "05": _definition(
        "05",
        order=12,
        name="One coin short",
        required_actors=("vendor",),
        required_triggers=(
            "vendor_opened",
            "purchase_submitted",
            "insufficient_funds_reply",
            "purchase_accepted",
        ),
        required_inventory=("gold", "item_a", "item_b"),
        note=(
            "A provisioner's fixed stock is staged one gold above the full basket cost. "
            "The insufficient-funds rejection, reduced basket and accepted purchase are "
            "observed."
        ),
    ),
    "11": _definition(
        "11",
        order=13,
        name="The house that eats clicks",
        required_triggers=("entered_house", "chest_used", "left_house", "sign_used"),
        required_inventory=("chest", "sign", "roof", "door"),
        note=(
            "A chest sits under a roof and an exterior sign aligns along the same sight "
            "line. Entering the house, using the chest, leaving and using the sign are "
            "observed."
        ),
    ),
    "12": _definition(
        "12",
        order=14,
        name="Craft with the last ingot",
        required_triggers=(
            "craft_succeeded",
            "failure_message_shown",
            "message_closed",
        ),
        required_inventory=("tool", "ingot"),
        note=(
            "A crafting tool and exactly enough resources for one guaranteed success are "
            "staged. A successful craft, a repeated failure and closing the failure "
            "message are observed."
        ),
    ),
}

# Kept as a mapping alias for callers that expect a plain lookup.
SETUP_ORDER = ORDER


def definition(setup_id):
    try:
        return SETUP_DEFINITIONS[str(setup_id)]
    except KeyError as error:
        raise ValueError(f"Unknown differential setup id {setup_id!r}") from error


def setup_paths(case_dir):
    """Private fixture metadata paths for one capture/case directory."""
    case = Path(case_dir)
    return {
        "outcome": case / "setup.json",
        "manifest_fragment": case / "setup-manifest.json",
    }


def _is_serial(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _is_point(value):
    return (
        isinstance(value, dict)
        and all(isinstance(value.get(k), int) and not isinstance(value.get(k), bool) for k in ("x", "y", "z"))
    )


def required_triggers_for(setup_id, variant=None):
    """Expected trigger names for a specific first-six variant recording.

    Separate variant recordings (notably 02 full-bag-rejected vs
    empty-bag-success) only need to observe the branch trigger(s), while the
    server outcome still records the definition's full expected-trigger list.
    """
    expected = definition(setup_id)["required_triggers"]
    if variant is not None:
        branch = VARIANT_TRIGGERS.get((str(setup_id), str(variant)))
        if branch:
            return branch
    return expected


VARIANT_TRIGGERS = {
    ("02", "full-bag-rejected"): ("full_bag_rejected",),
    ("02", "empty-bag-success"): ("empty_bag_drop",),
    ("05", "insufficient-funds-reject"): (
        "vendor_opened",
        "purchase_submitted",
        "insufficient_funds_reply",
    ),
    ("05", "reduced-basket-purchase"): (
        "vendor_opened",
        "purchase_submitted",
        "purchase_accepted",
    ),
}


def validate_outcome(
    outcome,
    setup_id,
    *,
    require_triggers=True,
    require_actors=True,
    required_triggers=None,
):
    """Return a list of human-readable problems with a server setup outcome."""
    problems = []
    try:
        expected = definition(setup_id)
    except ValueError as error:
        return [str(error)]

    if not isinstance(outcome, dict):
        return ["setup outcome is missing or not a JSON object"]

    if outcome.get("schema") != SETUP_SCHEMA:
        problems.append(f"unexpected outcome schema {outcome.get('schema')!r}")
    if str(outcome.get("setup_id")) != str(setup_id):
        problems.append(f"outcome setup_id {outcome.get('setup_id')!r} does not match {setup_id!r}")
    if outcome.get("setup_revision") != expected["revision"]:
        problems.append(
            f"setup revision {outcome.get('setup_revision')!r} != {expected['revision']!r}"
        )
    if outcome.get("server_pin") != SERVER_PIN:
        problems.append(f"unexpected ModernUO pin {outcome.get('server_pin')!r}")
    if expected["blocked_reason"]:
        problems.append(f"setup definition blocked: {expected['blocked_reason']}")

    status = outcome.get("status")
    if status != "ready":
        reason = outcome.get("blocked_reason") or "unknown"
        detail = outcome.get("blocked_detail") or ""
        problems.append(f"setup is {status!r}: {reason} {detail}".strip())
        return problems

    if outcome.get("blocked_reason") not in (None, ""):
        problems.append(f"ready outcome has blocked_reason {outcome.get('blocked_reason')!r}")

    recorded_expected = outcome.get("expected_triggers")
    if recorded_expected != list(expected["required_triggers"]):
        problems.append(
            f"expected triggers {recorded_expected!r} != definition {list(expected['required_triggers'])!r}"
        )

    player = outcome.get("player")
    if not isinstance(player, dict):
        problems.append("player metadata missing")
    else:
        if not _is_serial(player.get("serial")):
            problems.append("player serial missing")
        if player.get("mobile_access_level") != "Player":
            problems.append(
                f"player mobile access level is {player.get('mobile_access_level')!r}, expected Player"
            )
        if player.get("account_access_level") != "Player":
            problems.append(
                f"player account access level is {player.get('account_access_level')!r}, expected Player"
            )
        facet = player.get("facet")
        if not isinstance(facet, str) or not facet or facet in ("None", "Internal"):
            problems.append(f"player facet is invalid: {facet!r}")
        if not _is_point(player.get("location")):
            problems.append("player location missing")
        if not isinstance(player.get("skills"), dict):
            problems.append("player skills missing")
        if not isinstance(player.get("hits"), int) or not isinstance(player.get("max_hits"), int):
            problems.append("player hits missing")
        elif not 0 <= player["hits"] <= player["max_hits"]:
            problems.append("player hits outside expected range")

    roles = outcome.get("roles")
    if not isinstance(roles, dict):
        problems.append("roles metadata missing")
        roles = {}
    else:
        if not _is_serial(roles.get("player")):
            problems.append("roles.player serial missing")
        if isinstance(player, dict) and roles.get("player") != player.get("serial"):
            problems.append("roles.player does not match player serial")
        for role in ("player", *expected["required_actors"]):
            if not _is_serial(roles.get(role)):
                problems.append(f"required role {role!r} has no valid serial")
        for role in expected["required_inventory"]:
            if not _is_serial(roles.get(role)):
                problems.append(f"required inventory role {role!r} has no valid serial")

    actors = outcome.get("actors")
    actors_by_role = {}
    if not isinstance(actors, list):
        problems.append("actors metadata missing")
    else:
        for actor in actors:
            if not isinstance(actor, dict) or not isinstance(actor.get("role"), str):
                problems.append("actor entry is malformed")
                continue
            actors_by_role[actor["role"]] = actor
            if not _is_serial(actor.get("serial")):
                problems.append(f"actor {actor['role']!r} serial missing")
            elif roles.get(actor["role"]) != actor["serial"]:
                problems.append(f"actor {actor['role']!r} serial disagrees with roles")
            if actor.get("facet") in (None, "", "None", "Internal"):
                problems.append(f"actor {actor['role']!r} has invalid facet")
            if not _is_point(actor.get("location")):
                problems.append(f"actor {actor['role']!r} location missing")
            if not isinstance(actor.get("type"), str) or not actor["type"]:
                problems.append(f"actor {actor['role']!r} type missing")
        if require_actors:
            for role in expected["required_actors"]:
                if role not in actors_by_role:
                    problems.append(f"required actor {role!r} missing from setup outcome")

    inventory = outcome.get("inventory")
    inventory_by_role = {}
    if not isinstance(inventory, list):
        problems.append("inventory metadata missing")
    else:
        for entry in inventory:
            if not isinstance(entry, dict) or not isinstance(entry.get("role"), str):
                problems.append("inventory entry is malformed")
                continue
            inventory_by_role[entry["role"]] = entry
            if not _is_serial(entry.get("serial")):
                problems.append(f"inventory item {entry['role']!r} serial missing")
            elif roles.get(entry["role"]) != entry["serial"]:
                problems.append(f"inventory item {entry['role']!r} serial disagrees with roles")
            if not isinstance(entry.get("parent_role"), str) or not entry["parent_role"]:
                problems.append(f"inventory item {entry['role']!r} parent role missing")
        for role in expected["required_inventory"]:
            if role not in inventory_by_role:
                problems.append(f"required inventory role {role!r} missing from setup outcome")

    checks = outcome.get("checks")
    if not isinstance(checks, dict):
        problems.append("checks metadata missing")
        checks = {}
    else:
        for name in COMMON_CHECKS:
            if checks.get(name) is not True:
                problems.append(f"setup check {name!r} is not true")
        for name, value in checks.items():
            if not isinstance(value, bool):
                problems.append(f"setup check {name!r} is not boolean")
            elif not value:
                problems.append(f"setup check {name!r} failed")

    triggers = outcome.get("triggers_fired")
    fired_names = []
    if not isinstance(triggers, list):
        problems.append("triggers_fired metadata missing")
        triggers = []
    else:
        for trigger in triggers:
            if not isinstance(trigger, dict) or not isinstance(trigger.get("name"), str):
                problems.append("trigger entry is malformed")
                continue
            fired_names.append(trigger["name"])
            if not isinstance(trigger.get("details"), dict):
                problems.append(f"trigger {trigger['name']!r} has no details")
        if len(fired_names) != len(set(fired_names)):
            problems.append("duplicate trigger entries recorded")
        if require_triggers:
            required = (
                list(expected["required_triggers"])
                if required_triggers is None
                else list(required_triggers)
            )
            for name in required:
                if name not in fired_names:
                    problems.append(f"required trigger {name!r} did not fire")

    final_state = outcome.get("final_state")
    if isinstance(final_state, dict):
        final_player = final_state.get("player")
        if isinstance(final_player, dict):
            if final_player.get("access_level") != "Player":
                problems.append(
                    f"player final access level is {final_player.get('access_level')!r}, expected Player"
                )
        final_inventory = final_state.get("inventory")
        if isinstance(final_inventory, list):
            for entry in final_inventory:
                if isinstance(entry, dict) and entry.get("deleted") is True:
                    # Deleting a consumed item is valid (06), but the outcome still records roles.
                    continue
    elif final_state is not None:
        problems.append("final_state metadata is malformed")

    return problems


def verify_outcome(
    outcome,
    setup_id,
    *,
    require_triggers=True,
    require_actors=True,
    required_triggers=None,
):
    problems = validate_outcome(
        outcome,
        setup_id,
        require_triggers=require_triggers,
        require_actors=require_actors,
        required_triggers=required_triggers,
    )
    if problems:
        raise ValueError("; ".join(problems))
    return outcome
