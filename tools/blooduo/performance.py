"""Validate and evaluate the native performance regression scenarios.

Pure stdlib helpers are importable without launching a client.  See
``tests/automation/performance/README.md`` for usage and the run book for each
scenario defined in ``tests/automation/performance/scenarios.json``.
"""

import argparse
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SUITE = ROOT / "tests/automation/performance/scenarios.json"
AUTOMATION = ROOT / "tests/automation"

REQUIRED_SCENARIOS = (
    "idle_8h",
    "britain_teleport_route",
    "mobiles_spell_effects",
    "gumps_journal_inventory",
    "input_focus_modifiers",
    "resize_retina_display",
    "refresh_minimize_resume",
)

PERF_SUMMARY_FIELDS = (
    "frames",
    "interval_median_ns",
    "interval_p95_ns",
    "interval_p99_ns",
    "interval_worst_ns",
    "frames_over_33ms",
    "active_total_ns",
    "active_avg_ns",
    "sleep_total_ns",
    "sleep_avg_ns",
    "draw_calls",
    "visible_objects",
    "texture_uploads",
    "bytes_uploaded",
    "cache_hits",
    "cache_misses",
    "allocations",
    "heap_bytes",
    "resident_bytes",
    "gpu_readbacks",
    "audio_queue_depth",
    "audio_underruns",
    "audio_callback_underruns",
    "audio_rejected_bytes",
    "input_events",
    "input_latency_samples",
    "input_latency_last_ns",
    "input_latency_max_ns",
    "input_latency_avg_ns",
    "resident_approx",
    "allocations_approx",
    "bytes_uploaded_partial",
)
DERIVED_METRICS = (
    "resident_growth_bytes",
    "resident_growth_pct",
    "duration_sec",
    "crash_count",
    "hang_count",
    "min_fps",
    "presentation_interval_before_ms",
    "presentation_interval_after_ms",
    "network_timer_jitter_ms",
)
ALLOWED_METRICS = frozenset(PERF_SUMMARY_FIELDS + DERIVED_METRICS)
OPS = ("<=", "<", ">=", ">", "==", "!=")
UNITS = ("ns", "ms", "s", "bytes", "count", "bool", "pct")
PLACEHOLDERS = (
    "data_dir",
    "perf_json",
    "overlay",
    "timeout_sec",
    "width",
    "height",
    "id",
    "warmup_sec",
    "run_sec",
)


class PerformanceError(ValueError):
    """Structured validation/threshold failure."""

    def __init__(self, code, **details):
        super().__init__(code)
        self.data = {"code": code, **details}


def _error(kind, **details):
    raise PerformanceError(kind, **details)


def _unique_object(items):
    result = {}
    for key, value in items:
        if key in result:
            _error("DUPLICATE_FIELD", field=key)
        result[key] = value
    return result


def _finite_number(value):
    number = float(value)
    if not math.isfinite(number):
        _error("INVALID_NUMBER")
    return number


def load_json(path):
    try:
        return json.loads(
            Path(path).read_text(encoding="utf-8"),
            object_pairs_hook=_unique_object,
            parse_float=_finite_number,
            parse_constant=_finite_number,
        )
    except PerformanceError:
        raise
    except json.JSONDecodeError as exc:
        _error("INVALID_JSON", line=exc.lineno, column=exc.colno)
    except (OSError, ValueError, RecursionError) as exc:
        _error("INVALID_SUITE", reason=type(exc).__name__)


def _is_int(value, low=0, high=2**64 - 1):
    return type(value) is int and low <= value <= high


def _is_number(value, low=0):
    return (
        type(value) in (int, float)
        and math.isfinite(value)
        and value >= low
    )


def _is_string(value):
    return isinstance(value, str) and bool(value.strip())


def _object(value, code="EXPECTED_OBJECT"):
    if not isinstance(value, dict):
        _error(code)
    return value


def _fields(obj, rules, required=()):
    _object(obj)
    for name in required:
        if name not in obj:
            _error("MISSING_FIELD", field=name)
    for name, value in obj.items():
        if name not in rules:
            _error("UNKNOWN_FIELD", field=name)
        if not rules[name](value):
            _error("INVALID_FIELD", field=name)
    return obj


def _string_list(value):
    return isinstance(value, list) and bool(value) and all(map(_is_string, value))


def _validate_threshold(item, index):
    rules = {
        "metric": lambda v: isinstance(v, str) and v in ALLOWED_METRICS,
        "op": lambda v: isinstance(v, str) and v in OPS,
        "value": lambda v: _is_number(v),
        "unit": lambda v: isinstance(v, str) and v in UNITS,
    }
    _fields(item, rules, ("metric", "op", "value"))
    return item


