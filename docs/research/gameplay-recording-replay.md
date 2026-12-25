# P0 · Record gameplay and replay it offline on macOS

Proposed implementation handoff for one agent. Give a player a way to turn a short, manually played interaction into a reproducible local bug report. A developer should be able to replay it with the network disabled and find the first point where behavior changes.

## Start here

Read [testing milestones M3 and M4](testing.md) and the [automation guide](../../tools/blooduo/README.md). Run these existing checks from the repository root with Blood on PATH and `BLOODUO_DATA_DIR` pointing to a local game installation.

```sh
python3 tests/automation/test_client.py
tools/blooduo/blooduo test tests/automation/container.json
```

- [tape.py](../../tools/blooduo/tape.py) and [scenario.py](../../tools/blooduo/scenario.py) already record offline commands, resolve references and check fingerprints. Keep their existing files readable.
- [fixtures.py](../../tools/blooduo/fixtures.py) supplies synthetic starting states. Start with `world`.
- [live.blood](../../blood/packages/app/live.blood) and [interactive.blood](../../blood/packages/app/interactive.blood) show event delivery. Follow [flush_input](../../blood/packages/session/flows.blood) and [session processing](../../blood/packages/session/session.blood) for packet dispatch, clock updates and outgoing actions.

Own `tools/blooduo/recording/`, `tests/polish/recording/` and the minimal runtime hooks needed for recording. Publish the v1 reader, validator and example bundle here. The [reference runner](classicuo-differential-testing.md) and [audit runner](visual-interaction-audits.md) are separate projects. Avoid shared CLI edits during parallel work.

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

## Build in three increments

1. **Offline reader first.** Implement validation and a replay driver for the example. Use a fresh profile, fixed settings, a controlled clock and a disconnected transport that collects outgoing actions. Capture normalized state and ordered actions per checkpoint. Compare two fresh runs and report the first differing field with the preceding events. Ignore process IDs, wall time and cache handles. Keep coordinates, selection, focus, drag state, target mode and action multiplicity.
2. **Capture a bounded interaction.** Add an explicit start and stop control after world entry. At start, snapshot a supported subset of nearby world state, player stats, view, relevant UI and timing state. Begin at a stable boundary with no pending drag or target. Restore it into a fresh offline session and verify the initial observation before injecting input. Add a versioned bootstrap file and typed server events for movement, health updates and target requests. Record mapped input, immediate flushes, simulation boundaries and elapsed time in actual processing order. Save expected outbound actions separately. Never inject an expected response back as input.
3. **Make failures portable.** Record protocol and asset compatibility identifiers, build revision, settings, event coverage and completeness. Reject unknown versions, disordered rows, unresolved entity references and incompatible starting state. Write a concise summary and a minimal failing prefix ending at the first divergent checkpoint. Provide a local command to inspect the sanitized bundle before sharing.

## Privacy and runtime constraints

- Default off. Only observe manual play in the opted-in interval. Stop on logout or connection change. Use synthetic or local sessions for development and automated tests.
- Allowlist fields before queueing. Exclude login traffic, raw bytes, endpoints, account data, chat, typed text, names, arbitrary gump text, file paths and screenshots. Use recording-local entity aliases consistently, including nested references. Treat coordinates and inventory as sensitive. Support a synthetic translation only where terrain and picking stay valid. Otherwise keep the bundle private and require review before export.
- Bound queue size, recording duration and disk usage. Keep disk writes off the frame loop. Mark the capture incomplete on overflow, unsupported state-changing input, missing bootstrap dependencies or interrupted writes. Report counts and reason codes without payloads. Never silently drop a change.
- Replay must open no shard connection. Test with a transport that fails on any connection attempt. Never auto-upload a capture or check a live capture into Git.

## Acceptance and handoff

- Replay the synthetic drag, a health update followed by targeting, and a movement correction ten times each in fresh sessions. Require identical normalized checkpoints and ordered outgoing actions across runs. Include a controlled post-login capture through the real recorder and restore path.
- Change one health update in a copy. The first affected checkpoint must identify the changed field and event. Remove a row and simulate queue overflow. Both must prevent a pass.
- Inject unique fake secrets into excluded fields. Scan the complete output including metadata, errors and logs. Require zero matches. Verify recording disabled produces no files. Measure frame time with recording on and off on the same Mac and report queue high-water mark.
- Deliver the schema, synthetic examples, automated tests, exact commands, a sample divergence report and a list of unsupported events. Document how to reproduce a recorded bug without live access. Successful reproduction can include a faithfully repeated gameplay defect.
