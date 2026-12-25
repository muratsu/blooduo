# Gameplay recording and offline replay (canonical v1)

This directory owns the v1 recording/replay interchange format, validator,
bounded recorder, offline replay driver, local inspection command and synthetic
examples. It is standalone and does not edit the shared `tools/blooduo/blooduo`,
`commands.py`, `client.py` or existing scenario files.

Run everything from the repository root with Blood on `PATH` and local assets:

```sh
export PATH="$HOME/.blood/bin:$PATH"
export BLOODUO_DATA_DIR="$HOME/Downloads/Ultima Online Classic"
python3 tools/blooduo/recording/cli.py validate tools/blooduo/recording/examples/drag-player
python3 tools/blooduo/recording/cli.py inspect tools/blooduo/recording/examples/drag-player
python3 tools/blooduo/recording/cli.py replay tools/blooduo/recording/examples/drag-player --output /tmp/drag-report
python3 tools/blooduo/recording/cli.py repeat tools/blooduo/recording/examples/health-target --count 10 --output /tmp/health-repeat
python3 tools/blooduo/recording/cli.py capture-demo --output /tmp/captured-drag --report /tmp/captured-drag-report
```

## Bundle layout

```text
manifest.json                 required; version 1, case id, source, fixture, viewport/scale/zoom, complete
timeline.jsonl                required; ordered ticks with clock advance, inputs, typed server events, flush, checkpoints
checks.jsonl                  expected state/action checks per checkpoint (optional file, required for a passing run)
expected/actions.jsonl        separate ordered expected outgoing semantic actions (never injected as input)
bootstrap.json                optional versioned starting snapshot for captured bundles
results.jsonl                 replay output, one row per check
summary.json                  concise status, counts and first failure
checkpoints.jsonl             replay output, normalized state and ordered actions per checkpoint (sanitized)
divergence.json               first differing field/check with preceding events (on failure)
prefix.jsonl                  minimal timeline prefix ending at the first divergent checkpoint (on failure)
evidence/<checkpoint>/observation.json   normalized observation behind each checkpoint
```

Canonical validators and schema files:

- `schema.py`: authoritative strict validator (duplicate fields, unknown
  fields, versions, ordering, limits, unresolved aliases, bootstrap/viewport
  compatibility, incomplete recordings).
- `schema/v1.json`: JSON Schema Draft 2020-12 description of v1.
- `normalize.py`: allowlisted normalization and local alias mapping.
- `packets.py`: typed server events mapped to offline fixture packets.
- `transport.py`: offline-only launcher guard; any `connect`/`profile` option
  raises `SHARD_CONNECTION_FORBIDDEN`.
- `recorder.py`: opt-in bounded recorder (default off).
- `replay.py`: offline replay, fresh-generation repeat comparison and
  first-divergence report writer.
- `capture.py`: controlled post-login capture + restore check.
- `cli.py`: standalone local command (`validate`, `inspect`, `replay`, `repeat`,
  `capture-demo`).

### Manifest

Required fields match the shared plan example:

```json
{"version":1,"case_id":"drag-player","source":"synthetic","fixture":"world","width":640,"height":480,"backing_scale":1,"zoom":1,"complete":true}
```

Optional strict fields: `bootstrap` (`"bootstrap.json"`), `compatibility`
(`protocol`, `client_version`, `assets`, `build_revision`, `settings` with
allowlisted fps/viewport/backend/zoom/scale), `event_coverage` (`observed`
counts, `unsupported` count, `unsupported_events` reason-code list),
`recording` (queue high-water, max rows, duration, disk bytes, dropped count)
and `incomplete_reason` (required when `complete` is false). Known reason
codes include `QUEUE_OVERFLOW`, `DURATION_LIMIT`, `DISK_LIMIT`,
`UNSUPPORTED_INPUT`, `UNSUPPORTED_EVENT`, `UNSUPPORTED_OUTGOING`,
`UNSUPPORTED_STATE`, `MISSING_DEPENDENCY`, `CONNECTION_CHANGED`, `LOGOUT`,
`INTERRUPTED_WRITE`, `UNKNOWN_EVENT` and `INCOMPLETE`.