def _validate_duration(duration):
    _fields(
        duration,
        {
            "warmup_sec": lambda v: _is_int(v, 0, 86400 * 30),
            "run_sec": lambda v: _is_int(v, 1, 86400 * 30),
            "repetitions": lambda v: _is_int(v, 1, 32),
            "ci_run_sec": lambda v: _is_int(v, 0, 86400),
        },
        ("warmup_sec", "run_sec", "repetitions", "ci_run_sec"),
    )
    if duration["ci_run_sec"] > duration["warmup_sec"] + duration["run_sec"]:
        _error("INVALID_FIELD", field="ci_run_sec")
    return duration


def _validate_headless(value):
    _fields(
        value,
        {
            "enabled": lambda v: type(v) is bool,
            "steps": lambda v: isinstance(v, list)
            and all(map(_is_string, v))
            and (bool(v) or not value["enabled"]),
        },
        ("enabled", "steps"),
    )
    return value


def _validate_native(value):
    _fields(
        value,
        {
            "window": lambda v: type(v) is bool,
            "overlay": lambda v: type(v) is bool,
            "command": lambda v: _is_string(v)
            and "{perf_json}" in v
            and "{data_dir}" in v
            and "--window" in v,
            "notes": _is_string,
        },
        ("window", "overlay", "command", "notes"),
    )
    if not value["window"]:
        _error("INVALID_FIELD", field="window")
    command = value["command"]
    for token in command.split():
        start = token.find("{")
        if start == -1:
            continue
        end = token.find("}", start)
        if end == -1:
            _error("INVALID_PLACEHOLDER", token=token)
        name = token[start + 1 : end]
        if name not in PLACEHOLDERS:
            _error("UNKNOWN_PLACEHOLDER", placeholder=name)
    return value


def _validate_scenario(item, index=None):
    rules = {
        "id": lambda v: isinstance(v, str) and bool(v) and v.isascii(),
        "title": _is_string,
        "description": _is_string,
        "duration": lambda v: isinstance(v, dict),
        "phases": _string_list,
        "fixtures": _string_list,
        "automation_scenarios": lambda v: isinstance(v, list)
        and bool(v)
        and all(_is_string(s) and s.endswith(".json") for s in v),
        "headless": lambda v: isinstance(v, dict),
        "native": lambda v: isinstance(v, dict),
        "checks": _string_list,
        "thresholds": lambda v: isinstance(v, list) and bool(v),
    }
    _fields(
        item,
        rules,
        (
            "id",
            "title",
            "description",
            "duration",
            "phases",
            "fixtures",
            "automation_scenarios",
            "headless",
            "native",
            "checks",
            "thresholds",
        ),
    )
    _validate_duration(item["duration"])
    _validate_headless(item["headless"])
    _validate_native(item["native"])
    for offset, threshold in enumerate(item["thresholds"]):
        _validate_threshold(threshold, offset)
    return item


def validate_suite(path=SUITE, *, check_references=True):
    spec = load_json(path)
    _fields(
        spec,
        {
            "version": lambda v: v == 1,
            "description": _is_string,
            "scenarios": lambda v: isinstance(v, list) and bool(v),
        },
        ("version", "description", "scenarios"),
    )
    seen = set()
    for item in spec["scenarios"]:
        _validate_scenario(item)
        if item["id"] in seen:
            _error("DUPLICATE_SCENARIO", id=item["id"])
        seen.add(item["id"])
        if check_references:
            for name in item["automation_scenarios"]:
                scenario_path = Path(path).parent.parent / name
                # Scenarios normally live one directory above performance/.
                if not scenario_path.is_file():
                    scenario_path = AUTOMATION / name
                if not scenario_path.is_file():
                    _error(
                        "MISSING_AUTOMATION_SCENARIO",
                        scenario=item["id"],
                        file=name,
                    )
                from scenario_validation import read_scenario

                try:
                    read_scenario(scenario_path)
                except Exception as exc:
                    _error(
                        "INVALID_AUTOMATION_SCENARIO",
                        scenario=item["id"],
                        file=name,
                        cause=getattr(exc, "data", {}).get("code", type(exc).__name__),
                    )
    missing = [name for name in REQUIRED_SCENARIOS if name not in seen]
    if missing:
        _error("MISSING_SCENARIOS", missing=missing)
    extra = sorted(seen - set(REQUIRED_SCENARIOS))
    if extra:
        _error("UNKNOWN_SCENARIOS", extra=extra)
    expected_order = list(REQUIRED_SCENARIOS)
    actual_order = [item["id"] for item in spec["scenarios"]]
    if actual_order != expected_order:
        _error("SCENARIO_ORDER", expected=expected_order, actual=actual_order)
    return spec


