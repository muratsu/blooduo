"""Server setup definitions, launcher helpers and live loopback selftests."""

import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import support  # noqa: F401  (sets up tools/blooduo/differential on sys.path)
import modernuo
import server_setups


def make_outcome(setup_id):
    definition = server_setups.definition(setup_id)
    roles = {"player": 1, "backpack": 0x40000001}
    actors = []
    for index, role in enumerate(definition["required_actors"], start=2):
        roles[role] = index
        actors.append(
            {
                "role": role,
                "serial": index,
                "type": "FakeActor",
                "name": role,
                "body": 1,
                "hue": 0,
                "facet": "Trammel",
                "location": {"x": 3500, "y": 2570, "z": 14},
                "hits": 10,
                "max_hits": 10,
                "alive": True,
                "frozen": True,
            }
        )
    inventory = []
    for index, role in enumerate(definition["required_inventory"], start=100):
        roles[role] = 0x40000000 + index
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
    triggers = [
        {"name": name, "at": "2026-01-01T00:00:00Z", "step": i + 1, "details": {}}
        for i, name in enumerate(definition["required_triggers"])
    ]
    return {
        "schema": server_setups.SETUP_SCHEMA,
        "setup_id": setup_id,
        "setup_revision": definition["revision"],
        "server_pin": server_setups.SERVER_PIN,
        "status": "ready",
        "blocked_reason": None,
        "blocked_detail": None,
        "expected_triggers": list(definition["required_triggers"]),
        "required_actors": list(definition["required_actors"]),
        "world_baseline": {"initial_mobiles": 0, "initial_items": 3},
        "player": {
            "serial": 1,
            "name": "Test Pilot",
            "account": "LocalPilot",
            "mobile_access_level": "Player",
            "account_access_level": "Player",
            "facet": "Trammel",
            "map": 1,
            "location": {"x": 3500, "y": 2570, "z": 14},
            "direction": "South",
            "body": 400,
            "hue": 0x83EA,
            "hits": 100,
            "max_hits": 100,
            "str": 100,
            "dex": 100,
            "int": 25,
            "skills": {"Healing": 0.0, "Anatomy": 0.0},
        },
        "roles": roles,
        "actors": actors,
        "inventory": inventory,
        "checks": {name: True for name in server_setups.COMMON_CHECKS},
        "triggers_fired": triggers,
        "final_state": {"player": {"serial": 1, "access_level": "Player", "alive": True}},
    }


class DefinitionTests(unittest.TestCase):
    def test_first_six_are_defined_in_plan_order(self):
        self.assertEqual(
            server_setups.ORDER,
            (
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
            ),
        )
        for order, setup_id in enumerate(server_setups.ORDER, start=1):
            definition = server_setups.definition(setup_id)
            self.assertEqual(definition["id"], setup_id)
            self.assertEqual(definition["order"], order)
            self.assertEqual(definition["revision"], server_setups.SETUP_REVISION)
            self.assertTrue(definition["name"])
            self.assertTrue(definition["required_triggers"])
            self.assertTrue(definition["note"])
        self.assertEqual(
            server_setups.definition("01")["required_actors"], ("sheep_a", "sheep_b")
        )
        self.assertEqual(
            server_setups.definition("02")["required_inventory"],
            ("full_bag", "empty_bag", "unstackable_item"),
        )
        self.assertEqual(
            server_setups.definition("06")["required_triggers"],
            ("bandage_target_requested", "bandage_consumed", "heal_applied"),
        )
        self.assertEqual(
            server_setups.definition("09")["required_triggers"],
            ("first_walk", "movement_rejected"),
        )
        self.assertEqual(
            server_setups.definition("13")["required_actors"], ("attacker", "healer")
        )
        self.assertEqual(
            server_setups.definition("21")["required_triggers"],
            ("dig_target_requested", "chest_risen"),
        )

    def test_unknown_definition_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unknown differential setup"):
            server_setups.definition("99")
        with self.assertRaisesRegex(ValueError, "Unknown differential setup"):
            server_setups.definition("../../etc/passwd")

    def test_setup_paths_live_inside_case_directory(self):
        paths = server_setups.setup_paths("/tmp/example")
        self.assertEqual(paths["outcome"], Path("/tmp/example/setup.json"))
        self.assertEqual(
            paths["manifest_fragment"], Path("/tmp/example/setup-manifest.json")
        )

    def test_csharp_template_matches_python_contract(self):
        source = modernuo.LAB_SOURCE.read_text()
        self.assertIn(f'public const string Revision = "{server_setups.SETUP_REVISION}";', source)
        self.assertIn(f'public const string Schema = "{server_setups.SETUP_SCHEMA}";', source)
        self.assertIn(f'public const string ServerPin = "{server_setups.SERVER_PIN}";', source)
        for setup_id in server_setups.ORDER:
            self.assertIn(f'"{setup_id}"', source)
            for trigger in server_setups.definition(setup_id)["required_triggers"]:
                self.assertIn(f'"{trigger}"', source)
        self.assertNotIn("AccessLevel.Owner", source)
        self.assertNotIn("AccessLevel.Administrator", source)
        self.assertIn("AccessLevel.Player", source)