### Timeline

Each tick starts at sequence zero with `advance`, then optional `input` and
`server_event` rows in order, one `flush`, then zero or more `checkpoint` rows.
Ticks start at 1 and increase by one; sequence numbers are contiguous within a
tick; rows are processed in file order. Inputs are mapped pointer actions using
top-left logical viewport coordinates:

```json
{"tick":1,"seq":0,"kind":"advance","delta_us":16000}
{"tick":1,"seq":1,"kind":"input","op":"pointer_down","button":"left","x":320,"y":202}
{"tick":1,"seq":2,"kind":"flush"}
{"tick":1,"seq":3,"kind":"checkpoint","id":"released"}
```

Typed server events (aliases are recording-local entity aliases; `player` is
always declared and captured bundles declare additional aliases in
`bootstrap.json`):

```json
{"event":"health","entity":"player","max_hits":100,"hits":42}
{"event":"movement","entity":"player","x":1004,"y":1000,"z":0,"direction":2}
{"event":"target_request","state":0,"cursor_id":305419896,"target_type":0}
```

Raw packet bytes are never stored in a bundle. `movement` currently targets
the player alias only. At replay, typed events are converted to synthetic
offline packets at the fixture boundary; expected outgoing actions are never
injected as input.

### Checks and expected actions

Checks are strict rows in `checks.jsonl`:

```json
{"version":1,"checkpoint":"start","check":"pick_player","op":"pick","x":320,"y":202,"expected":"player"}
{"version":1,"checkpoint":"released","check":"player_bar_count","path":"ui.health_bar_count","expected":1}
{"version":1,"checkpoint":"released","check":"pickup_requests","op":"action_count","action":"pick_up","expected":0}
{"version":1,"checkpoint":"released","check":"outgoing_actions","op":"actions"}
```

Operations are `equals` (default; path in normalized state), `count` (list
length), `action_count` (cumulative action multiplicity), `pick` (top-left
pixel picks an entity alias; failed start precondition blocks the case) and
`actions` (compare against `expected/actions.jsonl`). Required checks default
to true; an explicitly optional failing check is reported as `skipped` and does
not fail the run. Results use `pass`, `fail`, `blocked` or `skipped`; required
failures and blocked checks return nonzero.

Expected outgoing actions are stored in `expected/actions.jsonl` as ordered
semantic actions with local entity aliases, for example:

```json
{"action":"target_object","cursor_id":305419896,"target_type":0,"entity":"player","x":1000,"y":1000,"z":0,"graphic":400}
```

Supported action names: `walk`, `attack`, `double_click`, `single_click`,
`pick_up`, `drop`, `equip`, `status_request`, `skills_request`,
`extended_request`, `target_object`, `target_xyz`, `target_cancel`,
`close_status`. Multiplicity and order are preserved.

## Bootstrap and restore

At an explicit capture start after world entry, the recorder requires a stable
boundary (no held item, active drag, target mode or held mouse/key). It saves
`bootstrap.json` version 1 with: fixture, viewport, local alias mapping,
normalized nearby entities, allowlisted player stats, view/screen/map, relevant
UI nodes (geometry, role/kind, state; no names, text, tooltips or paths) and
timing state. Replay restores the same fresh fixture, resolves aliases, checks
bootstrap fields (player identity/stats, entities, view, UI) before injecting
any input, and blocks with `INCOMPATIBLE_STATE` on mismatch. Incompatible
protocol/client version, viewport settings or asset identifiers are blocked
with `INCOMPATIBLE_PROTOCOL`, `INCOMPATIBLE_CLIENT_VERSION`,
`INCOMPATIBLE_SETTING` or `INCOMPATIBLE_ASSET`.

## Runtime hooks added to Blood

