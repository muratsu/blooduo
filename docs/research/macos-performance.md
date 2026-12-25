# BloodUO on macOS — performance and stability

**Start with game time and audio.** Both depend on how often the client draws a frame. Fixing those dependencies should make movement, timers and sound more consistent across Macs. Measure the cost of rendering before committing to a UI rewrite.

This review covers the Blood client on Apple Silicon. The findings come from source inspection. No native benchmarks were run. The figures below are calculations and proposed targets, and the ranking of rendering work is provisional.

## Implementation status

The findings in this document have been addressed in code and deterministic tests:

- **Live timing (`app/live.blood`, `session/flows.blood`, `session/session.blood`)**: live ticks use monotonic elapsed time with fractional-millisecond carry, bounded 250 ms catch-up, explicit focus/sleep resync and no stale-walk burst on resume; offline fixtures keep whole-millisecond deterministic stepping. Presentation interpolation state/API is available on `Session`.
- **Audio (`audio_engine/`, `app/audio.blood`)**: live output is produced from elapsed time at 44.1 kHz (independent of 30/60/120 FPS), uses a bounded rolling-memory fallback and prefers CoreAudio for interactive macOS sessions; fallback reasons, queue depth, underruns, rejected/dropped bytes and callback underrun metrics are reported.
- **Metal (`graphics/metal_backend.blood`, `graphics/native/uo_metal.m`, `app/live.blood`, `app/interactive.blood`, `app/world.blood`)**: vertex buffers are pooled/reused with command-buffer completion tracking; draw/encode/buffer-allocation counters and runtime-gated `os_signpost` intervals (`com.blooduo.metal` / `render`) are exposed. All macOS window, live, render-demo and headless CLI rendering now goes through Metal: world, login/character screens (fit-scaled), in-game UI overlays and the perf HUD are separate IOSurface layers (windowed) or offscreen Metal targets (headless) with no CPU software fallback; PNG capture/debug readback is deferred and explicit only.
- **UI/world rendering (`ui_renderer/overlay.blood`, `app/interactive.blood`, `graphics/ui_window.blood`, `uo_renderer/`)**: interactive UI and login screens render directly through Metal command streams (`UiOverlayCache.render_gpu`) with unchanged overlay reuse via state digest; software backends in UI/world renderers are lazily allocated only for deterministic headless tests; static map chunks have a bounded revision-aware cache; per-frame sprite/gump clones and redundant sorts were removed while preserving output order.
- **Baseline metrics and regression suite (`app/perf.blood`, `app/live.blood`, `app/bootstrap.blood`, `tools/blooduo/performance.py`, `tests/automation/performance/`)**: frame quantiles (p50/p95/p99/worst), >33 ms counts, active work vs pacing sleep, draw/upload/cache/audio/readback/input-latency counters, `--perf-overlay`, `--perf-json`, automation `DebugObservation.perf`, and seven native/windowed scenario definitions with threshold evaluation and CI-safe headless commands are implemented.
- **Display-synchronized pacing and live resize (`app/live.blood`, `app/interactive.blood`, `app/bootstrap.blood`, `graphics/ui_window.blood`; `app/timing_tests.blood`, `graphics/window_tests.blood`)**: windowed loops pace from host `CADisplayLink` `EV_TICK` timestamps by default with pure refresh estimation, missed-tick/deadline handling, 16 ms bounded waits, no-display FPS fallback, and an explicit fixed-FPS cap (`--pacing fixed` / `--fps`); `UiWindowBackend.poll_events_live` drives `pkg/ui`'s synchronous modal live-resize relayout/presentation (`PRESENT_SYNC_TX`) and emits trailing resize updates so app/Metal surfaces render at the current logical size. Windowed runs log a `pacing:` summary for baseline recording; the resize/fullscreen/Retina/ProMotion matrix still needs a hardware run on a baseline Mac.

Hardware-dependent measurements (long windowed Metal/Retina/ProMotion/8-hour sessions) still require running the defined automation scenarios on a baseline Mac; they are not executed by the deterministic CI suite.

## Implementation order

