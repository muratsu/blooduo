# P0 · Compare BloodUO with ClassicUO on macOS

For the working ModernUO recording and server-free regression workflow, see
[Differential testing](differential-testing.md).

Original implementation handoff for one agent. Run the same controlled interaction through Blood and the original C# client. Show the earliest observable difference, what the player would notice and how to reproduce it. Treat discrepancies as findings for review until the intended behavior is established.

## Start here

Use the checked-out C# source as the reference. Record both revisions and any local changes. Check the local .NET toolchain and build before assuming the client can run unattended on macOS. From the repository root with Blood on PATH and `BLOODUO_DATA_DIR` set to the local game installation, try

```sh
dotnet --info
dotnet build reference/ClassicUO/src/ClassicUO.Client/ClassicUO.Client.csproj -c Debug
tools/blooduo/blooduo test tests/automation/container.json
```

- Inspect [GameController](../../reference/ClassicUO/src/ClassicUO.Client/GameController.cs), [Time](../../reference/ClassicUO/src/ClassicUO.Client/Time.cs), [UIManager](../../reference/ClassicUO/src/ClassicUO.Client/Game/Managers/UIManager.cs) and [TargetManager](../../reference/ClassicUO/src/ClassicUO.Client/Game/Managers/TargetManager.cs) for frame timing, selection and input routing.
- Inspect [PacketHandlers](../../reference/ClassicUO/src/ClassicUO.Client/Network/PacketHandlers.cs) and [NetClient](../../reference/ClassicUO/src/ClassicUO.Client/Network/NetClient.cs) for synthetic state setup and outbound observation.
- On Blood, start with [fixtures](../../tools/blooduo/fixtures.py), [debug observations](../../packages/app/debug.blood) and the [client tests](../../tests/automation/test_client.py).

Own `tools/blooduo/differential/`, `tests/polish/differential/` and any test-only C# harness. Keep production networking and normal launch behavior unchanged. The [visual audits](visual-interaction-audits.md) can run independently. Use a local reader for the example until the shared reader lands.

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

## Implementation sequence

1. **Prove the comparator.** Feed it two hand-authored observation streams. Match by case, checkpoint and stable role or fixture alias. Verify a missing bar, an extra pickup and a wrong target each produce a precise diff. Label mock results explicitly. They cannot establish client parity.
2. **Drive each client independently.** Bootstrap the same player, map, nearby entities, inventory, stats and settings using synthetic server messages or test setup. Use isolated profiles and disconnected transports. In C#, add a narrow test-only entry point to control time, feed events through normal input handling, update and draw, and collect sends before network I/O. Use the Blood offline debug driver. Avoid calling the action under test directly.
3. **Verify equivalence before comparison.** Record asset identifiers, protocol, viewport, scale, zoom, animation phase and initial scene. Verify matching visible objects and initial pick. Separate fixture or timing mismatches from gameplay differences. If a native reference frame cannot be produced, mark dependent checks blocked. A saved reference needs matching metadata, source revision and fixture digest.
4. **Compare checkpoint by checkpoint.** Emit a machine-readable report and a small local HTML page with the first mismatch, relevant inputs, each client's values and optional paired crops. Keep later differences available for diagnosis. Use the [existing image comparator](../../tools/blooduo/commands.py) for matching image sizes. Review renderer differences separately from semantic failures.

## First comparison cases

| Interaction | Observe on both clients |
| --- | --- |
| Drag a mobile below and above the drag threshold | First tick the bar opens, owner, placement relative to pointer, duplicate bars and pickup count |
| Target the bar, then the same mobile in the world | Selected entity, cursor reset and exactly one target reply per accepted request |
| Target overlapping sprites, ground and a raised static | Hover winner, object or tile, graphic, elevation and reply coordinates |
| Cancel a target, then click normally | Cancel reply, cleared cursor, absence of a stale target action |
| Drag gold and reject the drop | Held graphic, amount, pickup/drop order and restored container state |
| Walk, turn and receive a correction | Predicted and final position, facing, ordered walk requests and recovery |

Use stable entity aliases across both outputs. Compare ordered semantic actions including duplicates. Ignore transport framing, memory addresses and wall time. Compare discrete values exactly. For position or animation timing, report the raw delta and justify any tolerance per check. Test cadence-sensitive cases at 30, 60 and 120 Hz over equal simulated durations.

## Acceptance and handoff

- Run at least the drag, target and cancel cases through both real clients twice on a Mac. Establish same-client repeatability first. Report any unstable fields and block affected comparisons.
- Seed a wrong target, duplicate reply and one-tick delay in test observations. Each report identifies the earliest changed checkpoint. A missing reference, stale fixture or failed setup must never appear as parity.
- Classify differences as a Blood defect, intended divergence, reference issue, harness issue or unresolved. Keep exceptions narrow with case, field, rationale and review revision. Never refresh baselines as part of a test run.
- Deliver exact build and run commands, test-only adapters, comparator tests, a sample report and a ranked discrepancy list. If native C# startup is blocked, document the exact failing step and preserve independently runnable comparator tests. Keep local game data out of Git.