Minimal passive hooks are default off and only observe after the explicit
opt-in debug request:

- `blood/packages/session/recording.blood`: bounded 2048-row in-memory trace,
  allowlisted row builder, typed incoming packet decode, semantic outgoing
  decode, high-water/dropped counters and reason codes.
- `blood/packages/session/session.blood`: adds `SessionRecording` state, hooks
  `feed_bytes` and `drain_outgoing`.
- `blood/packages/session/ultima_live_fs.blood`: hooks `feed_bytes_fs`.
- `blood/packages/session/flows.blood`: records clock advances, mapped inputs
  and flush boundaries in processing order.
- `blood/packages/app/debug.blood`: adds `record_begin`, `record_end`,
  `record_drain`, `queue` and `queue_packet` requests plus a `recording`
  observation report; these do not tick the clock in paused offline replay.

No file writes occur on the frame loop. The recorder only writes an atomically
published bundle on explicit `stop()`. Oversized/overflowing traces, duration
or disk bounds, unsupported inputs/events/outgoing packets, dangling rows,
connection change/logout and interrupted writes mark the manifest incomplete
with a reason code, never a payload. Recording disabled produces no files.
`repeat` defaults to one process plus `reset` fresh offline Session generations
(stale handles invalidated); pass `--fresh-process` (API `fresh_process=True`)
for a cold process per run.

## Privacy exclusions and allowlists

Only allowlisted fields enter the trace/bundle. Excluded: login traffic, raw
packet bytes, endpoints/accounts, chat/journal, typed/text input, names,
arbitrary gump text, tooltips, file paths, screenshots, settings paths and
credentials. Entity serials are replaced by recording-local aliases in timeline
events, expected actions and normalized observations including nested item
fields; the private alias map lives only in `bootstrap.json`. Coordinates,
inventory and local aliases are still sensitive: treat captured bundles as
private and inspect/review them before sharing. Error metadata stores sanitized
reason codes only.

The test suite injects unique fake secrets into excluded player/entity/node
names, gump text, tooltip, journal, account, file path, properties, typed text
and error payload fields, then scans the complete capture and replay output
including metadata/errors/results for zero matches.

## Unsupported inputs and events

These mark a capture incomplete (with a reason code and counts, never payloads):

- Inputs: wheel, double-click, keyboard press/repeat/up, text input/commit/
  preedit, modifier-only changes and non-zero modifiers, middle/extra mouse
  buttons. Supported inputs are left/right `pointer_down`/`pointer_up` and
  `pointer_move` with no modifiers.
- Incoming server events: supported are health `0xA1`, player movement
  correction `0x20` and deny-walk `0x21`, and target request `0x6C`. Every
  other packet received while opted in marks `UNSUPPORTED_EVENT`.
- Outgoing actions: supported semantic decodes are `0x02`, `0x05`, `0x06`,
  `0x07`, `0x08`, `0x09`, `0x13`, `0x34` (status/skills/extended) and `0x6C`
  target object/xyz/cancel, plus `0xBF` subcommand `0x0C` close-status. Other
  outgoing packets/subcommands mark `UNSUPPORTED_OUTGOING`.
- Bootstrap/state: non-player movement typed events, missing bootstrap UI
  dependencies, incompatible viewport/fixture/state/asset/protocol/version or
  unsupported state-changing inputs block replay rather than passing.

## Reproduce a recorded bug without live access

1. Capture a bounded interaction through the real recorder after world entry
   (for an always-offline example run `capture-demo`; for a local opt-in build,
   begin with the explicit `record_begin` control once no drag/target is
   pending, play the short interaction, add checkpoints, then `record_end`).
2. Inspect the sanitized bundle before sharing:
   `python3 tools/blooduo/recording/cli.py inspect BUNDLE`.
3. Replay offline into a fresh generation:
   `python3 tools/blooduo/recording/cli.py replay BUNDLE --output REPORT`.
   Replay launches only `--offline` (the transport guard rejects any connect or
   profile option) and writes no shard traffic.
