# Runtime and protocol design

[Roadmap](README.md) · [Checklist](implementation.md) · [Test plan](testing.md)

## Where to integrate

| Existing Blood code | Change to plan |
| --- | --- |
| [App entry](../../blood/packages/app/main.blood) and [CLI pipeline](../../blood/packages/app/pipeline.blood) | Parse debug configuration alongside current options. Keep existing launch modes and exit codes working. |
| [Interactive loops](../../blood/packages/app/interactive.blood) | Share a command pump between app11_live_run_headless and app11_live_run_window. Reuse login scaling, event routing and overlay creation. |
| [Live runtime](../../blood/packages/app/live.blood) | Queue input through app8_live_apply_event. Publish frame observations during execution. Preserve app8_live_finish and existing shutdown recording behavior. |
| [Login UI](../../blood/packages/login_ui/login_ui.blood) and [builders](../../blood/packages/login_ui/build.blood) | Inspect LoginUi.ui before entering the world. Attach semantic keys when constructing controls. |
| [Session UI](../../blood/packages/session/ui.blood) | Reuse UiControlSnapshot, Session.ui_snapshot, ui_hit_test, world_hit_test and the player and entity accessors. Export selected fields only. |
| [UI model](../../blood/packages/ui/types.blood) and [drawing](../../blood/packages/ui_renderer/render.blood) | Match actual control kinds, pages, draw order and clipping. Preserve logical parentage for composite controls. |
| [World stage](../../blood/packages/app/world.blood), [world renderer](../../blood/packages/uo_renderer/render.blood) and [Metal backend](../../blood/packages/graphics/metal_backend.blood) | Expose requested readback through the renderer and stage. Pair the result with the exact overlay used for presentation. |
| [Interactive tests](../../blood/packages/app/interactive_tests.blood) | Extend the existing loopback, click, resize, popup, headless and PNG cases with the external protocol. |

Keep protocol types, selectors, projections, request validation and comparison logic in a proposed blood/packages/automation package. Wire concrete runtime access in blood/packages/app/debug.blood. The app owns mutable session, renderer and transport state. Avoid importing the app back into automation. Register new Blood packages in [workspace.blood](../../blood/workspace.blood).

Place the CLI and MCP adapter under tools/blooduo, with fixtures and scenarios under tests/automation. Choose the adapter language after measuring startup time and checking local packaging support. A long-lived connection should be available to avoid starting a process for every command.

## Launch and discovery

The first manual trial can reuse the existing command with a proposed debug flag. Start in the Blood workspace and obtain secrets from a protected local profile or enter them through the UI.

```sh
cd blood
blood run classicuo.app.main -- \
  --interactive --window --debug-server \
  --connect play.aut2a.com.au:2593 \
  --data-dir "$HOME/Downloads/Ultima Online Classic" \
  --client-version 7.0.60.0 \
  --width 640 --height 480 --timeout 7200
```

Replace --window with --headless for a live software-rendered client. **Headless specifies presentation. It can still connect to a real server.** Keep offline fixtures as the default for tests. Use explicit live profiles for manual shard checks. Preserve ordinary --record semantics independently of the new capture flag.

Proposed shortcuts after profiles are available:

```sh
blooduo launch --profile local --headless
blooduo sessions
blooduo --session client-1 status
blooduo --session client-1 capabilities
blooduo --session client-1 stop
```

Use one private discovery record per client with session ID, PID, endpoint, startup nonce, mode and protocol version. Verify identity during handshake to handle PID reuse. If multiple clients are running, require an explicit target. Clean up on exit and expire stale records only after checking the endpoint.

Prefer an owner-only local socket. Verify Blood's support for nonblocking accept, read, write and deadlines in a small prototype. If necessary use a loopback listener on an ephemeral port with a random per-session token exchanged through a private file. Never listen on a public interface. Keep the game connection and debug transport separate. A stdio adapter must keep diagnostic output separate from JSONL.

## Protocol contract

Use UTF-8 JSON Lines with one object per line. Negotiate protocol and capabilities on attach. Keep identifiers that could exceed JavaScript's safe integer range as strings. The following exchange illustrates a click followed by an observation in a fixture.

```jsonl
{"v":1,"id":"r1","method":"ui.snapshot","params":{"compact":true}}
{"v":1,"id":"r1","ok":true,"frame":81,"revision":9,"result":{"screen":"login","nodes":[{"ref":"e6","key":"login.submit","role":"button","name":"Login","actions":["click"]}]}}
{"v":1,"id":"r2","method":"ui.click","params":{"ref":"e6","after":{"wait":{"screen":"server-selection","timeoutMs":3000},"observe":["ui","image"]}}}
{"v":1,"id":"r2","ok":true,"frame":85,"revision":10,"result":{"applied":true,"screen":"server-selection","ui":{"nodes":[{"ref":"e9","role":"row","name":"Test shard"}]},"image":{"artifact":"shot-85","width":640,"height":480}}}
{"v":1,"id":"r3","method":"ui.click","params":{"ref":"e6"}}
{"v":1,"id":"r3","ok":false,"frame":85,"error":{"code":"STALE_REF","phase":"resolve","applied":false,"hint":"Refresh ui.snapshot and select a current node."}}
```