class OutcomeValidationTests(unittest.TestCase):
    def test_valid_outcomes_pass_for_all_six(self):
        for setup_id in server_setups.ORDER:
            with self.subTest(setup_id=setup_id):
                outcome = make_outcome(setup_id)
                self.assertEqual(server_setups.validate_outcome(outcome, setup_id), [])
                self.assertIs(server_setups.verify_outcome(outcome, setup_id), outcome)

    def test_blocked_outcome_is_rejected_with_reason(self):
        outcome = make_outcome("01")
        outcome["status"] = "blocked"
        outcome["blocked_reason"] = "missing_actor"
        outcome["blocked_detail"] = "Required actor(s) missing: sheep_b"
        problems = server_setups.validate_outcome(outcome, "01")
        self.assertTrue(any("blocked" in p and "missing_actor" in p for p in problems))

    def test_missing_actor_blocks(self):
        outcome = make_outcome("13")
        outcome["actors"] = [a for a in outcome["actors"] if a["role"] != "healer"]
        problems = server_setups.validate_outcome(outcome, "13")
        self.assertTrue(any("healer" in p for p in problems))

    def test_missing_or_stale_trigger_blocks(self):
        outcome = make_outcome("02")
        outcome["triggers_fired"] = [
            t for t in outcome["triggers_fired"] if t["name"] != "empty_bag_drop"
        ]
        problems = server_setups.validate_outcome(outcome, "02")
        self.assertTrue(any("empty_bag_drop" in p for p in problems))
        self.assertEqual(
            server_setups.validate_outcome(outcome, "02", require_triggers=False), []
        )

    def test_duplicate_trigger_is_rejected(self):
        outcome = make_outcome("06")
        outcome["triggers_fired"].append(copy.deepcopy(outcome["triggers_fired"][0]))
        problems = server_setups.validate_outcome(outcome, "06")
        self.assertTrue(any("duplicate" in p for p in problems))

    def test_trigger_without_details_is_rejected(self):
        outcome = make_outcome("01")
        outcome["triggers_fired"][0]["details"] = None
        problems = server_setups.validate_outcome(outcome, "01")
        self.assertTrue(any("details" in p for p in problems))

    def test_privileged_player_permissions_are_rejected(self):
        for field in ("mobile_access_level", "account_access_level"):
            with self.subTest(field=field):
                outcome = make_outcome("06")
                outcome["player"][field] = "GameMaster"
                problems = server_setups.validate_outcome(outcome, "06")
                self.assertTrue(any("Player" in p for p in problems))
        outcome = make_outcome("06")
        outcome["final_state"]["player"]["access_level"] = "Administrator"
        problems = server_setups.validate_outcome(outcome, "06")
        self.assertTrue(any("final access level" in p for p in problems))

    def test_revision_schema_and_pin_must_match(self):
        for key, value, needle in (
            ("schema", "other", "schema"),
            ("setup_revision", "999", "revision"),
            ("server_pin", "deadbeef", "pin"),
            ("setup_id", "02", "setup_id"),
        ):
            with self.subTest(key=key):
                outcome = make_outcome("01")
                outcome[key] = value
                problems = server_setups.validate_outcome(outcome, "01")
                self.assertTrue(any(needle in p for p in problems))

    def test_inventory_and_role_serials_must_resolve(self):
        outcome = make_outcome("02")
        outcome["inventory"] = [
            i for i in outcome["inventory"] if i["role"] != "full_bag"
        ]
        problems = server_setups.validate_outcome(outcome, "02")
        self.assertTrue(any("full_bag" in p for p in problems))

        outcome = make_outcome("02")
        outcome["roles"].pop("unstackable_item")
        problems = server_setups.validate_outcome(outcome, "02")
        self.assertTrue(any("unstackable_item" in p for p in problems))

        outcome = make_outcome("01")
        outcome["actors"][0]["serial"] = 99
        problems = server_setups.validate_outcome(outcome, "01")
        self.assertTrue(any("disagrees" in p for p in problems))

    def test_failed_or_missing_checks_block(self):
        outcome = make_outcome("21")
        outcome["checks"]["world_was_clean"] = False
        problems = server_setups.validate_outcome(outcome, "21")
        self.assertTrue(any("world_was_clean" in p for p in problems))

        outcome = make_outcome("21")
        outcome["checks"].pop("player_permissions_player")
        problems = server_setups.validate_outcome(outcome, "21")
        self.assertTrue(any("player_permissions_player" in p for p in problems))

    def test_malformed_missing_and_null_outcomes_block(self):
        for outcome in (None, [], {}, make_outcome("01") | {"player": None}):
            with self.subTest(outcome=type(outcome).__name__):
                self.assertTrue(server_setups.validate_outcome(outcome, "01"))
        self.assertTrue(
            server_setups.validate_outcome(make_outcome("01"), "unknown")
        )


class LauncherHelperTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_install_lab_source_is_managed_and_idempotent(self):
        server = self.root / "ModernUO"
        server.mkdir()
        self.assertTrue(modernuo.install_lab_source(server=server))
        target = server / modernuo.LAB_TARGET
        self.assertEqual(target.read_bytes(), modernuo.LAB_SOURCE.read_bytes())
        self.assertFalse(modernuo.install_lab_source(server=server))
        target.write_text("// stale\n")
        self.assertTrue(modernuo.install_lab_source(server=server))
        self.assertEqual(target.read_bytes(), modernuo.LAB_SOURCE.read_bytes())
        with self.assertRaisesRegex(RuntimeError, "Missing lab server source"):
            modernuo.install_lab_source(
                server=server, source=self.root / "missing.cs"
            )

    def test_reset_world_removes_only_private_save_directory(self):
        dist = self.root / "Distribution"
        config = dist / "Configuration/modernuo.json"
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps({"settings": {"world.savePath": "Saves"}}))
        saves = dist / "Saves"
        saves.mkdir()
        (saves / "world.bin").write_bytes(b"stale world")
        (saves / "nested").mkdir()
        (saves / "nested/file").write_bytes(b"x")
        capture = self.root / "captures/case/manifest.json"
        capture.parent.mkdir(parents=True)
        capture.write_text("{}")
        with (
            patch.object(modernuo, "DIST", dist),
            patch.object(modernuo, "CONFIG", config),
        ):
            removed = modernuo.reset_world()
            self.assertEqual(removed, saves.resolve())
            self.assertFalse(saves.exists())
            self.assertTrue(capture.is_file())
            self.assertEqual(modernuo.clean_world_path(), saves.resolve())
            # Resetting again is a no-op.
            modernuo.reset_world()

    def test_reset_world_refuses_escape_from_distribution(self):
        dist = self.root / "Distribution"
        config = dist / "Configuration/modernuo.json"
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps({"settings": {"world.savePath": "../captures"}}))
        with (
            patch.object(modernuo, "DIST", dist),
            patch.object(modernuo, "CONFIG", config),
        ):
            with self.assertRaisesRegex(RuntimeError, "outside Distribution"):
                modernuo.reset_world()

    def test_environment_strips_stale_lab_selector_and_adds_outcome(self):
        stale = {
            "BLOODUO_LAB_SETUP": "old",
            "BLOODUO_LAB_OUTCOME": "old.json",
            "BLOODUO_LAB_SELFTEST": "1",
        }
        with patch.dict(os.environ, stale):
            without = modernuo.environment()
            for key in stale:
                self.assertNotIn(key, without)
            with_setup = modernuo.environment(
                "01", self.root / "outcome.json", {"BLOODUO_LAB_MISSING_ACTOR": "sheep_b"}
            )
            self.assertEqual(with_setup["BLOODUO_LAB_SETUP"], "01")
            self.assertEqual(
                with_setup["BLOODUO_LAB_OUTCOME"], str(self.root / "outcome.json")
            )
            self.assertEqual(with_setup["BLOODUO_LAB_MISSING_ACTOR"], "sheep_b")
            self.assertNotIn("BLOODUO_LAB_SELFTEST", with_setup)

    def _config(self, data):
        dist = self.root / "Distribution"
        config = dist / "Configuration/modernuo.json"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(
            json.dumps(
                {
                    "dataDirectories": [str(data)],
                    "listeners": [f"127.0.0.1:{modernuo.PORT}"],
                    "settings": {
                        "pingServer.enabled": "false",
                        "serverListing.address": "127.0.0.1",
                    },
                }
            )
        )
        return dist, config

    def _running_patches(self, dist, config, data):
        class Probe:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def bind(self, address):
                return None

        class Proc:
            def poll(self):
                return None

        return (
            patch.object(modernuo, "HOME", self.root),
            patch.object(modernuo, "DIST", dist),
            patch.object(modernuo, "CONFIG", config),
            patch.object(modernuo, "ensure_ready", lambda data: None),
            patch.object(modernuo, "reset_world", lambda: dist / "Saves"),
            patch.object(modernuo, "_wait_for_listener", lambda proc, master, log: None),
            patch.object(modernuo, "_stop_process", lambda proc: None),
            patch.object(modernuo.subprocess, "Popen", lambda *a, **k: Proc()),
            patch.object(modernuo.socket, "socket", lambda *a, **k: Probe()),
        )

    def test_running_blocks_when_setup_outcome_is_missing(self):
        data = self.root / "data"
        dist, config = self._config(data)
        outcome = self.root / "case/setup.json"
        patches = self._running_patches(dist, config, data)
        with patches[0], patches[1], patches[2], patches[3], patches[4], patches[5], patches[6], patches[7], patches[8]:
            with self.assertRaisesRegex(modernuo.SetupBlocked, "was not applied"):
                with modernuo.running(data, "01", outcome):
                    pass
        self.assertFalse(outcome.exists())

    def test_running_writes_and_validates_outcome_and_triggers(self):
        data = self.root / "data"
        dist, config = self._config(data)
        outcome_path = self.root / "case/setup.json"
        patches = self._running_patches(dist, config, data)
        with patches[0], patches[1], patches[2], patches[3], patches[4], patches[5], patches[6], patches[7], patches[8]:
            with modernuo.running(data, "02", outcome_path) as proc:
                self.assertIsNotNone(proc)
                outcome_path.write_text(json.dumps(make_outcome("02")))
            self.assertTrue(outcome_path.is_file())
            # Missing required trigger is blocked on exit.
            partial = make_outcome("02")
            partial["triggers_fired"] = partial["triggers_fired"][:1]
            with self.assertRaisesRegex(modernuo.SetupBlocked, "empty_bag_drop"):
                with modernuo.running(data, "02", outcome_path):
                    outcome_path.write_text(json.dumps(partial))
            # Blocked outcome replaces the inner client failure with a clear reason.
            blocked = make_outcome("02")
            blocked["status"] = "blocked"
            blocked["blocked_reason"] = "missing_actor"
            with self.assertRaisesRegex(modernuo.SetupBlocked, "missing_actor") as caught:
                with modernuo.running(data, "02", outcome_path):
                    outcome_path.write_text(json.dumps(blocked))
                    raise RuntimeError("classic failed")
            self.assertIsInstance(caught.exception.__cause__, RuntimeError)

    def test_running_rejects_unknown_setup_before_launch(self):
        data = self.root / "data"
        with self.assertRaisesRegex(modernuo.SetupBlocked, "Unknown differential setup"):
            with modernuo.running(data, "99", self.root / "outcome.json"):
                pass