def scenarios(path=SUITE):
    spec = validate_suite(path)
    return {item["id"]: item for item in spec["scenarios"]}


def scenario(scenario_id, path=SUITE):
    table = scenarios(path)
    if scenario_id not in table:
        _error("UNKNOWN_SCENARIO", id=scenario_id)
    return table[scenario_id]


def extract_perf(payload):
    """Accept a perf-json export, an automation observation, or a summary map."""
    _object(payload)
    metrics = None
    if isinstance(payload.get("metrics"), dict):
        metrics = dict(payload["metrics"])
        for key in ("frames", "width", "height", "fps", "audio_backend"):
            if key in payload and key not in metrics:
                metrics[key] = payload[key]
    elif isinstance(payload.get("perf"), dict):
        metrics = dict(payload["perf"])
    else:
        metrics = dict(payload)
    return metrics


def extract_observation_perf(observation):
    _object(observation)
    if not isinstance(observation.get("perf"), dict):
        _error("MISSING_OBSERVATION_PERF")
    return dict(observation["perf"])


def growth_metrics(before, after):
    first = extract_perf(before)
    second = extract_perf(after)
    start = first.get("resident_bytes")
    end = second.get("resident_bytes")
    if type(start) is not int or type(end) is not int or start < 0 or end < 0:
        _error("MISSING_METRIC", metric="resident_bytes")
    growth = end - start
    pct = (growth * 100.0 / start) if start > 0 else 0.0
    return {"resident_growth_bytes": growth, "resident_growth_pct": pct}


def _compare(actual, op, expected):
    if op == "<=":
        return actual <= expected
    if op == "<":
        return actual < expected
    if op == ">=":
        return actual >= expected
    if op == ">":
        return actual > expected
    if op == "==":
        return actual == expected
    if op == "!=":
        return actual != expected
    _error("INVALID_OPERATOR", op=op)


def evaluate(payload, scenario_spec, extra_metrics=None):
    metrics = extract_perf(payload)
    if extra_metrics:
        for key, value in extra_metrics.items():
            if key not in ALLOWED_METRICS:
                _error("UNKNOWN_METRIC", metric=key)
            metrics[key] = value
    results = []
    for threshold in scenario_spec["thresholds"]:
        metric = threshold["metric"]
        if metric not in metrics:
            _error(
                "MISSING_METRIC",
                scenario=scenario_spec["id"],
                metric=metric,
            )
        actual = metrics[metric]
        if type(actual) not in (int, float, bool) or not math.isfinite(float(actual)):
            _error("INVALID_METRIC_VALUE", metric=metric)
        passed = _compare(actual, threshold["op"], threshold["value"])
        results.append(
            {
                "metric": metric,
                "op": threshold["op"],
                "value": threshold["value"],
                "actual": actual,
                "passed": bool(passed),
            }
        )
    failures = [result for result in results if not result["passed"]]
    return {
        "scenario": scenario_spec["id"],
        "passed": not failures,
        "checks": results,
        "failures": failures,
    }


def assert_thresholds(payload, scenario_spec, extra_metrics=None):
    result = evaluate(payload, scenario_spec, extra_metrics)
    if not result["passed"]:
        _error(
            "THRESHOLD_FAILED",
            scenario=scenario_spec["id"],
            failures=result["failures"],
        )
    return result


def render_native_command(scenario_spec, data_dir, perf_json, width=1280, height=720):
    native = scenario_spec["native"]
    duration = scenario_spec["duration"]
    values = {
        "data_dir": str(data_dir),
        "perf_json": str(perf_json),
        "overlay": "1" if native["overlay"] else "0",
        "timeout_sec": str(duration["warmup_sec"] + duration["run_sec"] + 60),
        "width": str(width),
        "height": str(height),
        "id": scenario_spec["id"],
        "warmup_sec": str(duration["warmup_sec"]),
        "run_sec": str(duration["run_sec"]),
    }
    command = native["command"]
    for key, value in values.items():
        command = command.replace("{" + key + "}", value)
    if "{" in command or "}" in command:
        _error("UNRESOLVED_PLACEHOLDER", command=command)
    return command


