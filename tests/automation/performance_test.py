"""Unit tests for the native performance regression scenario matrix."""

import copy
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools/blooduo"
sys.path.insert(0, str(TOOLS))

import performance
from scenario_validation import read_scenario


SUITE = ROOT / "tests/automation/performance/scenarios.json"


class PerformanceSuite(unittest.TestCase):
    def load(self):
        return json.loads(SUITE.read_text())

    def write_temp(self, data):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "scenarios.json"
        if isinstance(data, str):
            path.write_text(data)
        else:
            path.write_text(json.dumps(data))
        return path

    def test_suite_defines_all_documented_scenarios(self):
        spec = performance.validate_suite(SUITE)
        self.assertEqual(
            [item["id"] for item in spec["scenarios"]],
            list(performance.REQUIRED_SCENARIOS),
        )
        for item in spec["scenarios"]:
            with self.subTest(scenario=item["id"]):
                self.assertTrue(item["title"])
                self.assertTrue(item["description"])
                self.assertTrue(item["phases"])
                self.assertTrue(item["checks"])
                self.assertTrue(item["thresholds"])
                self.assertTrue(item["headless"]["enabled"])
                self.assertTrue(item["headless"]["steps"])
                self.native = item["native"]
                self.assertTrue(item["native"]["window"])
                self.assertIn("{perf_json}", item["native"]["command"])
                self.assertIn("{data_dir}", item["native"]["command"])
                self.assertIn("--window", item["native"]["command"])
                self.assertIn("--data-dir", item["native"]["command"])
                for name in item["automation_scenarios"]:
                    self.assertTrue((ROOT / "tests/automation" / name).is_file(), name)
        overlays = {item["id"]: item["native"]["overlay"] for item in spec["scenarios"]}
        self.assertTrue(any(overlays.values()))
        self.assertFalse(all(overlays.values()))
        idle = performance.scenario("idle_8h")
        self.assertEqual(idle["duration"]["warmup_sec"], 3600)
        self.assertEqual(idle["duration"]["run_sec"], 28800)
        self.assertEqual(idle["duration"]["ci_run_sec"], 0)
        self.assertTrue(
            any("teleport" in phase for phase in performance.scenario("britain_teleport_route")["phases"])
        )
        self.assertTrue(
            any("focus" in phase for phase in performance.scenario("input_focus_modifiers")["phases"])
        )
        self.assertTrue(
            any("retina" in phase for phase in performance.scenario("resize_retina_display")["phases"])
        )
        self.assertTrue(
            any("minimize" in phase for phase in performance.scenario("refresh_minimize_resume")["phases"])
        )

    def test_suite_rejects_invalid_definitions(self):
        base = self.load()
        cases = []
        duplicate = copy.deepcopy(base)
        duplicate["scenarios"][1]["id"] = duplicate["scenarios"][0]["id"]
        cases.append((duplicate, "DUPLICATE_SCENARIO"))
        unknown = copy.deepcopy(base)
        unknown["scenarios"][0]["extra"] = True
        cases.append((unknown, "UNKNOWN_FIELD"))
        bad_metric = copy.deepcopy(base)
        bad_metric["scenarios"][0]["thresholds"][0]["metric"] = "not_a_metric"
        cases.append((bad_metric, "INVALID_FIELD"))
        bad_op = copy.deepcopy(base)
        bad_op["scenarios"][0]["thresholds"][0]["op"] = "~="
        cases.append((bad_op, "INVALID_FIELD"))
        bad_window = copy.deepcopy(base)
        bad_window["scenarios"][0]["native"]["window"] = False
        cases.append((bad_window, "INVALID_FIELD"))
        bad_placeholder = copy.deepcopy(base)
        bad_placeholder["scenarios"][0]["native"]["command"] += " --extra {bogus}"
        cases.append((bad_placeholder, "UNKNOWN_PLACEHOLDER"))
        missing = copy.deepcopy(base)
        missing["scenarios"].pop()
        cases.append((missing, "MISSING_SCENARIOS"))
        reordered = copy.deepcopy(base)
        reordered["scenarios"][0], reordered["scenarios"][1] = (
            reordered["scenarios"][1],
            reordered["scenarios"][0],
        )
        cases.append((reordered, "SCENARIO_ORDER"))
        for payload, code in cases:
            with self.subTest(code=code):
                path = self.write_temp(payload)
                with self.assertRaises(performance.PerformanceError) as caught:
                    performance.validate_suite(path, check_references=False)
                self.assertEqual(caught.exception.data["code"], code)
        # Strict JSON decoding rejects duplicate keys and non-finite numbers.
        duplicate_json = self.write_temp('{"version":1,"version":1,"description":"x","scenarios":[]}')
        with self.assertRaises(performance.PerformanceError) as caught:
            performance.validate_suite(duplicate_json, check_references=False)
        self.assertEqual(caught.exception.data["code"], "DUPLICATE_FIELD")
        nan_json = self.write_temp('{"version":1,"description":"x","scenarios":[{"duration":{"run_sec":NaN}}]}')
        with self.assertRaises(performance.PerformanceError) as caught:
            performance.validate_suite(nan_json, check_references=False)
        self.assertEqual(caught.exception.data["code"], "INVALID_NUMBER")

    def test_threshold_evaluation_passes_and_reports_failures_per_scenario(self):
        for item in performance.scenarios().values():
            metrics = {}
            for threshold in item["thresholds"]:
                value = threshold["value"]
                if threshold["op"] in (">", ">="):
                    value = value + 1
                metrics[threshold["metric"]] = value
            payload = {"version": 1, "frames": 10, "metrics": metrics}
            result = performance.evaluate(payload, item)
            with self.subTest(scenario=item["id"]):
                self.assertTrue(result["passed"], result["failures"])
                self.assertTrue(all(check["passed"] for check in result["checks"]))
                threshold = item["thresholds"][0]
                failing = dict(metrics)
                if threshold["op"] in ("<=", "<", "==", "!="):
                    failing[threshold["metric"]] = threshold["value"] + 1
                else:
                    failing[threshold["metric"]] = max(0, threshold["value"] - 1)
                failed = performance.evaluate({"metrics": failing}, item)
                self.assertFalse(failed["passed"])
                self.assertEqual(failed["failures"][0]["metric"], threshold["metric"])
                with self.assertRaises(performance.PerformanceError) as caught:
                    performance.assert_thresholds({"metrics": failing}, item)
                self.assertEqual(caught.exception.data["code"], "THRESHOLD_FAILED")

    def test_evaluation_extracts_observation_and_growth_metrics(self):
        before = {"metrics": {"resident_bytes": 1000}}
        after = {"metrics": {"resident_bytes": 1500}}
        growth = performance.growth_metrics(before, after)
        self.assertEqual(growth["resident_growth_bytes"], 500)
        self.assertAlmostEqual(growth["resident_growth_pct"], 50.0)
        observation = {"perf": {"resident_bytes": 2048, "audio_underruns": 0}}
        self.assertEqual(
            performance.extract_observation_perf(observation)["resident_bytes"], 2048
        )
        with self.assertRaises(performance.PerformanceError) as caught:
            performance.extract_observation_perf({"no_perf": True})
        self.assertEqual(caught.exception.data["code"], "MISSING_OBSERVATION_PERF")
        idle = performance.scenario("idle_8h")
        metrics = {t["metric"]: 0 for t in idle["thresholds"] if t["metric"] != "resident_growth_bytes"}
        bad_growth = performance.evaluate(
            {"metrics": metrics}, idle, extra_metrics={"resident_growth_bytes": 20000000}
        )
        self.assertFalse(bad_growth["passed"])
        self.assertEqual(bad_growth["failures"][0]["metric"], "resident_growth_bytes")
        good_growth = performance.evaluate(
            {"metrics": metrics}, idle, extra_metrics={"resident_growth_bytes": 1024}
        )
        self.assertTrue(good_growth["passed"])
        with self.assertRaises(performance.PerformanceError) as caught:
            performance.evaluate({"metrics": {}}, idle)
        self.assertEqual(caught.exception.data["code"], "MISSING_METRIC")

    def test_native_commands_render_all_placeholders(self):
        for item in performance.scenarios().values():
            command = performance.render_native_command(
                item, "/data/UO", "/tmp/perf.json", 1280, 720
            )
            with self.subTest(scenario=item["id"]):
                self.assertNotIn("{", command)
                self.assertNotIn("}", command)
                self.assertIn("/data/UO", command)
                self.assertIn("/tmp/perf.json", command)
                self.assertIn("--window", command)
                self.assertIn("CLASSICUO_PERF_JSON=/tmp/perf.json", command)
                expected_overlay = "1" if item["native"]["overlay"] else "0"
                self.assertIn(
                    f"CLASSICUO_PERF_OVERLAY={expected_overlay}", command
                )
                timeout = (
                    item["duration"]["warmup_sec"]
                    + item["duration"]["run_sec"]
                    + 60
                )
                self.assertIn(f"--timeout {timeout}", command)

    def test_checked_in_performance_automation_scenario_validates(self):
        scenario = read_scenario(ROOT / "tests/automation/performance.json")
        methods = [step["method"] for step in scenario["steps"]]
        self.assertIn("perf", methods)
        self.assertIn("resize", methods)
        self.assertIn("keydown", methods)
        self.assertIn("keyup", methods)
        self.assertIn("dblclick", methods)
        self.assertGreaterEqual(methods.count("perf"), 2)

    def test_cli_validate_and_evaluate(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(performance.main(["validate", str(SUITE)]), 0)
        report = json.loads(out.getvalue())
        self.assertTrue(report["valid"])
        self.assertEqual(
            [entry["id"] for entry in report["scenarios"]],
            list(performance.REQUIRED_SCENARIOS),
        )
        idle = performance.scenario("idle_8h")
        metrics = {}
        for threshold in idle["thresholds"]:
            metrics[threshold["metric"]] = threshold["value"]
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / "perf.json"
        path.write_text(json.dumps({"version": 1, "metrics": metrics}))
        with redirect_stdout(io.StringIO()):
            self.assertEqual(
                performance.main([
                    "evaluate",
                    "--scenario",
                    "idle_8h",
                    "--perf",
                    str(path),
                    "--suite",
                    str(SUITE),
                ]),
                0,
            )
        metrics["audio_underruns"] = 1
        path.write_text(json.dumps({"version": 1, "metrics": metrics}))
        with redirect_stdout(io.StringIO()):
            self.assertEqual(
                performance.main([
                    "evaluate",
                    "--scenario",
                    "idle_8h",
                    "--perf",
                    str(path),
                    "--suite",
                    str(SUITE),
                ]),
                1,
            )


if __name__ == "__main__":
    unittest.main()