4. Read `REPORT/results.jsonl` for one row per check and `REPORT/summary.json`
   for status/counts/first failure. On divergence read `REPORT/divergence.json`
   for the first differing field, expected/actual and preceding events, and
   `REPORT/prefix.jsonl` for the minimal failing prefix ending at that
   checkpoint. `REPORT/evidence/<checkpoint>/observation.json` contains the
   normalized observation. A missing checkpoint/row, incomplete manifest,
   unsupported event, queue overflow or bootstrap/asset mismatch returns
   nonzero and cannot produce a passing run.
5. To show that the check is sensitive to an injected state change, change one
   typed health update in a copy (for example `health-target` hits `42` to `7`);
   replay must fail at `after_health` with `field: "player.hits"`, expected
   `42`, actual `7`, and the health event in `preceding_events`. See
   `examples/sample-divergence.json` and `examples/sample-failing-prefix.jsonl`.
6. To verify repeatability in fresh offline generations:
   `python3 tools/blooduo/recording/cli.py repeat BUNDLE --count 10 --output DIR`.

## Integration notes for differential and visual-audit projects

The canonical validator is in `tools/blooduo/recording/schema.py`; use it
directly rather than maintaining a divergent copy:

```python
import sys
from pathlib import Path
ROOT = Path.cwd()  # run from the repository root
sys.path.insert(0, str(ROOT / "tools/blooduo/recording"))
from schema import RecordingError, validate_bundle_files, dump_jsonl

bundle = validate_bundle_files(ROOT / "tools/blooduo/recording/examples/drag-player")
print(bundle.manifest, bundle.timeline, bundle.checks, bundle.actions, bundle.bootstrap)
```

Or add `tools/blooduo/recording` to `sys.path` and import `schema`, `normalize`,
`replay`, `recorder`; `from recording.schema import ...` also works when
`tools/blooduo` is on `sys.path`. Copy the synthetic example bundle from
`examples/drag-player`, `examples/health-target` or
`examples/movement-correction` into `tests/polish/differential/` or
`tests/polish/audits/` for independent development, then run
`validate_bundle_files`. Shared manifest fields are exactly the plan example;
optional strict fields are documented above. Existing BloodUO scenario format
files were left untouched.

## Measured frame time and queue high-water

`tests/polish/recording/test_capture.py` measures 30 single-step debug
round-trips with recording off and on in the same offline session and reports
queue high-water. One sample on this Mac is in
`tests/polish/recording/performance-report.json`: median round-trip
32.753 ms off vs 31.108 ms on, p95 37.19 ms off vs 40.092 ms on, queue
high-water 60 rows for 30 steps (advance+flush per step), max_rows 200. This
round-trip includes debug mailbox and test-process overhead, not an isolated
in-process render frame; no frame-loop disk writes occurred.

## Tests and limitations

Automated tests live in `tests/polish/recording/`:

```sh
python3 tests/polish/recording/test_schema.py -v
python3 tests/polish/recording/test_replay.py -v
python3 tests/polish/recording/test_capture.py -v
# or: python3 -m unittest discover -s tests/polish/recording -p 'test_*.py' -v
```

Covered: schema/order/alias/version/incomplete rejection; 10 fresh-generation
replays each of drag, health-then-target and movement correction; health-event
mutation first divergence; removed row/checkpoint prevention; offline transport
guard; real offline login-fixture capture through the recorder with bootstrap
restore verification; typed server-event capture; secret scan; disabled
recording no files; queue overflow/unsupported event/interrupted write
blocking; frame-time/queue high-water measurement.

Not validated: a real live shard manual-play capture in a native window and
variable wall-clock delta replay. The passive runtime hooks are exercised
through the offline post-login fixture path and a real offline recorder/restore
flow; no live shard connection was opened and no capture was uploaded or
committed. Captured bundles, profiles, logs and screenshots remain private and
outside Git.
