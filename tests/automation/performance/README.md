# Native performance regression suite

These definitions implement section 5 of
[`docs/research/macos-performance.md`](../../../docs/research/macos-performance.md).
The scenario matrix lives in `scenarios.json`; deterministic correctness checks
reuse the version-1 automation scenarios in `tests/automation/` (including the
new `performance.json`), while native windowed runs collect `--perf-json`
metrics and are evaluated against per-scenario thresholds.

## Deterministic headless checks (CI-safe)

```sh
python3 tools/blooduo/performance.py validate
python3 tests/automation/performance_test.py
tools/blooduo/blooduo test tests/automation/performance.json --width 640 --height 480
```

The eight-hour idle/play scenario has `ci_run_sec: 0`; CI only runs the short
headless correctness scenario and never the eight-hour run.

## Short windowed smoke run with metrics

The app accepts both CLI flags and environment variables:

```sh
CLASSICUO_PERF_JSON=/tmp/perf.json \
CLASSICUO_PERF_OVERLAY=1 \
tools/blooduo/blooduo launch --window --data-dir "$UO_DATA_DIR" --width 1280 --height 720
```

Or run a short scenario through the new helper (which forwards to the existing
automation launcher and evaluates the resulting perf export):

```sh
python3 tools/blooduo/performance.py run \
  --scenario britain_teleport_route \
  --scenario-file tests/automation/performance.json \
  --window --data-dir "$UO_DATA_DIR" \
  --perf-json /tmp/perf.json
```

The helper always includes the threshold evaluation in its JSON output; pass
`--enforce-thresholds` to make a threshold failure return exit status 1. Short
scripted correctness runs pause between steps and are not representative of
sustained frame pacing, so threshold enforcement is intended for the native
run book below (or a real windowed run with continuous interaction).

`--perf-overlay` / `CLASSICUO_PERF_OVERLAY=1` draws the compact overlay into
both CPU frames and the GPU overlay path; leave it off for the lowest-overhead
baseline and compare the hidden-overlay run separately.

## Long native run book

Every scenario stores a windowed command template and thresholds in
`scenarios.json`. Print a fully resolved command for a scenario:

```sh
python3 tools/blooduo/performance.py command \
  --scenario idle_8h \
  --data-dir "$UO_DATA_DIR" \
  --perf-json /tmp/idle_8h.json
```

Run the resolved launch command, drive the scenario's input route against the
session (the `phases` and `checks` fields describe the expected operations),
then stop the client so `--perf-json` is written on shutdown. Evaluate the
export:

```sh
python3 tools/blooduo/performance.py evaluate \
  --scenario idle_8h --perf /tmp/idle_8h.json
```

For long memory scenarios (`idle_8h`) take one perf export after warmup and
one at the end, compute growth with `performance.growth_metrics(before,
after)`, and pass `resident_growth_bytes`/`resident_growth_pct` as extra
metrics to `performance.evaluate`/`assert_thresholds`. The evaluator returns
exit status 0 when all thresholds pass, 1 when a threshold fails, and 2 for a
validation/input error.

Metrics that come from an automation observation are under the nested `perf`
object (`observation["perf"]`); `--perf-json` writes the same summary under
`metrics` with metadata (`version`, `width`, `height`, `fps`,
`audio_backend`, `overlay`).