def run_scenario(
    scenario_spec,
    scenario_file,
    perf_json,
    *,
    data_dir=None,
    window=False,
    overlay=None,
    width=640,
    height=480,
    fps=60,
):
    """Run one automation scenario with perf export enabled, then evaluate it.

    Native long runs use the commands rendered by :func:`render_native_command`;
    this helper is intended for deterministic headless checks and short windowed
    smoke runs.  It imports the existing automation client lazily so validation
    and unit tests need no Blood binary.
    """
    import os

    from scenario import run

    perf_json = Path(perf_json)
    previous = {
        key: os.environ.get(key)
        for key in ("CLASSICUO_PERF_JSON", "CLASSICUO_PERF_OVERLAY")
    }
    os.environ["CLASSICUO_PERF_JSON"] = str(perf_json)
    if overlay is None:
        overlay = bool(scenario_spec["native"]["overlay"])
    if overlay:
        os.environ["CLASSICUO_PERF_OVERLAY"] = "1"
    else:
        os.environ.pop("CLASSICUO_PERF_OVERLAY", None)
    overrides = {"width": width, "height": height}
    if window:
        overrides["window"] = True
    if data_dir:
        overrides["data_dir"] = str(data_dir)
    timeout = scenario_spec["duration"]["warmup_sec"] + scenario_spec["duration"]["run_sec"] + 120
    overrides["timeout"] = min(86400, max(30, timeout))
    try:
        report = run(Path(scenario_file), **overrides)
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    payload = load_json(perf_json)
    evaluation = evaluate(payload, scenario_spec)
    return {"report": report, "perf": payload, "evaluation": evaluation}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    validate_cmd = sub.add_parser("validate")
    validate_cmd.add_argument("suite", nargs="?", type=Path, default=SUITE)
    eval_cmd = sub.add_parser("evaluate")
    eval_cmd.add_argument("--scenario", required=True)
    eval_cmd.add_argument("--perf", required=True, type=Path)
    eval_cmd.add_argument("--suite", type=Path, default=SUITE)
    cmd = sub.add_parser("command")
    cmd.add_argument("--scenario", required=True)
    cmd.add_argument("--data-dir", required=True)
    cmd.add_argument("--perf-json", required=True, type=Path)
    cmd.add_argument("--width", type=int, default=1280)
    cmd.add_argument("--height", type=int, default=720)
    cmd.add_argument("--suite", type=Path, default=SUITE)
    run_cmd = sub.add_parser("run")
    run_cmd.add_argument("--scenario", required=True)
    run_cmd.add_argument("--scenario-file", required=True, type=Path)
    run_cmd.add_argument("--perf-json", required=True, type=Path)
    run_cmd.add_argument("--data-dir")
    run_cmd.add_argument("--window", action="store_true")
    run_cmd.add_argument("--width", type=int, default=640)
    run_cmd.add_argument("--height", type=int, default=480)
    run_cmd.add_argument("--fps", type=int, default=60)
    run_cmd.add_argument(
        "--enforce-thresholds",
        action="store_true",
        help="fail when the exported metrics violate scenario thresholds",
    )
    run_cmd.add_argument("--suite", type=Path, default=SUITE)
    args = parser.parse_args(argv)
    try:
        if args.command == "validate":
            spec = validate_suite(args.suite)
            print(
                json.dumps(
                    {
                        "valid": True,
                        "scenarios": [
                            {
                                "id": item["id"],
                                "thresholds": len(item["thresholds"]),
                                "native": item["native"]["command"],
                            }
                            for item in spec["scenarios"]
                        ],
                    },
                    indent=2,
                )
            )
            return 0
        spec = scenario(args.scenario, args.suite)
        if args.command == "evaluate":
            result = evaluate(load_json(args.perf), spec)
            print(json.dumps(result, indent=2))
            return 0 if result["passed"] else 1
        if args.command == "command":
            print(
                render_native_command(
                    spec, args.data_dir, args.perf_json, args.width, args.height
                )
            )
            return 0
        if args.command == "run":
            result = run_scenario(
                spec,
                args.scenario_file,
                args.perf_json,
                data_dir=args.data_dir,
                window=args.window,
                width=args.width,
                height=args.height,
                fps=args.fps,
            )
            print(json.dumps(result, indent=2))
            passed = bool(result["report"].get("passed"))
            if args.enforce_thresholds:
                passed = passed and bool(result["evaluation"]["passed"])
            return 0 if passed else 1
    except PerformanceError as exc:
        print(json.dumps({"error": exc.data}, indent=2), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