| Priority | Work | Expected benefit | Estimated effort |
| --- | --- | --- | --- |
| P0 | Capture a repeatable native baseline | Identify slow frames and verify fixes | Medium |
| P0 | Separate game time from presentation | Keep timers and movement consistent under load | Medium |
| P0 | Bound audio memory and feed CoreAudio independently | Prevent sustained memory growth and audio dropouts | Low to medium |
| P1 | Reuse Metal vertex buffers and batch compatible draws | Reduce allocation and encoding overhead | Medium |
| P1 | Cache UI rendering and uploads, then evaluate GPU rendering | Reduce work at Retina resolutions | Medium to high |
| P1 | Profile world traversal, sorting and asset loading | Reduce hitches during movement and teleporting | Medium to high |
| P1 | Test input, display pacing and scaling | Improve targeting, dragging and smoothness | Medium |
| P2 | Automate extended native sessions | Catch leaks and lifecycle regressions | Medium |

## 1. Establish a native baseline

Use an optimized ARM64 build with real game data. Record the commit, compiler version, Mac model, macOS version, power mode, display refresh rate, window size in points, drawable size in pixels, FPS cap and active audio backend. Keep these fixed for comparisons.

Verify that the [window loop](../../blood/packages/app/live.blood#L2755) logs `gpu: native Metal world renderer active` and stays on Metal in game. Omit `--record` because it bypasses GPU setup. Disable automation layer capture during timing runs because it can [read the world back to the CPU](../../blood/packages/app/live.blood#L2097). Check screenshots in separate runs.

Add a toggleable overlay and export the same counters for automated tests. Use Instruments signposts around input, simulation, world preparation, UI rasterization, upload, Metal encoding and presentation. Measure GPU execution separately from CPU submission.

- Report median, p95, p99 and worst frame intervals, plus counts above 33 ms. Separate active work from pacing sleep.
- Track draw calls, visible objects, texture uploads, bytes uploaded, cache hits, allocations, resident memory and GPU readbacks.
- Track audio queue depth, callback underruns and rejected writes separately. Record the time from an input event to the first presented frame reflecting it.
- Run each route at least three times. Compare cold starts and warm caches separately. Measure instrumentation overhead with the overlay hidden.

## 2. Keep game time independent of FPS

The [live loop](../../blood/packages/app/live.blood#L1892) passes `1000 / configured FPS` to the session on every frame. The [session clock](../../blood/packages/session/flows.blood#L370) converts that value to whole milliseconds before adding it to `now_ms`.

At a 60 FPS cap, each tick credits 16 ms. Even at 60 actual FPS the clock advances only 960 ms per second. At 30 actual FPS it advances 480 ms. The same clock drives UI updates, lifecycle actions, world updates and movement logic. [Inactive pacing](../../blood/packages/app/live.blood#L2456) can stretch the gap between frames to 217 ms.

Use monotonic elapsed time for live deadlines and carry fractional time across ticks. Give simulation a bounded catch-up budget after stalls, interpolate movement for presentation and handle sleep or resume explicitly. Keep deterministic stepping for offline fixtures. Once timing is independent, evaluate display-synchronized presentation against the current [sleep-based pacing](../../blood/packages/app/live.blood#L2444).

**Acceptance test.** Replay the same timed walk and effect sequence at 30, 60 and 120 FPS. Inject a stall, change focus and restore the window. Compare elapsed game time, movement, effect expiry and ping scheduling against the same reference clock. Verify that resume never produces a burst of stale movement commands.

## 3. Fix audio production and retention

The [live audio pump](../../blood/packages/app/live.blood#L1903) requests 512 audio frames per game tick. The [adapter](../../blood/packages/app/audio.blood#L304) uses [44,100 Hz stereo](../../blood/packages/audio_engine/types.blood#L28).

| Actual game FPS | Audio frames produced per second | Difference from 44,100 |
| ---: | ---: | ---: |
| 30 | 15,360 | −28,740 |
| 60 | 30,720 | −13,380 |
| 120 | 61,440 | +17,340 |

The [default backend](../../blood/packages/app/audio.blood#L115) is memory. Each [memory write](../../blood/packages/audio_engine/backend.blood#L75) appends PCM to a continuous buffer and stores a second copy as a chunk. At 60 ticks per second, 512 frames × 4 bytes × 2 copies × 60 × 3,600 yields **843.75 MiB per hour** of retained sample data if all writes succeed. This excludes allocator overhead and includes mixed silence.

Prefer CoreAudio for interactive Mac sessions. Feed a bounded ring buffer according to device consumption, independently of rendering. If native output fails, report the fallback and discard or bound live samples. Keep full PCM capture available for explicit tests and exports.

**Acceptance test.** Play continuously at each FPS cap, minimize the window and force a native device failure. Check that the live buffer stays bounded, playback remains continuous while enabled, and [callback underruns](../../blood/packages/audio_engine/native.blood#L105) and dropped writes stay at zero during normal playback.

## 4. Optimize the measured rendering costs

| Area | Evidence | First experiment |
| --- | --- | --- |
| Metal draws | [Triangle submission](../../blood/packages/graphics/native/uo_metal.m#L949) creates a vertex buffer per call. | Reuse a ring of buffers with completion tracking. Compare allocations and CPU encoding time before increasing batch size. |
| Interactive UI | The client [renders a software overlay](../../blood/packages/app/interactive.blood#L1433) and [uploads or replaces the image](../../blood/packages/graphics/ui_window.blood#L214). | Reuse unchanged overlays, then update dirty regions. Measure with zero, five and twenty open gumps. |
| World | The renderer [sorts sprites](../../blood/packages/uo_renderer/render.blood#L1307) and [clones and sorts gumps](../../blood/packages/uo_renderer/render.blood#L1886). | Measure sorting, allocation, decode time and cache misses on a fixed route before changing data structures. |

A full 2560 × 1440 RGBA overlay contains 14.06 MiB. Replacing it 120 times per second represents 1.65 GiB/s of pixel data. Actual memory traffic depends on the upload implementation. If caching leaves UI work over budget, move gumps, glyphs, cursors and tooltips to Metal in stages. Compare blending, layering, clipping and hit testing against software output.

If traversal dominates, cache static terrain and building geometry by map chunk. Keep mobiles, equipment, spell effects and lighting dynamic. Prefetch nearby chunks, bound cache memory and invalidate changed map data. Preserve painter order when batching and keep [GPU readback deferred](../../blood/packages/graphics/native/uo_metal.m#L739).

## 5. Native gameplay regression suite

Extend the [automation framework](../../tools/blooduo/README.md) with the following scenarios. Use deterministic headless runs for correctness and windowed Metal runs for frame pacing, input, audio and memory measurements.

| Scenario | Check |
| --- | --- |
| Idle for 60 minutes, then play for eight hours | Memory growth after warmup, audio retention, crashes and hangs |
| Run through Britain, then teleport repeatedly | Cold and warm frame times, texture eviction and loading stalls |
| Display 100 mobiles with continuous spell effects | Animation cost, draw calls, ordering and GPU time |
| Open 20 gumps, scroll the journal and drag inventory | Overlay upload cost, click accuracy and input latency |
| Target objects, double-click, hold right-click to move and use modifier keys | Missed clicks, stuck keys and movement after focus loss |
| Resize, toggle fullscreen and move between Retina and standard displays | Logical coordinates, pixel scaling, surface rebinding and GPU fallback |
| Switch between 60 Hz and ProMotion, then minimize and resume | Presentation intervals, background CPU use, network timers and audio continuity |

## Proposed release targets

Choose and record a baseline Mac and resolution before enforcing these targets. Start with stable **60 FPS under heavy load** and aim for **120 FPS during normal play** on supported displays. The corresponding frame budgets are 16.67 ms and 8.33 ms.

Track the share of frames exceeding each budget and investigate every recurring hitch above 33 ms. Aim for no sustained memory growth on repeated warm routes, no unexpected GPU readbacks or CPU fallbacks, no audio underruns during normal playback and no crashes or hangs during the eight-hour run. Publish baseline and post-change results together so improvements can be reproduced.
