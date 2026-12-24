# Test strategy and acceptance criteria

[Roadmap](README.md) · [Implementation checklist](implementation.md) · [Runtime design](runtime.md)

## Execution modes

| Mode | Clock and transport | Appropriate checks |
| --- | --- | --- |
| Live window | Wall clock, real connection, native presentation when available | Manual validation of input, visibility and native rendering. |
| Live headless | Wall clock, real connection, software capture | Verify the same live interactions without a desktop. |
| Offline fixture | Controlled ticks, scripted responses, no external connection | Fast CI, error paths, visual regression, checkpoint and replay. |
| Offline window | Controlled fixture with a real presentation backend | Compare software and native output for equivalent state. |

Reject time travel, restoration and transport injection on live connections. Keep the socket serviced while live waits are pending. Real-server checks are separate from automated suites. Never send recorded inputs or packets to a real shard during replay.

## M1 — Control the client end to end

Start from the existing [loopback interactive test](../../blood/packages/app/interactive_tests.blood#L512). Use a test account, deterministic server responses and a known gump with an observable reply. Run the same external command sequence without OS input or desktop capture.

1. Start the client and attach by explicit session ID. Verify mode, backend, data source, viewport and protocol capabilities.
2. Inspect login. Verify all fields, image buttons, checkboxes and popup controls have useful roles, names, bounds and supported actions.
3. Fill fixture credentials through normal input, click submit and wait for server selection. Verify a single login submission. Inspect a rejected-login popup in a separate case.
4. Select a shard and character, enter the world and verify the player and scene. Cover creation name, profession and city on a separate fixture.
5. Open a server gump, toggle an option, switch pages, edit a field and submit. Assert the loopback peer received the expected button and values exactly once.
6. Capture the tree, state and PNG at each transition. Verify dimensions, known pixels, backend and matching frame IDs. Inspect a visible world object at a known coordinate.
7. Close the gump, try the previous reference and expect STALE_REF with no new server action. Stop cleanly and check that the endpoint and held inputs were released.
8. Repeat in headless software and a native window. On a Metal machine require evidence that the native world path remained active during capture. Mark unsupported native runs as skipped with a reason.

Run at 640×480, 1280×720 and after a resize. Include letterboxing, overlapping windows, partially clipped buttons, disabled ancestors, inactive pages, duplicate labels, transparent art, scrolling and text focus. Test both a loaded data set and a missing-data fixture. A synthetic fallback must be identifiable in the report.

**Coverage gate.** Enumerate the control kinds in the Blood UI model and the actual nodes in each fixture. For each interactive kind verify a role, name source, state, supported action, reachable fixture and expected result. Account explicitly for custom drawing and dynamic server controls. Report unmapped or untested controls by source. Do not claim full coverage based on the login flow alone.

## M2 — Repeatable scenarios and agent tools

The scenario runner should validate selectors, actions, timeouts and expected values before dispatch. For example, the proposed fixture below provides an open paperdoll, a labeled backpack control and a closed backpack window.

```yaml
version: 1
name: Open and close backpack
fixture: logged-in-player
timeoutMs: 3000
steps:
  - wait: {screen: in-game}
  - doubleClick: {key: paperdoll.backpack}
  - wait: {role: window, name: Backpack, visible: true}
  - expect: {role: window, name: Backpack, visible: true}
  - screenshot: backpack-open
  - rightClick: {role: window, name: Backpack}
  - wait: {role: window, name: Backpack, exists: false}
```

- Verify CLI and MCP produce equivalent observations and effects against the same fixture.
- Check missing targets, ambiguous selectors, stale cursors, invalid parameters, full queues, disconnects during drag and timeouts after dispatch. Provide last observed state and prevent accidental retries.
- Test read-only mode against direct mutations, nested batch operations and lifecycle commands. Verify cross-session references and artifact handles cannot control another instance.
- Run a synthetic secret through the login flow. Search text artifacts, stderr, recordings and serialized errors for it. Verify exported pixels are masked in full, cropped, scaled, annotated, raw and cached captures.
- On failure, retain one observation with image, tree, state, event range, logs, expected value, actual value, step index and command ID. Record missing evidence explicitly. Distinguish assertion failure, infrastructure failure and unsupported capability in the test report.
- Include at least one intentionally broken fixture per assertion family to prove the runner catches regressions. Keep these negative cases separate from ordinary expected successes.

## M3 — Offline replay and fast reset

Implement replay of sanitized decoded events first. This exercises application behavior downstream of the recorded boundary. Add synthetic packet fixtures and loopback tests separately to exercise decoding, dispatch and outbound replies. Skip authentication material and mark any resulting gaps. Start from an authenticated synthetic fixture when necessary.

| Bundle component | Required content |
| --- | --- |
| Manifest | Format version, build revision, data fingerprint, client version, viewport, backend, fixture, seed and tick duration. |
| Timeline | Tick, order within tick, normalized input, sanitized incoming events, relevant settings and expected outbound effects. |
| Checkpoints | Compatible state version, UI and session state, timers, queued inputs, fixture cursor, random state and asset references. |
| Verification | Expected facts, event sequence, canonical state fingerprints, selected screenshots and failure notes. |

Restore a checkpoint into a fresh offline generation. Recreate renderer resources and references, invalidate old handles and discard previous outputs. Exclude sockets, GPU handles, credentials and local data files from bundles. If a checkpoint is incompatible, report the reason and offer to replay from the original fixture. If fixture or data versions disagree, surface that mismatch before asserting visual equivalence.

Test paused control responsiveness, single steps, virtual delays, equal-tick ordering, held input across restore and timeout budgets. Repeat a scenario from a cold start, warm reset and midpoint checkpoint. Compare state at every pinned tick. Alter one input deliberately and verify that the report identifies the first differing tick and field. Confirm reset clears mutable state while keeping valid immutable assets warm.

## M4 — Rendering and diagnostics

- Capture matched frame pairs for login, selections, popups, text, server gumps, nested items and a known world scene. Compare software, Metal and optional C# reference captures under matched settings.
- Keep baselines keyed by data set, renderer, resolution, scale, locale and fixture. Start with exact comparison for deterministic software fixtures. Calibrate per-backend tolerances using repeated captures, document excluded regions and require review before updating expected images.
- Report changed pixel count, maximum channel difference, bounding box and before, after and difference files. Reject dimension mismatches unless the test explicitly requests scaling.
- Seed a missing texture, covered button, incorrect hue, clipped label and delayed reply. Verify the appropriate diagnostic identifies the affected control, asset or event. Keep temporal correlation distinct from a proven server response.
- Exercise dropped events, a slow inspector, capture backlog, crash recovery and renderer fallback. Verify bounded memory and continued client responsiveness.

### Proposed performance targets

These are initial measurement goals. No benchmark results are implied.

| Operation | Target |
| --- | --- |
| Warm local protocol round trip, excluding frame wait | Under 2 ms |
| Compact tree projection and serialization | Under 5 ms |
| Single element lookup | Under 1 ms |
| Selected game-state query | Under 2 ms |
| Input dispatch | Next eligible input phase |
| Cached capture retrieval | Under 5 ms |
| 640×480 software PNG capture | Under 20 ms |
| 640×480 Metal capture including readback and composition | Under 30 ms |
| Warm offline reset | Under 100 ms |
| Disabled automation | No listener, extra tree traversal or GPU readback |

Measure cold launch and CLI process startup separately from warm protocol latency. For each warm case collect at least 100 samples after warmup. Publish median, p95, worst case, sample count, machine, build mode, scene complexity, dimensions and backend. Measure frame wait, readback, composition, encoding, file I/O and transfer separately alongside total user-visible latency. Compare disabled, idle, observing and continuous-capture runs. Use measured baselines before choosing CI regression thresholds.

## M5 — Development workflow

Verify that an edit selects the affected scenarios, rebuilds once, launches the correct binary and recovers a compatible offline fixture. A failed build must preserve diagnostics and identify the last successful revision. When selection is uncertain, run the full suite. Isolate parallel workers by endpoint, profile, fixture state and artifact directory.

Start with rebuild and replay. Investigate resource reload only for assets whose ownership and cache invalidation can be verified. Test stale texture removal and a clean restart fallback. True live replacement of Blood code remains an open runtime question.

## Validation during implementation

Run blood check and blood test from the Blood workspace after source edits per [the workspace instructions](../../blood/AGENTS.md). Add protocol contract tests, a headless end-to-end suite and separate native smoke tests. Record which runs used a real data set, which used fixtures and which require Metal. Keep generated screenshots, local profiles and recordings outside tracked source unless explicitly reviewed as sanitized fixtures.
