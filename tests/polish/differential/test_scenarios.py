"""Scenario scripts, role mappings and catalog-compatible artifact checks."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

import support  # noqa: F401  (sets up tools/blooduo/differential on sys.path)
import catalog
import lab
import observations
import scenarios
import server_setups
import visual


def make_outcome(setup_id, triggers=(), final_inventory=None, missing_actor=None, hits=100):
    definition = server_setups.definition(setup_id)
    roles = {"player": 1, "backpack": 0x40000001}
    actors = []
    for index, role in enumerate(definition["required_actors"], start=2):
        if role == missing_actor:
            continue
        roles[role] = index
        actors.append(
            {
                "role": role,
                "serial": index,
                "type": "FakeActor",
                "name": role,
                "body": 207,
                "hue": 0,
                "facet": "Trammel",
                "location": {"x": 3499 + index, "y": 2572, "z": 14},
                "hits": 100,
                "max_hits": 100,
                "alive": True,
                "frozen": True,
            }
        )
    for index, role in enumerate(definition["required_inventory"], start=100):
        roles[role] = 0x40000000 + index
    inventory = []
    for index, role in enumerate(definition["required_inventory"], start=100):
        inventory.append(
            {
                "role": role,
                "serial": roles[role],
                "type": "FakeItem",
                "item_id": 1,
                "amount": 1,
                "deleted": False,
                "parent_role": "backpack",
                "parent_serial": roles["backpack"],
                "layer": "Invalid",
                "items": 0,
                "total_items": 0,
                "max_items": 125,
            }
        )
    return {
        "schema": server_setups.SETUP_SCHEMA,
        "setup_id": setup_id,
        "setup_revision": definition["revision"],
        "server_pin": server_setups.SERVER_PIN,
        "status": "ready",
        "blocked_reason": None,
        "blocked_detail": None,
        "expected_triggers": list(definition["required_triggers"]),
        "required_actors": [r for r in definition["required_actors"] if r != missing_actor],
        "world_baseline": {"initial_mobiles": 0, "initial_items": 3},
        "player": {
            "serial": 1,
            "name": "Test Pilot",
            "account": "LocalPilot",
            "mobile_access_level": "Player",
            "account_access_level": "Player",
            "facet": "Trammel",
            "map": 1,
            "location": {"x": 3500, "y": 2571, "z": 14},
            "direction": "South",
            "body": 400,
            "hue": 0x83EA,
            "hits": hits,
            "max_hits": 100,
            "str": 100,
            "dex": 100,
            "int": 25,
            "skills": {"Healing": 100.0, "Anatomy": 100.0},
        },
        "roles": roles,
        "actors": actors,
        "inventory": inventory,
        "checks": {name: True for name in server_setups.COMMON_CHECKS},
        "triggers_fired": [
            {"name": name, "at": "2026-01-01T00:00:00Z", "step": i + 1, "details": {}}
            for i, name in enumerate(triggers)
        ],
        "final_state": {
            "player": {
                "serial": 1,
                "access_level": "Player",
                "alive": True,
                "hits": hits,
                "max_hits": 100,
            },
            "inventory": (
                final_inventory
                if final_inventory is not None
                else [
                    {
                        "role": role,
                        "serial": roles[role],
                        "deleted": False,
                        "amount": 1,
                        "parent_role": "backpack",
                    }
                    for role in definition["required_inventory"]
                ]
            ),
        },
    }


def make_state(
    *,
    hits=100,
    held=False,
    held_item=None,
    health_bars=1,
    gumps=None,
    items=None,
    mobiles=None,
    targeting=False,
):
    player = {
        "role": "player",
        "serial": 1,
        "graphic": 400,
        "hue": 0x83EA,
        "hits": hits if hits != 100 or True else hits,
        "max_hits": 100,
        "dead": False,
        "x": 3501,
        "y": 2572,
        "z": 14,
        "direction": 2,
    }
    if mobiles is None:
        mobiles = [
            player,
            {
                "role": "sheep-a",
                "serial": 2,
                "graphic": 207,
                "hue": 0,
                "hits": 58,
                "max_hits": 100,
                "dead": False,
                "x": 3500,
                "y": 2572,
                "z": 14,
                "direction": 2,
            },
            {
                "role": "sheep-b",
                "serial": 3,
                "graphic": 207,
                "hue": 0,
                "hits": 100,
                "max_hits": 100,
                "dead": False,
                "x": 3499,
                "y": 2572,
                "z": 14,
                "direction": 6,
            },
        ]
    if items is None:
        items = [
            {
                "role": "backpack",
                "serial": 0x40000003,
                "graphic": 3701,
                "hue": 0,
                "amount": 1,
                "parent": "player",
                "layer": 21,
                "x": 0,
                "y": 0,
                "z": 0,
            },
        ]
    if gumps is None:
        gumps = [{"gump_type": "HealthBar", "serial": "sheep-a"}]
    return {
        "schema": 2,
        "serial": 1,
        "x": 3501,
        "y": 2572,
        "z": 14,
        "graphic": 400,
        "direction": 2,
        "hits": hits,
        "max_hits": 100,
        "map": 1,
        "targeting": targeting,
        "health_bars": health_bars,
        "held": held,
        "view": {"width": 640, "height": 480, "pointer_x": 100, "pointer_y": 100},
        "player": player,
        "mobiles": mobiles,
        "items": items,
        "gumps": gumps,
        "held_item": held_item,
        "target": {
            "active": targeting,
            "cursor": 1 if targeting else None,
            "selected": None,
            "last_target": None,
        },
    }


def make_row(index, state, *, actions=(), markers=None, triggers=None, evidence=None, delta=100):
    row = {
        "index": index,
        "delta": delta,
        "active": True,
        "image": True,
        "steps": [delta],
        "events": [],
        "actions": list(actions),
        "state": state,
        "triggers": list(triggers or []),
        "trigger_evidence": list(evidence or []),
    }
    if markers:
        row["manual_triggers"] = list(markers)
    return row


def items_state(parent="backpack", item_present=True):
    items = [
        {
            "role": "backpack",
            "serial": 0x40000003,
            "graphic": 3701,
            "hue": 0,
            "amount": 1,
            "parent": "player",
            "layer": 21,
            "x": 0,
            "y": 0,
            "z": 0,
        },
        {
            "role": "bag-empty",
            "serial": 0x40000098,
            "graphic": 3702,
            "hue": 0,
            "amount": 1,
            "parent": "backpack",
            "layer": 0,
            "x": 100,
            "y": 100,
            "z": 0,
        },
        {
            "role": "bag-full",
            "serial": 0x4000001A,
            "graphic": 3702,
            "hue": 0,
            "amount": 1,
            "parent": "backpack",
            "layer": 0,
            "x": 50,
            "y": 50,
            "z": 0,
        },
    ]
    if item_present:
        items.append(
            {
                "role": "item",
                "serial": 0x40000099,
                "graphic": 3922,
                "hue": 0,
                "amount": 1,
                "parent": parent,
                "layer": 0,
                "x": 50,
                "y": 50,
                "z": 0,
            }
        )
    return items


def rows_01():
    base = make_state()
    rows = [make_row(0, copy.deepcopy(base), actions=[{"action": "single_click", "entity": "sheep-a"}])]
    rows.append(
        make_row(
            1,
            copy.deepcopy(base),
            actions=[
                {"action": "close_status", "entity": "sheep-a"},
                {"action": "status_request", "entity": "sheep-a", "kind": 4},
            ],
            markers=["bar_drag_created"],
            delta=300,
        )
    )
    rows.append(
        make_row(
            2,
            copy.deepcopy(base),
            actions=[{"action": "double_click", "entity": "sheep-a"}],
            markers=["bar_selected"],
        )
    )
    rows.append(
        make_row(
            3,
            copy.deepcopy(base),
            actions=[{"action": "double_click", "entity": "sheep-b"}],
            markers=["sheep_b_world_clicked"],
        )
    )
    return rows


def rows_02_full():
    held_state = make_state(
        gumps=[{"gump_type": "Container", "serial": "backpack"}],
        held=True,
        held_item={"role": "item", "serial": 0x40000099, "container": "backpack"},
        items=items_state(item_present=False),
    )
    final_state = make_state(
        gumps=[{"gump_type": "Container", "serial": "backpack"}],
        held=False,
        items=items_state(parent="backpack"),
    )
    return [
        make_row(
            0,
            held_state,
            actions=[{"action": "pick_up", "entity": "item", "amount": 1}],
            markers=["pickup_item"],
        ),
        make_row(
            1,
            final_state,
            actions=[
                {
                    "action": "drop",
                    "entity": "item",
                    "container": "bag-full",
                    "x": 65535,
                    "y": 65535,
                    "z": 0,
                    "slot": 0,
                }
            ],
            markers=["drop_into_full_bag", "rejection_received"],
        ),
    ]


def rows_02_empty():
    def container_state(parent, *, held=False, item_present=True):
        return make_state(
            gumps=[{"gump_type": "Container", "serial": "backpack"}],
            held=held,
            held_item=(
                {"role": "item", "serial": 0x40000099, "container": "backpack"}
                if held
                else None
            ),
            items=items_state(parent=parent, item_present=item_present),
        )

    return [
        make_row(
            0,
            container_state("backpack", item_present=False),
            actions=[{"action": "pick_up", "entity": "item", "amount": 1}],
            markers=["pickup_item"],
        ),
        make_row(
            1,
            container_state("backpack"),
            actions=[
                {
                    "action": "drop",
                    "entity": "item",
                    "container": "bag-full",
                    "x": 65535,
                    "y": 65535,
                    "z": 0,
                    "slot": 0,
                }
            ],
            markers=["drop_into_full_bag", "rejection_received"],
        ),
        make_row(
            2,
            container_state("backpack", held=True, item_present=False),
            actions=[{"action": "pick_up", "entity": "item", "amount": 1}],
        ),
        make_row(
            3,
            container_state("bag-empty"),
            actions=[
                {
                    "action": "drop",
                    "entity": "item",
                    "container": "bag-empty",
                    "x": 65535,
                    "y": 65535,
                    "z": 0,
                    "slot": 0,
                }
            ],
            markers=["drop_into_empty_bag", "drop_accepted"],
        ),
    ]


def rows_06():
    bandage_items = [
        {
            "role": "backpack",
            "serial": 0x40000003,
            "graphic": 3701,
            "hue": 0,
            "amount": 1,
            "parent": "player",
            "layer": 21,
            "x": 0,
            "y": 0,
            "z": 0,
        }
    ]
    bandage = {
        "role": "bandage",
        "serial": 0x4000010A,
        "graphic": 3617,
        "hue": 0,
        "amount": 1,
        "parent": "backpack",
        "layer": 0,
        "x": 50,
        "y": 50,
        "z": 0,
    }
    initial = make_state(
        hits=40,
        gumps=[{"gump_type": "HealthBar", "serial": "player"}],
        items=[*bandage_items, bandage],
        targeting=True,
    )
    targeted = copy.deepcopy(initial)
    targeted["target"]["active"] = False
    targeted["targeting"] = False
    targeted["items"] = bandage_items
    healed = copy.deepcopy(targeted)
    healed["hits"] = 82
    healed["player"]["hits"] = 82
    return [
        make_row(
            0,
            initial,
            actions=[{"action": "double_click", "entity": "bandage"}],
            markers=["bandage_double_clicked"],
            delta=100,
        ),
        make_row(
            1,
            targeted,
            actions=[
                {
                    "action": "target_object",
                    "entity": "player",
                    "cursor_id": 1,
                    "target_type": 2,
                    "x": 3501,
                    "y": 2572,
                    "z": 14,
                    "graphic": 400,
                }
            ],
            markers=["player_bar_targeted", "target_cursor_cleared"],
            delta=100,
        ),
        make_row(
            2,
            healed,
            triggers=["health_update"],
            evidence=[
                {
                    "trigger": "health_update",
                    "entities": ["player"],
                    "evidence": {"changes": []},
                }
            ],
            delta=3000,
        ),
    ]


def _player_row_state(
    *,
    x=3502,
    y=2571,
    z=14,
    direction=2,
    hits=100,
    dead=False,
    graphic=400,
    targeting=False,
    gumps=None,
    items=None,
    mobiles=None,
):
    state = make_state(
        hits=hits,
        targeting=targeting,
        gumps=list(gumps or []),
        items=items,
        mobiles=mobiles,
    )
    state["x"] = x
    state["y"] = y
    state["z"] = z
    state["direction"] = direction
    state["graphic"] = graphic
    state["hits"] = hits
    state["player"].update(
        {
            "x": x,
            "y": y,
            "z": z,
            "direction": direction,
            "hits": hits,
            "dead": dead,
            "graphic": graphic,
        }
    )
    for mobile in state.get("mobiles") or []:
        if mobile.get("role") == "player":
            mobile.update(
                {
                    "x": x,
                    "y": y,
                    "z": z,
                    "direction": direction,
                    "hits": hits,
                    "dead": dead,
                    "graphic": graphic,
                }
            )
    return state


def rows_09():
    start = _player_row_state(gumps=[])
    moved = _player_row_state(x=3503, gumps=[])
    rows = [
        make_row(0, copy.deepcopy(start)),
        make_row(
            1,
            copy.deepcopy(start),
            actions=[{"action": "walk", "direction": 2, "sequence": 0}],
            markers=["movement_requested"],
        ),
        make_row(
            2,
            copy.deepcopy(moved),
            actions=[{"action": "walk", "direction": 0, "sequence": 1}],
            markers=["scripted_rejection"],
        ),
        make_row(
            3,
            copy.deepcopy(moved),
            actions=[{"action": "walk", "direction": 2, "sequence": 2}],
            markers=["direction_changed"],
        ),
        make_row(4, copy.deepcopy(moved), markers=["movement_stopped"]),
        make_row(5, copy.deepcopy(moved)),
    ]
    rows[1]["events"] = [
        {"step": 0, "op": "pointer_down", "x": 440, "y": 240, "button": "right"}
    ]
    rows[4]["events"] = [
        {"step": 0, "op": "pointer_up", "x": 440, "y": 240, "button": "right"}
    ]
    return rows


def outcome_09():
    outcome = make_outcome("09", ["first_walk", "movement_rejected"])
    outcome["player"]["location"] = {"x": 3502, "y": 2571, "z": 14}
    outcome["triggers_fired"] = [
        {
            "name": "first_walk",
            "at": "2026-01-01T00:00:00Z",
            "step": 1,
            "details": {
                "direction": "East",
                "from": {"x": 3502, "y": 2571, "z": 14},
            },
        },
        {
            "name": "movement_rejected",
            "at": "2026-01-01T00:00:01Z",
            "step": 2,
            "details": {
                "direction": "North",
                "previous_direction": "East",
                "location": {"x": 3503, "y": 2571, "z": 14},
                "facing": "East",
            },
        },
    ]
    outcome["final_state"]["player"].update(
        {
            "location": {"x": 3503, "y": 2571, "z": 14},
            "direction": "East",
        }
    )
    return outcome


def rows_13():
    alive = _player_row_state(hits=100, dead=False, graphic=400, gumps=[])
    targeting = _player_row_state(
        hits=100, dead=False, graphic=400, targeting=True, gumps=[]
    )
    dead = _player_row_state(hits=0, dead=True, graphic=402, gumps=[])
    offered = _player_row_state(
        hits=0,
        dead=True,
        graphic=402,
        gumps=[{"gump_type": "None", "serial": "serial-a0e1f83a"}],
    )
    restored = _player_row_state(
        hits=10, dead=False, graphic=400, gumps=[]
    )
    paperdoll = _player_row_state(
        hits=10,
        dead=False,
        graphic=400,
        gumps=[{"gump_type": "PaperDoll", "serial": "player"}],
    )
    rows = [
        make_row(0, copy.deepcopy(alive)),
        make_row(
            1,
            copy.deepcopy(targeting),
            actions=[{"action": "double_click", "entity": "spell-scroll"}],
            markers=["cursor_armed"],
        ),
        make_row(
            2,
            copy.deepcopy(dead),
            actions=[{"action": "target_cancel", "mode": 0, "cursor_id": 1, "target_type": 3}],
            markers=["lethal_damage", "death_state_entered"],
        ),
        make_row(
            3,
            copy.deepcopy(dead),
            markers=["pending_target_attempted"],
        ),
        make_row(4, copy.deepcopy(offered), markers=["resurrection_offered"]),
        make_row(
            5,
            copy.deepcopy(restored),
            actions=[
                {
                    "action": "gump_reply",
                    "gump": "serial-a0e1f83a",
                    "button": 1,
                }
            ],
            markers=["resurrection_accepted"],
        ),
        make_row(6, copy.deepcopy(paperdoll), markers=["paperdoll_reopened"]),
        make_row(7, copy.deepcopy(paperdoll)),
    ]
    rows[3]["events"] = [
        {"step": 0, "op": "pointer_down", "x": 364, "y": 244, "button": "left"}
    ]
    return rows


def outcome_13():
    triggers = [
        ("spell_cursor_active", {"target_type": "SpellTarget`1"}),
        ("lethal_damage", {"hits_after": 0, "alive": False, "body": 402}),
        ("death_state_entered", {"alive": False, "body": 402}),
        ("resurrection_offered", {"healer_serial": 3}),
        (
            "resurrected",
            {"hits": 10, "max_hits": 100, "body": 400, "alive": True},
        ),
        ("paperdoll_requested", {"after_death": True, "player_alive": True}),
    ]
    outcome = make_outcome(
        "13",
        [
            "spell_cursor_active",
            "lethal_damage",
            "resurrection_offered",
            "resurrected",
            "paperdoll_requested",
            "death_state_entered",
        ],
    )
    outcome["triggers_fired"] = [
        {
            "name": name,
            "at": "2026-01-01T00:00:00Z",
            "step": index + 1,
            "details": details,
        }
        for index, (name, details) in enumerate(triggers)
    ]
    outcome["player"].update({"hits": 100, "max_hits": 100, "body": 400})
    outcome["final_state"]["player"].update(
        {"alive": True, "hits": 10, "max_hits": 100, "body": 400}
    )
    return outcome


def rows_21():
    chest = {
        "role": "serial-000004d2",
        "serial": 1234,
        "graphic": 3648,
        "hue": 0,
        "amount": 1,
        "parent": None,
        "layer": 0,
        "x": 100,
        "y": 200,
        "z": -15,
    }
    weapons = [
        {
            "role": "backpack",
            "serial": 0x40000003,
            "graphic": 3701,
            "hue": 0,
            "amount": 1,
            "parent": "player",
            "layer": 21,
            "x": 0,
            "y": 0,
            "z": 0,
        }
    ]

    def state_with_chest(z):
        item = dict(chest, z=z)
        player = {
            "role": "player",
            "serial": 1,
            "graphic": 400,
            "hue": 0x83EA,
            "hits": 100,
            "max_hits": 100,
            "dead": False,
            "x": 98,
            "y": 199,
            "z": 0,
            "direction": 2,
        }
        guardians = [
            {
                "role": "serial-00000002",
                "serial": 2,
                "graphic": 1,
                "hue": 0,
                "hits": 10,
                "max_hits": 10,
                "dead": False,
                "x": 101,
                "y": 201,
                "z": 0,
                "direction": 2,
            },
            {
                "role": "serial-00000003",
                "serial": 3,
                "graphic": 1,
                "hue": 0,
                "hits": 10,
                "max_hits": 10,
                "dead": False,
                "x": 99,
                "y": 201,
                "z": 0,
                "direction": 2,
            },
        ]
        state = make_state(
            gumps=[],
            items=[*weapons, item],
            mobiles=[player, *guardians],
        )
        state["x"] = 98
        state["y"] = 199
        state["z"] = 0
        state["player"] = player
        return state

    base = _player_row_state(x=98, y=199, z=0, gumps=[], items=weapons)
    below = state_with_chest(-15)
    surfaced = state_with_chest(0)
    rows = [
        make_row(0, copy.deepcopy(base)),
        make_row(
            1,
            copy.deepcopy(base),
            actions=[
                {
                    "action": "target_object",
                    "cursor_id": 1,
                    "target_type": 0,
                    "entity": "treasure-map",
                    "x": 1,
                    "y": 1,
                    "z": 0,
                    "graphic": 5356,
                }
            ],
        ),
        make_row(
            2,
            copy.deepcopy(base),
            actions=[
                {
                    "action": "target_xyz",
                    "cursor_id": 2,
                    "target_type": 0,
                    "x": 100,
                    "y": 200,
                    "z": 0,
                    "graphic": 0,
                }
            ],
            markers=["digging_started"],
        ),
        make_row(3, copy.deepcopy(below), markers=["chest_rising_started"]),
        make_row(
            4,
            copy.deepcopy(surfaced),
            actions=[
                {"action": "double_click", "entity": "serial-000004d2"}
            ],
            markers=["chest_surfaced", "guardians_spawned", "chest_use_clicked"],
        ),
        make_row(5, copy.deepcopy(surfaced)),
    ]
    return rows


def outcome_21():
    outcome = make_outcome(
        "21",
        [
            "dig_target_requested",
            "chest_rising_started",
            "chest_risen",
            "guardians_spawned",
        ],
    )
    dig_site = {"x": 100, "y": 200, "z": 0}
    triggers = [
        (
            "dig_target_requested",
            {"dig_site": dig_site, "map_serial": outcome["roles"]["treasure_map"]},
        ),
        (
            "chest_rising_started",
            {"chest_serial": 1234, "chest_z": -15, "dig_site": dig_site},
        ),
        (
            "chest_risen",
            {
                "chest_serial": 1234,
                "chest_z": 0,
                "dig_site": dig_site,
                "chest_z_samples": ["-15", "0"],
            },
        ),
        (
            "guardians_spawned",
            {
                "chest_serial": 1234,
                "count": 2,
                "serials": [2, 3],
                "types": ["Gargoyle", "Gazer"],
            },
        ),
    ]
    outcome.setdefault("case", {})["dig_site"] = dig_site
    outcome["triggers_fired"] = [
        {
            "name": name,
            "at": "2026-01-01T00:00:00Z",
            "step": index + 1,
            "details": details,
        }
        for index, (name, details) in enumerate(triggers)
    ]
    outcome["final_state"]["treasure"] = {
        "dig_site": dig_site,
        "map_serial": outcome["roles"]["treasure_map"],
        "map_completed": True,
        "chest_serial": 1234,
        "chest_z_samples": ["-15", "0"],
        "chest_surfaced": True,
    }
    return outcome


class ScriptTests(unittest.TestCase):
    def test_first_six_scripts_are_valid_and_use_semantic_targets(self):
        for scenario_id in ("01", "02", "06", "09", "13", "21"):
            scenario = scenarios.SCENARIOS[scenario_id]
            for variant_name in scenario["variants"]:
                variant = scenarios.resolve(scenario_id, variant_name)
                with self.subTest(scenario=scenario_id, variant=variant_name):
                    script = scenarios.build_script(variant)
                    self.assertEqual(script["schema"], scenarios.SCRIPT_SCHEMA)
                    self.assertEqual(scenarios.validate_script(script), [])
                    self.assertTrue(script["events"])
                    ops = {event["op"] for event in script["events"]}
                    self.assertIn("trigger", ops)
                    self.assertNotIn("x", {
                        key
                        for event in script["events"]
                        if event["op"] != "scroll"
                        for key in event
                    })

    def test_script_validation_rejects_bad_input(self):
        good = scenarios.build_script(scenarios.resolve("01", "crossing"))
        mutations = [
            ("schema", "other"),
            ("events", "not-a-list"),
            ("events", [{"at_ms": 10, "op": "bogus"}]),
            ("events", [{"at_ms": 10, "op": "trigger"}]),
            ("events", [{"at_ms": 10, "op": "click"}]),
            ("events", [{"at_ms": 10, "op": "drag"}]),
            ("events", [{"at_ms": 10, "op": "trigger", "name": "x"},
                        {"at_ms": 5, "op": "trigger", "name": "y"}]),
            ("events", [{"at_ms": 10, "op": "key", "key": "a"}]),
            ("events", [{"at_ms": 10, "op": "scroll", "button": "sideways"}]),
            ("events", [{"at_ms": 10, "op": "click", "target": {"kind": "bogus"}}]),
            ("events", [{"at_ms": 10, "op": "click",
                         "target": {"kind": "container_item", "container": "backpack"}}]),
            ("events", [{"at_ms": 10, "op": "click",
                         "target": {"kind": "offset", "of": {"kind": "point", "x": 1, "y": 2}, "dx": "x", "dy": 0}}]),
        ]
        for key, value in mutations:
            bad = copy.deepcopy(good)
            bad[key] = value
            with self.subTest(key=key, value=value):
                self.assertTrue(scenarios.validate_script(bad))

    def test_manual_trigger_markers_are_explicit_with_named_evidence(self):
        state = make_state()
        triggers = visual.detect_triggers(state, state, ["bar_selected"])
        self.assertEqual(triggers[0]["trigger"], "explicit")
        self.assertEqual(triggers[0]["evidence"]["name"], "bar_selected")


class MetadataTests(unittest.TestCase):
    def test_role_mapping_maps_setup_snake_roles_to_catalog_names(self):
        outcome = make_outcome("02")
        mapped = scenarios.map_roles("02", outcome["roles"], extra={"extra": 99})
        self.assertEqual(mapped["bag-full"], outcome["roles"]["full_bag"])
        self.assertEqual(mapped["bag-empty"], outcome["roles"]["empty_bag"])
        self.assertEqual(mapped["item"], outcome["roles"]["unstackable_item"])
        self.assertEqual(mapped["player"], 1)
        self.assertEqual(mapped["extra"], 99)
        outcome_01 = make_outcome("01")
        mapped_01 = scenarios.map_roles("01", outcome_01["roles"])
        self.assertEqual(mapped_01["sheep-a"], outcome_01["roles"]["sheep_a"])
        self.assertEqual(mapped_01["sheep-b"], outcome_01["roles"]["sheep_b"])

    def test_first_six_catalog_specs_match_required_names(self):
        by_id = {scenario["id"]: scenario for scenario in catalog.SCENARIOS}
        for scenario_id in ("01", "02", "06", "09", "13", "21"):
            scenario = by_id[scenario_id]
            ours = scenarios.SCENARIOS[scenario_id]
            self.assertEqual(set(ours["variants"]), {v["name"] for v in scenario["variants"]})
            for catalog_variant in scenario["variants"]:
                spec = catalog.required_branch_spec(scenario, catalog_variant)
                variant = ours["variants"][catalog_variant["name"]]
                with self.subTest(scenario=scenario_id, variant=catalog_variant["name"]):
                    self.assertEqual(list(variant["required_triggers"]), spec["triggers"])
                    self.assertEqual(list(variant["measured_checks"]), spec["measured"])
                    self.assertEqual(list(variant["visual_checks"]), spec["visual"])

    def test_case_and_checks_artifacts_are_catalog_compatible(self):
        cases = [
            ("01", "crossing", rows_01(), make_outcome("01", ["bar_requested", "sheep_crossed"])),
            (
                "02",
                "full-bag-rejected",
                rows_02_full(),
                make_outcome("02", ["full_bag_rejected", "empty_bag_drop"]),
            ),
            (
                "02",
                "empty-bag-success",
                rows_02_empty(),
                make_outcome("02", ["full_bag_rejected", "empty_bag_drop"]),
            ),
            (
                "06",
                "last-bandage",
                rows_06(),
                make_outcome(
                    "06",
                    ["bandage_target_requested", "bandage_consumed", "heal_applied"],
                    hits=40,
                    final_inventory=[
                        {
                            "role": "last_bandage",
                            "serial": 0x4000010A,
                            "deleted": True,
                            "amount": 1,
                            "parent_role": "world",
                        }
                    ],
                ),
            ),
        ]
        for scenario_id, variant_name, rows, outcome in cases:
            variant = scenarios.resolve(scenario_id, variant_name)
            roles = scenarios.map_roles(scenario_id, outcome["roles"])
            with self.subTest(scenario=scenario_id, variant=variant_name):
                case_doc, checks_doc = scenarios.build_case_and_checks(
                    variant, outcome, rows, roles
                )
                self.assertEqual(case_doc["scenario_id"], scenario_id)
                self.assertEqual(case_doc["variant"], variant_name)
                self.assertIs(case_doc["setup_revision"], 1)
                self.assertTrue(case_doc["setup_verified"])
                self.assertEqual(case_doc["missing_actors"], [])
                for trigger in variant["required_triggers"]:
                    self.assertIn(trigger, case_doc["triggers_fired"])
                for check_id in variant["measured_checks"]:
                    self.assertEqual(checks_doc["checks"][check_id]["status"], "passed")
                    self.assertTrue(checks_doc["checks"][check_id]["evidence"])
                for check_id in variant["visual_checks"]:
                    self.assertEqual(
                        checks_doc["checks"][check_id]["status"], "review_required"
                    )
                with tempfile.TemporaryDirectory() as temp:
                    root = Path(temp)
                    scenarios.write_artifacts(root, variant, outcome, rows, roles)
                    catalog._parse_case_file(root / "case.json")
                    parsed = catalog._parse_checks_file(root / "checks.json")
                    self.assertEqual(
                        parsed["health_bar_count"]["status"]
                        if "health_bar_count" in parsed
                        else "passed",
                        "passed",
                    )

    def test_mutations_fail_the_first_affected_measured_check(self):
        # Case 01: a bar attached to sheep-b must fail bar_target_serial.
        rows = rows_01()
        rows[-1]["state"]["gumps"] = [{"gump_type": "HealthBar", "serial": "sheep-b"}]
        variant = scenarios.resolve("01", "crossing")
        outcome = make_outcome("01", ["bar_requested", "sheep_crossed"])
        roles = scenarios.map_roles("01", outcome["roles"])
        _, checks = scenarios.build_case_and_checks(variant, outcome, rows, roles)
        self.assertEqual(checks["checks"]["health_bar_count"]["status"], "failed")
        self.assertEqual(checks["checks"]["bar_target_serial"]["status"], "failed")

        # Case 02 empty: wrong final parent must fail item_parent_correct.
        rows = rows_02_empty()
        rows[-1]["state"]["items"] = items_state(parent="backpack")
        variant = scenarios.resolve("02", "empty-bag-success")
        outcome = make_outcome("02", ["full_bag_rejected", "empty_bag_drop"])
        roles = scenarios.map_roles("02", outcome["roles"])
        _, checks = scenarios.build_case_and_checks(variant, outcome, rows, roles)
        self.assertEqual(checks["checks"]["item_parent_correct"]["status"], "failed")

        # Case 02 rejected: missing server rejection evidence fails restore check.
        rows = rows_02_full()
        variant = scenarios.resolve("02", "full-bag-rejected")
        outcome = make_outcome("02", [])
        roles = scenarios.map_roles("02", outcome["roles"])
        case_doc, checks = scenarios.build_case_and_checks(variant, outcome, rows, roles)
        self.assertFalse(case_doc["setup_verified"])
        self.assertNotIn("rejection_received", case_doc["triggers_fired"])
        self.assertEqual(
            checks["checks"]["rejected_drop_restores_parent"]["status"], "failed"
        )

        # Case 06: HP update before the target reply must fail delayed heal check.
        rows = rows_06()
        rows[0]["state"]["hits"] = 82
        rows[0]["state"]["player"]["hits"] = 82
        variant = scenarios.resolve("06", "last-bandage")
        outcome = make_outcome(
            "06",
            ["bandage_target_requested", "bandage_consumed", "heal_applied"],
            hits=40,
            final_inventory=[
                {
                    "role": "last_bandage",
                    "serial": 0x4000010A,
                    "deleted": True,
                    "amount": 1,
                    "parent_role": "world",
                }
            ],
        )
        roles = scenarios.map_roles("06", outcome["roles"])
        _, checks = scenarios.build_case_and_checks(variant, outcome, rows, roles)
        self.assertEqual(checks["checks"]["hp_changes_delayed"]["status"], "failed")

    def test_missing_actor_marks_setup_unverified(self):
        variant = scenarios.resolve("01", "crossing")
        outcome = make_outcome("01", ["bar_requested", "sheep_crossed"], missing_actor="sheep_b")
        roles = scenarios.map_roles("01", outcome["roles"])
        case_doc, _ = scenarios.build_case_and_checks(variant, outcome, rows_01(), roles)
        self.assertFalse(case_doc["setup_verified"])
        self.assertIn("sheep_b", case_doc["missing_actors"])

    def test_variant_server_trigger_requirement_is_branch_specific(self):
        self.assertEqual(
            server_setups.required_triggers_for("02", "full-bag-rejected"),
            ("full_bag_rejected",),
        )
        self.assertEqual(
            server_setups.required_triggers_for("02", "empty-bag-success"),
            ("empty_bag_drop",),
        )
        outcome = make_outcome("02", ["full_bag_rejected"])
        self.assertEqual(
            server_setups.validate_outcome(
                outcome, "02", required_triggers=("full_bag_rejected",)
            ),
            [],
        )
        self.assertTrue(
            any("empty_bag_drop" in p for p in server_setups.validate_outcome(outcome, "02"))
        )


class ExtendedScenarioTests(unittest.TestCase):
    def test_new_scripts_use_semantic_targets_and_new_target_kinds_validate(self):
        script_09 = scenarios.build_script(scenarios.resolve("09", "movement-correction"))
        self.assertEqual(script_09["events"][0]["target"]["kind"], "gump")
        script_13 = scenarios.build_script(
            scenarios.resolve("13", "lethal-then-resurrect")
        )
        targets_13 = [
            event.get("target")
            for event in script_13["events"]
            if isinstance(event.get("target"), dict)
        ]
        self.assertTrue(any(t.get("kind") == "gump_button" for t in targets_13))
        script_21 = scenarios.build_script(scenarios.resolve("21", "rising-chest"))
        targets_21 = [
            event.get("target")
            for event in script_21["events"]
            if isinstance(event.get("target"), dict)
        ]
        self.assertTrue(
            any(
                t.get("kind") == "named_point" and t.get("role") == "dig-site"
                for t in targets_21
            )
        )
        self.assertTrue(
            any(
                t.get("kind") == "script_entity" and t.get("role") == "chest"
                for t in targets_21
            )
        )
        bad = {
            "schema": scenarios.SCRIPT_SCHEMA,
            "events": [
                {
                    "at_ms": 1,
                    "op": "click",
                    "target": {"kind": "gump_button", "gump_type": "None"},
                }
            ],
        }
        self.assertTrue(scenarios.validate_script(bad))

    def test_watch_payload_publishes_dig_site_and_chest_without_aliasing(self):
        outcome = outcome_21()
        roles = scenarios.map_roles("21", outcome["roles"])
        payload = scenarios.watch_payload("21", outcome, roles)
        self.assertEqual(payload["roles"], roles)
        self.assertEqual(payload["points"]["dig-site"], {"x": 100, "y": 200, "z": 0})
        self.assertEqual(payload["entities"]["chest"], 1234)
        self.assertNotIn("chest", payload["roles"])
        self.assertEqual(scenarios.watch_payload("01", outcome, {"player": 1}), {"player": 1})

    def test_extended_cases_produce_catalog_compatible_artifacts(self):
        cases = [
            ("09", "movement-correction", rows_09(), outcome_09()),
            ("13", "lethal-then-resurrect", rows_13(), outcome_13()),
            ("21", "rising-chest", rows_21(), outcome_21()),
        ]
        for scenario_id, variant_name, rows, outcome in cases:
            variant = scenarios.resolve(scenario_id, variant_name)
            roles = scenarios.map_roles(scenario_id, outcome["roles"])
            with self.subTest(scenario=scenario_id, variant=variant_name):
                case_doc, checks_doc = scenarios.build_case_and_checks(
                    variant, outcome, rows, roles
                )
                self.assertTrue(case_doc["setup_verified"], case_doc["setup_problems"])
                self.assertEqual(case_doc["missing_actors"], [])
                for trigger in variant["required_triggers"]:
                    self.assertIn(trigger, case_doc["triggers_fired"])
                for check_id in variant["measured_checks"]:
                    self.assertEqual(
                        checks_doc["checks"][check_id]["status"],
                        "passed",
                        (check_id, checks_doc["checks"][check_id]),
                    )
                    self.assertTrue(checks_doc["checks"][check_id]["evidence"])
                for check_id in variant["visual_checks"]:
                    self.assertEqual(
                        checks_doc["checks"][check_id]["status"], "review_required"
                    )
                with tempfile.TemporaryDirectory() as temp:
                    root = Path(temp)
                    scenarios.write_artifacts(root, variant, outcome, rows, roles)
                    catalog._parse_case_file(root / "case.json")
                    catalog._parse_checks_file(root / "checks.json")

    def test_extended_mutations_fail_the_first_affected_check(self):
        # 09: a mismatched final client position must fail final_tile.
        rows = rows_09()
        rows[-1]["state"]["x"] = 3999
        rows[-1]["state"]["player"]["x"] = 3999
        outcome = outcome_09()
        roles = scenarios.map_roles("09", outcome["roles"])
        _, checks = scenarios.build_case_and_checks(
            scenarios.resolve("09", "movement-correction"), outcome, rows, roles
        )
        self.assertEqual(checks["checks"]["final_tile"]["status"], "failed")
        # 09: dropping the recovery walk fails recovery_walk_requests/walk_order.
        rows = rows_09()
        rows[3]["actions"] = []
        _, checks = scenarios.build_case_and_checks(
            scenarios.resolve("09", "movement-correction"), outcome, rows, roles
        )
        self.assertEqual(checks["checks"]["recovery_walk_requests"]["status"], "failed")
        self.assertEqual(checks["checks"]["walk_order"]["status"], "failed")
        # 09: a missing pointer-up stops movement_stopped.
        rows = rows_09()
        rows[4]["events"] = []
        case_doc, _ = scenarios.build_case_and_checks(
            scenarios.resolve("09", "movement-correction"), outcome, rows, roles
        )
        self.assertNotIn("movement_stopped", case_doc["triggers_fired"])

        # 13: missing the resurrection gump reply fails the gump-reply check.
        rows = rows_13()
        rows[5]["actions"] = []
        outcome = outcome_13()
        roles = scenarios.map_roles("13", outcome["roles"])
        case_doc, checks = scenarios.build_case_and_checks(
            scenarios.resolve("13", "lethal-then-resurrect"), outcome, rows, roles
        )
        self.assertEqual(
            checks["checks"]["resurrection_gump_reply"]["status"], "failed"
        )
        self.assertNotIn("resurrection_accepted", case_doc["triggers_fired"])
        # 13: wrong final body graphic fails body_graphic_restored.
        rows = rows_13()
        rows[-1]["state"]["player"]["graphic"] = 402
        _, checks = scenarios.build_case_and_checks(
            scenarios.resolve("13", "lethal-then-resurrect"), outcome, rows, roles
        )
        self.assertEqual(
            checks["checks"]["body_graphic_restored"]["status"], "failed"
        )

        # 21: off-target dig coordinates fail target_coordinates.
        rows = rows_21()
        rows[2]["actions"][0]["x"] = 101
        outcome = outcome_21()
        roles = scenarios.map_roles("21", outcome["roles"])
        case_doc, checks = scenarios.build_case_and_checks(
            scenarios.resolve("21", "rising-chest"), outcome, rows, roles
        )
        self.assertEqual(checks["checks"]["target_coordinates"]["status"], "failed")
        self.assertNotIn("digging_started", case_doc["triggers_fired"])
        # 21: a second chest serial / missing z change fails identity sampling.
        rows = rows_21()
        rows[3]["state"]["items"][-1]["z"] = 0
        _, checks = scenarios.build_case_and_checks(
            scenarios.resolve("21", "rising-chest"), outcome, rows, roles
        )
        self.assertEqual(
            checks["checks"]["chest_z_identity_samples"]["status"], "failed"
        )
        # 21: clicking a different chest alias fails final_use_serial.
        rows = rows_21()
        rows[4]["actions"][0]["entity"] = "serial-deadbeef"
        _, checks = scenarios.build_case_and_checks(
            scenarios.resolve("21", "rising-chest"), outcome, rows, roles
        )
        self.assertEqual(checks["checks"]["final_use_serial"]["status"], "failed")


if __name__ == "__main__":
    unittest.main()