- Distinguish request IDs, simulation ticks, frame IDs, tree revisions, event cursors and session generations. A stationary tree can span many frames.
- Enforce maximum line length, nesting, batch size, output bytes, queue depth, wait deadlines and retention. Advertise limits in capabilities. Test slow clients and malformed requests.
- Validate a batch before dispatch. Execute its steps in order, stop at the first failed step by default and return completed results. Earlier clicks cannot be rolled back. Never blindly retry an action after a timeout.
- Report failure phase, applied state (true, false or unknown), current screen, candidate references and recovery hint. Include errors for ambiguous selectors, blocked targets, missing capabilities, expired artifacts, busy queues and incompatible replay versions.
- Stream events with monotonically increasing sequence numbers, request correlation when known and a count of dropped records. A client can request changes since a cursor or resynchronize with a full snapshot.
- Store large frames as short-lived artifacts in a private run directory. Return an opaque handle and metadata. Let the CLI save retrieved bytes to its chosen destination. Reject arbitrary server-side file reads and writes.
- Enforce read-only permissions on the server for every method, including nested actions, lifecycle, time control and replay. Validate selectors and state paths as data. Do not expose arbitrary code execution.

## Dispatch and observation

1. Read and validate requests without blocking rendering or network processing. Enqueue bounded work. Keep the game thread as the only writer of runtime state.
2. At a documented input boundary, combine queued commands with window events in a deterministic order. Resolve targets against current geometry immediately before dispatch.
3. Feed normal input events into the existing app router. Run the regular login or game handlers, session update and relevant network processing. Track held inputs by controller.
4. Evaluate waits incrementally as updates arrive. A pending wait must allow status, cancellation and network progress. In paused offline mode keep the control pump active.
5. At the render boundary, freeze requested state and geometry for that frame. Capture only requested layers. Publish a coherent observation once rendering succeeds. Report unavailable pixels explicitly on failure.
6. Encode and write immutable captures outside the time-sensitive path where supported. Bound pending work and release resources promptly. On disconnect release only automation-owned inputs.

## Semantic UI and input

Project the actual active tree. Include login, shard and character selection, all creation pages, popups, client windows, server gumps, context menus, tooltips, chat, inventory and the world viewport. Track unsupported or custom drawn regions in the coverage audit. Add semantic providers for interactive regions outside the ordinary control tree. Keep decorative nodes inspectable in full mode.

| Node fields | Meaning |
| --- | --- |
| ref, key, parent, children, generation | Opaque instance identity, stable semantic path and ancestry. Never expose a recycled vector index as a durable handle. |
| role, kind, name, description, origin | Semantic role, underlying control, human label and local constructor or server layout metadata. |
| bounds, screenBounds, clip, point, layer, page | Logical and physical geometry, visible region, validated input point and stacking context. |
| visible, enabled, focused, hovered, checked, selected, editable, value | Effective state after ancestry and page rules. Use explicit unknowns for unavailable fields. |
| actions, actionable, reason, blockedBy | Supported operations and the current reason an operation is unavailable. |
| gump, serial, buttonId, graphic, hue | Optional game-specific identifiers for debugging and scoping dynamic controls. |

Prefer explicit semantic keys for built-in controls. For server gumps scope the control by owning gump instance, page, entry or button ID and occurrence if needed. Use localized text or adjacent labels where reliable. Flag uncertain names in the audit. Avoid guessing a meaning for unknown artwork. Persist stable selectors in scenarios and resolve fresh references at runtime.

Use the same fit rectangle and inverse transform as app11_login_map_point for the 640×480 login surface. Clip to ancestors, active page and viewport. Reject letterbox regions. For irregular artwork test candidate points through the actual hit tester. A hit on a child label is valid only if normal routing reaches the intended owner. Return the blocker if no point works. Never fall back silently to direct activation.

```sh
blooduo snapshot --compact
blooduo find --role button --name Login
blooduo inspect @e6
blooduo why @e6
blooduo click @e6
blooduo wait --screen character-selection --timeout 5s
blooduo dblclick --role row --name Example
blooduo state player --json
blooduo pick 320 240
blooduo screenshot --annotate --output /tmp/blooduo-ui.png
```

These are independent command examples. Obtain references from the current snapshot. Scope ambiguous rows to their parent. A click verifies reachability, while activate deliberately calls a supported semantic handler such as Session.ui_activate_control. Only the normal click verifies the user's pointer path.

## Capture fidelity and privacy

Software capture should retain the requested composited SoftwareFrame before shutdown. For Metal, app8_live_gpu_window_frame presents the world surface and app11_interactive_overlay_only together. The successful native path can bypass last_frame. Verify which Metal texture corresponds to the presented world and expose on-demand readback through UorWorldRenderer. Combine the matching UI with the same alpha, color, scaling and clipping rules as the presenter, or capture the final composite if available. Never serve an older software frame as the current native image.

Report backend, frame, layer, format, dimensions, scale, cursor policy and whether fallback occurred. Reject unsupported layers explicitly. Handle resize, minimized windows, missing textures, asynchronous GPU completion and renderer failure. Validate that capture leaves the next frame and input unchanged. Keep overlays for annotations separate from raw observations.

Project safe fields from login state. Session includes credential accessors and LoginUi holds the password. Exclude secrets at the source from tree text, diffs, command echoes, typed key history, error messages, recorded events, logs and reports. Mask password pixels before all exports, including raw frames. If masking cannot be guaranteed, withhold the affected capture. Treat account, chat and world data as private. Keep generated profiles, recordings and artifacts local and excluded from version control.

## Agent and developer clients

Expose game_launch, game_status, game_observe, game_inspect, game_action, game_wait, game_screenshot, game_state, game_events, game_time, game_checkpoint, game_replay, game_test and game_stop as thin MCP wrappers. Generate CLI help and tool schemas from the same command definitions. Return compact text by default, JSON on request and image content only when useful. Document a snapshot → inspect → act → verify → capture-on-failure loop in the agent skill.

If the dashboard is built, use the same session permissions and subscriptions. Highlight a selected tree node on its matching frame and allow inspection of the event timeline. Require local authentication, restrict browser origins and make write controls explicit. Keep the CLI usable without the dashboard or MCP.
