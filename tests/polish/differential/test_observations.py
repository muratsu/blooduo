"""Comparable-observation schema, roles, required fields and mutations."""

import copy
import unittest

import support  # noqa: F401
import lab
import observations
from visual import annotate_visual_rows


def blood_observation():
    return {
        "screen": "in-game",
        "width": 640,
        "height": 480,
        "pointer_x": 101,
        "pointer_y": 202,
        "map": 1,
        "player": {
            "serial": 1,
            "graphic": 400,
            "hue": 1002,
            "hits": 72,
            "max_hits": 72,
            "dead": False,
            "direction": 0,
            "x": 1000,
            "y": 1001,
            "z": 0,
        },
        "entities": [
            {
                "serial": 1,
                "mobile": True,
                "graphic": 400,
                "hue": 1002,
                "hits": 72,
                "max_hits": 72,
                "dead": False,
                "x": 1000,
                "y": 1001,
                "z": 0,
                "direction": 0,
                "destroyed": False,
            },
            {
                "serial": 0x100,
                "mobile": True,
                "graphic": 0xD0,
                "hue": 0x0800,
                "hits": 20,
                "max_hits": 40,
                "dead": False,
                "x": 1002,
                "y": 1001,
                "z": 0,
                "direction": 2,
                "destroyed": False,
            },
            {
                "serial": 0x200,
                "mobile": False,
                "graphic": 0x0E75,
                "hue": 0,
                "amount": 1,
                "container": 0x100,
                "layer": 1,
                "x": 1002,
                "y": 1001,
                "z": 0,
                "destroyed": False,
            },
            {
                "serial": 0x201,
                "mobile": False,
                "graphic": 0x0E75,
                "hue": 0,
                "amount": 1,
                "container": 0x100,
                "layer": 1,
                "x": 1002,
                "y": 1001,
                "z": 0,
                "destroyed": True,
            },
        ],
        "nodes": [
            {
                "role": "window",
                "kind": "Gump",
                "visible": True,
                "gump_type": "HealthBar",
                "serial": 0x100,
                "local": 0x100,
                "server": False,
                "x": 10,
                "y": 20,
                "w": 100,
                "h": 20,
                "key": "gump.256.256",
            },
            {
                "role": "window",
                "kind": "Gump",
                "visible": True,
                "gump_type": "None",
                "serial": 0x300,
                "local": 0x44,
                "server": True,
                "x": 30,
                "y": 40,
                "w": 200,
                "h": 100,
                "key": "gump.768.68",
            },
            {
                "role": "window",
                "kind": "Gump",
                "visible": True,
                "gump_type": "None",
                "serial": 0,
                "local": 0,
                "server": False,
                "x": 0,
                "y": 0,
                "w": 640,
                "h": 20,
                "key": "topbar",
            },
        ],
        "targeting": True,
        "target_cursor": 77,
        "selected_target": 0x100,
        "last_target": 0x100,
        "held_item": {
            "serial": 0x200,
            "graphic": 0x0E75,
            "hue": 0,
            "amount": 1,
            "container": 0x100,
            "layer": 1,
            "x": 1002,
            "y": 1001,
            "z": 0,
        },
    }


ROLES = {"player": 1, "sheep-a": 0x100, "bandage": 0x200, "bag-gump": 0x300}


