# P0 · Audit visible gameplay and pointer interaction on macOS

Proposed implementation handoff for one agent. Catch defects where an action succeeds internally but the player gets no useful feedback, sees a misplaced graphic or clicks the wrong object. Start entirely offline with existing Blood fixtures. No C# runner or live recording is required.

## Start here

From the repository root, put Blood on PATH and set `BLOODUO_DATA_DIR` to a local game installation. Establish the existing baseline and record any pre-existing failures.

```sh
tools/blooduo/blooduo audit --fixtures
tools/blooduo/blooduo suite tests/automation --jobs 3
python3 tests/automation/test_regression.py
python3 tests/automation/native_smoke.py "$BLOODUO_DATA_DIR"
```

- [Fixture audit](../../tools/blooduo/fixture_audit.py) checks advertised actions. [Commands](../../tools/blooduo/commands.py) and the [automation guide](../../tools/blooduo/README.md) cover picking, snapshots, screenshots, masks and image comparison.
- [Client tests](../../tests/automation/test_client.py) include health-bar dragging, targeting and cancellation. [Native smoke](../../tests/automation/native_smoke.py) demonstrates isolating a dragged item from its badge.
- Trace visible geometry through [picking](../../blood/packages/uo_renderer/picking.blood), [health drag](../../blood/packages/session/health_drag.blood), [cursor UI](../../blood/packages/session/cursor_ui.blood) and [debug capture](../../blood/packages/app/debug.blood).

Own `tools/blooduo/audits/` and `tests/polish/audits/`. Use the existing offline driver and a private scenario adapter for the example. Coordinate runtime changes separately if an observation is missing. The [ClassicUO comparison](classicuo-differential-testing.md) can later supply additional review evidence.

## Shared example for independent development

This is a proposed v1 interchange format. Copy the example into your own test directory so you can start without the other agents. The [recording agent](gameplay-recording-replay.md) owns the canonical schema and validator. Keep the existing BloodUO scenario format intact.

`manifest.json`

```json
{"version":1,"case_id":"drag-player","source":"synthetic","fixture":"world","width":640,"height":480,"backing_scale":1,"zoom":1,"complete":true}
```

`timeline.jsonl`

```jsonl
{"tick":1,"seq":0,"kind":"advance","delta_us":16000}
{"tick":1,"seq":1,"kind":"input","op":"pointer_down","button":"left","x":320,"y":202}
{"tick":1,"seq":2,"kind":"flush"}
{"tick":2,"seq":0,"kind":"advance","delta_us":16000}
{"tick":2,"seq":1,"kind":"input","op":"pointer_move","x":485,"y":220}
{"tick":2,"seq":2,"kind":"flush"}
{"tick":3,"seq":0,"kind":"advance","delta_us":16000}
{"tick":3,"seq":1,"kind":"input","op":"pointer_up","button":"left","x":485,"y":220}
{"tick":3,"seq":2,"kind":"flush"}
{"tick":3,"seq":3,"kind":"checkpoint","id":"released"}
```

Start with a fresh fixture and present one frame at tick zero for picking. Use top-left logical coordinates. Confirm the starting pixel hits the player. A failed precondition blocks the case. Process rows in file order. Each tick begins with a clock advance, sequence numbers start at zero, and flush processes queued input without advancing time. Finish simulation and presentation once per tick before reading end-of-tick checkpoints. Keep expected outcomes separate from injected events.

At `released`, expect one player health bar, no held item and zero pickup requests. Each runner writes `results.jsonl` in its own output directory, one row per check. Example of a hypothetical failure

```jsonl
{"version":1,"case_id":"drag-player","checkpoint":"released","check":"player_bar_count","status":"fail","expected":1,"actual":0,"evidence":["released/observation.json"]}
```

Evidence paths are relative to the report directory. Use `pass`, `fail`, `blocked` or `skipped`. Required failures and blocked checks return nonzero. Reserve skipped for explicitly optional checks. Missing assets, unsupported events and incomplete recordings cannot produce a passing run.

## How to implement each audit

1. Reset the fixture and present a settled frame. Record requested and actual logical window size, drawable pixels, backing scale, UI scale, zoom and capture layer. Derive coordinates from live geometry outside the fixed example. Verify the intended subject exists before exercising it.
2. Use pointer down, move, up, key and scroll events through normal routing. A direct semantic activation can bypass broken hit testing. Probe the center, opaque edges, transparent corners and just outside the expected shape. For overlaps, assert the expected topmost eligible recipient using independently specified fixture expectations.
3. Capture before, during and after the action at controlled ticks. Pair a state assertion with visible evidence from the same frame. Use the composite for player-visible feedback and UI or world layers to diagnose failures. Include transient presentation elements that may be absent from the persistent UI tree. For the shared drag, add a local checkpoint after tick two to catch a missing preview.
4. Save the expected crop, actual crop, difference image, annotated pointer location, hit recipient, relevant state and recent inputs. Preserve evidence before further stepping. Generate a local HTML index grouped by scenario and display configuration with links to the failures.

## First cases and failure signals

| Case | State check | Visible or interaction check |
| --- | --- | --- |
| Drag the player to open a bar | One bar bound to the player, no pickup | Bar appears at the expected drag offset, stays within reach and accepts a target click |
| Update health at full, half and zero | Current and maximum HP match injected values | Measure fill length against the track interior, check direction and clipping, verify old fill disappears |
| Target a mobile behind a gump and beside a raised object | UI consumes covered clicks, exposed clicks select the expected entity or tile | Hover and target agree with visible pixels, cancel removes feedback |
| Drag gold, then cancel or reject | Held amount and final parent are correct | Item graphic follows the pointer even with the badge area excluded, no ghost remains |
| Type and submit synthetic chat | Focus changes, one outgoing message, movement stays idle while typing | Glyphs appear before submit, caret stays inside the input, focus feedback clears |
| Resize with stacked windows | Focus and window order survive | Close controls remain reachable, labels stay inside bounds, clicks do not leak through |

## Baselines and Mac coverage

- Start with deterministic offline crops. Use reviewed local baselines or procedural measurements. A missing baseline blocks its check. Keep asset-derived images local and separate baseline approval from routine execution.
- Default to exact comparison for stable crops. Repeat unchanged captures to measure noise. Document every nonzero threshold, pixel allowance and mask. Reject masks that cover the subject. Check expected regions independently so a moving graphic cannot pass by moving its own crop.
- Run a native Metal subset at available 1× and Retina 2× backing scales, windowed and resized. Report actual coverage. Flag a requested size that differs from the observed viewport before interpreting a pixel diff. Never infer native coverage from headless scaling.
- AppKit cursor pixels can be absent from renderer captures. Check cursor selection through instrumentation and mark cursor appearance unverified until a cursor-inclusive capture is available. Keep full-speed timing claims separate from paused automation. See [performance testing](../../tests/automation/performance/README.md).

## Acceptance and handoff

- Run all six cases offline and the bar, targeting and gold cases in a native window on a Mac. Repeat each stable configuration five times. List blocked configurations and intermittent results explicitly.
- Seed test copies with invisible chat glyphs, a badge-only gold drag, a shifted hit region and a stale health fill. Prove the relevant check fails even when the underlying state assertions pass. Verify an unchanged control passes.
- Deliver a single local run command, case definitions, baseline review instructions, automated detector tests and a sample report with expected and actual evidence. Rank findings by player impact and reproducibility. Keep this stream focused on detection so feature fixes can be reviewed independently.