@unittest.skipUnless(
    os.environ.get("BLOODUO_DIFFERENTIAL_LIVE") == "1",
    "set BLOODUO_DIFFERENTIAL_LIVE=1 to run private loopback ModernUO tests",
)
class LiveSetupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = (
            Path(
                os.environ.get(
                    "BLOODUO_DATA_DIR", Path.home() / "Downloads/Ultima Online Classic"
                )
            )
            .expanduser()
            .resolve()
        )
        if not (cls.data / "tiledata.mul").is_file():
            raise unittest.SkipTest("local Ultima Online assets not found")
        if not modernuo.SERVER.exists():
            raise unittest.SkipTest("ModernUO private checkout not prepared")
        modernuo.setup(cls.data)

    def _outcome_dir(self):
        temp = tempfile.TemporaryDirectory(dir=modernuo.HOME)
        self.addCleanup(temp.cleanup)
        return Path(temp.name)

    def test_each_setup_stages_twice_from_a_clean_world(self):
        folder = self._outcome_dir()
        for setup_id in server_setups.ORDER:
            with self.subTest(setup_id=setup_id):
                first = modernuo.run_selftest(
                    self.data, setup_id, folder / f"{setup_id}-a.json"
                )
                second = modernuo.run_selftest(
                    self.data, setup_id, folder / f"{setup_id}-b.json"
                )
                for outcome in (first, second):
                    self.assertEqual(outcome["status"], "ready", outcome.get("blocked_detail"))
                    self.assertEqual(
                        server_setups.validate_outcome(
                            outcome, setup_id, require_triggers=False
                        ),
                        [],
                    )
                    self.assertEqual(outcome["world_baseline"]["initial_mobiles"], 0)
                    self.assertLessEqual(outcome["world_baseline"]["initial_items"], 3)
                stable = (
                    "setup_id",
                    "setup_revision",
                    "status",
                    "expected_triggers",
                    "player",
                    "roles",
                    "actors",
                    "inventory",
                    "checks",
                    "case",
                    "required_actors",
                    "world_baseline",
                )
                for key in stable:
                    self.assertEqual(first[key], second[key], f"{setup_id}:{key}")
                # No leftovers from the first world leak into the second world's serials.
                self.assertEqual(first["world_baseline"]["items"], second["world_baseline"]["items"])

    def test_missing_actor_blocks_setup(self):
        folder = self._outcome_dir()
        outcome = modernuo.run_selftest(
            self.data,
            "13",
            folder / "blocked.json",
            extra_env={"BLOODUO_LAB_MISSING_ACTOR": "healer"},
        )
        self.assertEqual(outcome["status"], "blocked")
        self.assertEqual(outcome["blocked_reason"], "missing_actor")
        self.assertIn("healer", outcome["blocked_detail"])
        self.assertTrue(server_setups.validate_outcome(outcome, "13"))


if __name__ == "__main__":
    unittest.main()