class ComparableObservationTests(unittest.TestCase):
    def test_blood_schema_roles_nested_references_and_required_fields(self):
        resolver = observations.RoleResolver(observations.normalize_roles(ROLES))
        state = observations.state_from_blood(blood_observation(), resolver)
        self.assertEqual(state["schema"], 2)
        self.assertEqual(state["view"]["pointer_x"], 101)
        self.assertEqual(state["view"]["pointer_y"], 202)
        self.assertEqual([m["role"] for m in state["mobiles"]], ["player", "sheep-a"])
        sheep = state["mobiles"][1]
        self.assertEqual((sheep["graphic"], sheep["hue"], sheep["hits"], sheep["max_hits"]), (0xD0, 0x800, 20, 40))
        self.assertEqual(sheep["direction"], 2)
        self.assertEqual(len(state["items"]), 1)  # destroyed item omitted
        item = state["items"][0]
        self.assertEqual((item["role"], item["parent"], item["layer"]), ("bandage", "sheep-a", 1))
        self.assertEqual([g["serial"] for g in state["gumps"]], ["bag-gump", "sheep-a"])
        health = next(g for g in state["gumps"] if g["serial"] == "sheep-a")
        self.assertEqual(health["gump_type"], "HealthBar")
        self.assertEqual(state["target"], {"active": True, "cursor": 77, "selected": "sheep-a", "last_target": "sheep-a"})
        self.assertEqual(state["held_item"]["role"], "bandage")
        self.assertEqual(state["held_item"]["container"], "sheep-a")
        row = {"state": state, "actions": []}
        self.assertEqual(observations.validate_row_fields(row, observations.DEFAULT_REQUIRED_FIELDS), [])

    def test_unknown_serial_alias_is_consistent_with_roles(self):
        resolver = observations.RoleResolver({"player": 1}, player_serial=1)
        self.assertEqual(resolver.alias(0x1234), "serial-00001234")
        self.assertEqual(resolver.alias(1), "player")
        self.assertEqual(resolver.alias(0), None)
        self.assertEqual(resolver.alias(0xFFFFFFFF), None)

    def test_gump_reply_action_is_semantic_and_uses_role_identity(self):
        resolver = observations.RoleResolver(ROLES)
        row = {"kind": "outgoing", "op": "gump_reply", "packet_id": 0xB1, "v1": 0x44, "v2": 0x300, "v3": 7}
        action = observations.canonical_action(
            row,
            resolver.alias,
            lambda r: self.fail("legacy normalizer should not receive gump_reply"),
        )
        self.assertEqual(action, {"action": "gump_reply", "gump": "bag-gump", "button": 7})

        # Fall back to the local serial when the server serial is absent.
        row = {"kind": "outgoing", "op": "gump_reply", "packet_id": 0xB1, "v1": 0x300, "v2": 0, "v3": 1}
        action = observations.canonical_action(row, resolver.alias, lambda r: self.fail("unexpected"))
        self.assertEqual(action["gump"], "bag-gump")

    def test_missing_required_field_blocks_first_affected_checkpoint(self):
        resolver = observations.RoleResolver(ROLES)
        state = observations.state_from_blood(blood_observation(), resolver)
        expected = [
            {"index": i, "delta": 16, "steps": [1], "events": [], "image": True, "active": True,
             "actions": [], "state": copy.deepcopy(state)}
            for i in range(3)
        ]
        actual = copy.deepcopy(expected)
        del actual[1]["state"]["mobiles"][1]["hits"]
        diffs = lab.compare_frames(
            expected,
            actual,
            reference=True,
            required_fields=("state.mobiles[].hits", "state.items[].parent", "actions"),
        )
        self.assertEqual(diffs[0]["index"], 1)
        self.assertEqual(diffs[0]["field"], "mobiles[].hits")
        self.assertEqual(diffs[0]["reason"], "missing_required_field")
        self.assertTrue(diffs[0]["blocked"])

        # A required field missing from the reference also blocks.
        expected2 = copy.deepcopy(expected)
        del expected2[2]["state"]["items"][0]["parent"]
        diffs2 = lab.compare_frames(
            expected2,
            expected,
            reference=True,
            required_fields=("state.items[].parent",),
        )
        self.assertEqual(diffs2[0]["index"], 2)
        self.assertEqual(diffs2[0]["field"], "items[].parent")
        self.assertTrue(diffs2[0]["blocked"])

    def test_scenario_checks_make_required_fields_explicit(self):
        resolver = observations.RoleResolver(ROLES)
        state = observations.state_from_blood(blood_observation(), resolver)
        rows = [
            {"index": i, "delta": 16, "steps": [1], "events": [], "image": True, "active": True,
             "actions": [], "state": copy.deepcopy(state)}
            for i in range(2)
        ]
        actual = copy.deepcopy(rows)
        del actual[1]["state"]["target"]["selected"]
        checks = [
            {"id": "target-check", "checkpoints": [1], "required_fields": ["state.target.selected"]}
        ]
        diffs = lab.compare_frames(rows, actual, reference=True, checks=checks)
        self.assertEqual(diffs[0]["index"], 1)
        self.assertEqual(diffs[0]["field"], "target.selected")
        self.assertEqual(diffs[0]["reason"], "missing_required_field")
        # Check only applies to checkpoint 1, so checkpoint 0 passes.
        self.assertTrue(all(d["index"] == 1 for d in diffs))

    def test_mutations_identify_first_affected_checkpoint(self):
        resolver = observations.RoleResolver(ROLES)
        state = observations.state_from_blood(blood_observation(), resolver)
        rows = []
        for i in range(4):
            row_state = copy.deepcopy(state)
            row = {
                "index": i,
                "delta": 16,
                "steps": [1],
                "events": [],
                "image": True,
                "active": True,
                "actions": [],
                "state": row_state,
                "triggers": [],
                "trigger_evidence": [],
            }
            if i == 1:
                row["actions"] = [
                    {"action": "double_click", "entity": "bandage"},
                    {
                        "action": "target_object",
                        "cursor_id": 77,
                        "target_type": 0,
                        "entity": "sheep-a",
                        "x": 1002,
                        "y": 1001,
                        "z": 0,
                        "graphic": 0xD0,
                    },
                ]
            if i >= 2:
                row_state["items"][0]["parent"] = "player"
            rows.append(row)
        required = (
            "state.mobiles[].hits",
            "state.items[].parent",
            "state.items[].layer",
            "state.target.selected",
            "actions",
        )

        # Wrong recipient / action target.
        actual = copy.deepcopy(rows)
        actual[1]["actions"][1]["entity"] = "player"
        diffs = lab.compare_frames(rows, actual, reference=True, required_fields=required)
        self.assertEqual(diffs[0]["index"], 1)
        self.assertEqual(diffs[0]["field"], "actions")

        # Duplicate action preserved (not deduplicated).
        actual = copy.deepcopy(rows)
        actual[1]["actions"].append(copy.deepcopy(actual[1]["actions"][0]))
        diffs = lab.compare_frames(rows, actual, reference=True, required_fields=required)
        self.assertEqual(diffs[0]["index"], 1)
        self.assertEqual(diffs[0]["field"], "actions")
        self.assertEqual(len(diffs[0]["actual"]), 3)

        # Wrong item parent.
        actual = copy.deepcopy(rows)
        actual[2]["state"]["items"][0]["parent"] = "sheep-a"
        diffs = lab.compare_frames(rows, actual, reference=True, required_fields=required)
        self.assertEqual(diffs[0]["index"], 2)
        self.assertEqual(diffs[0]["field"], "items")

        # Missing required field.
        actual = copy.deepcopy(rows)
        del actual[3]["state"]["items"][0]["layer"]
        diffs = lab.compare_frames(rows, actual, reference=True, required_fields=required)
        self.assertEqual(diffs[0]["index"], 3)
        self.assertEqual(diffs[0]["field"], "items[].layer")
        self.assertEqual(diffs[0]["reason"], "missing_required_field")
        self.assertTrue(diffs[0]["blocked"])

    def test_legacy_rows_still_readable_and_mixed_manifest_detected(self):
        legacy = [
            {"index": i, "state": {"serial": 1}, "actions": [], "triggers": []}
            for i in range(2)
        ]
        self.assertEqual(observations.observation_format(legacy), observations.LEGACY_FORMAT)
        self.assertEqual(
            observations.check_manifest_observation_compatibility({}, legacy),
            observations.LEGACY_FORMAT,
        )
        with self.assertRaisesRegex(ValueError, "version 2"):
            observations.check_manifest_observation_compatibility(
                {"observations": {"version": 2}}, legacy
            )
        resolver = observations.RoleResolver(ROLES)
        state = observations.state_from_blood(blood_observation(), resolver)
        current = [
            {"index": i, "state": copy.deepcopy(state), "actions": [], "triggers": []}
            for i in range(2)
        ]
        self.assertEqual(observations.observation_format(current), observations.OBSERVATION_FORMAT)
        self.assertEqual(
            observations.check_manifest_observation_compatibility(
                {"observations": {"version": 2}}, current
            ),
            observations.OBSERVATION_FORMAT,
        )


if __name__ == "__main__":
    unittest.main()
