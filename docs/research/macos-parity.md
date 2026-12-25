# BloodUO on macOS — parity with ClassicUO

[Roadmap](README.md) · [macOS performance and stability](macos-performance.md) · [Implementation checklist](implementation.md)

This is a backlog of macOS platform and integration gaps between the Blood client and the
ClassicUO C# client. It records work to evaluate; it is not an implementation plan or a
commitment to build every item.

The list comes from a source-level audit at commit `63049f9` against the C# tree under `src/`,
plus one headless offline smoke run. Items marked **needs hardware check** were found in code
but should be confirmed with a physical mouse, trackpad and real display before scoping fixes.
The `pkg/ui` and `pkg/gpu` dependencies are pinned by `blood/package.lock`; several fixes need
either upstream changes in `anomalyco/blood` or an adapter in `blood/packages/graphics`.

## Summary

| ID | Area | Priority | Impact | Main locations |
| --- | --- | --- | --- | --- |
| M1 | Right-click, control-click, extra mouse buttons | P0 | Cannot steer, target or open context UI with a normal Mac mouse/trackpad | `pkg/ui` AppKit host, `graphics/ui_window.blood`, `app/interactive.blood` |
| M2 | Modifier-only changes and mouse/wheel modifiers | P0 | Ctrl/Shift/Option gestures depend on a prior key event | `graphics/ui_window.blood`, `app/pipeline.blood`, `session/types.blood` |
| M3 | IME, dead keys, non-US layouts, multi-scalar text | P0 | Turkish and other layouts lose composed characters; no preedit display | `graphics/ui_window.blood`, `session/types.blood`, `session/maps_chat_ui.blood` |
| M4 | Retina rendering and cursor scale | P0 | 2× displays show logical-resolution content upscaled; blurry/offset cursors | `app/live.blood`, `graphics/ui_window.blood`, `graphics/native/uo_metal.m` |
| M5 | Borderless, fullscreen and maximize state | P0 | ClassicUO window options are approximated; native window changes desync state | `app/window_wiring.blood`, `client/game_controller.blood`, `session/window_wiring.blood` |
| M6 | Display-synchronized pacing and live resize | P0 | ProMotion/refresh changes unused; resize can stutter or flash | `app/live.blood`, `app/timing_tests.blood`, `pkg/ui` display link |
| M7 | Trackpad scroll precision and momentum | P1 | Inertial scrolling floods controls; no horizontal scroll or delta normalization | `graphics/ui_window.blood`, `app/live.blood`, `session/flows.blood` |
| M8 | App bundle, paths and lifecycle | P1 | CLI-only launch; settings land in the current working directory | `app/live.blood`, `app/bootstrap.blood`, `configuration/profile_manager.blood` |
| M9 | First-run setup and UO data directory | P1 | No native way to choose or change the UO install path | `app/main.blood`, `app/live.blood` |
| M10 | CoreAudio device and route handling | P1 | Bluetooth/48 kHz devices and sleep/wake can fail silently | `audio_engine/native/aud_coreaudio.c`, `app/audio.blood` |
| M11 | Native menus, context menus and editing services | P1 | Menu shortcuts/actions and right-click editing services are incomplete | `pkg/ui` menus, `app/live.blood`, `session/clipboard_ui.blood` |
| M12 | Screenshots and capture locations | P1 | Captures follow the working directory and omit cursor/drag state | `app/live.blood`, `graphics/README.md`, `implementation.md` |
| M13 | VoiceOver / accessibility export | P2 | Accessibility tree is not published to the host | `pkg/ui` a11y bridge |
| M14 | Automated Mac verification | P2 | Native behaviour is checked manually only | `tests/automation/native_smoke.py`, `docs/research/macos-performance.md` |

## P0 — Core Mac usability

### M1. Real right-click, control-click and extra mouse buttons

**Current.** Right-button steering, context clicks and target handling are implemented in the
session and scene layers, but the pinned `pkg/ui` AppKit host only pushes `EV_DOWN`/`EV_UP`
from `UiMetalView mouseDown:` (left button). In the event pump, `NSEventTypeRightMouseDown`,
`RightMouseUp` and `RightMouseDragged` are forwarded to `NSApp sendEvent:` rather than
translated into `HostEvent` inbox entries. Automation injects button events directly, so the
existing fixtures do not exercise the native path. **Needs hardware check.**

**Parity target.** ClassicUO receives left, right, middle, X1 and X2 buttons through SDL,
with control-click behaving like a secondary click on macOS. Right-click steering, context
menus and right-click double-click pathfinding all work with a physical mouse and trackpad.

**Work.**

- Push right-mouse and other-mouse down/up/drag events from the AppKit view with button
  identity and modifier flags, and translate Ctrl+left-click to a secondary click.
- Carry `PointerButton` through `WindowEvent`, `App5InputEvent`, `SessionInput` and plugin
  mouse dispatch, including middle and extra buttons.
- Add a native-window smoke check that posts a real click through the OS view hierarchy (not
  only the automation mailbox).

### M2. Modifier-only changes and mouse/wheel modifiers

**Current.** `UiWindowBackend.map_host_event` ignores `EV_MODS`, masks key modifiers to the low
four bits and drops the auto-repeat bit. `ButtonDown`, `ButtonUp` and `Wheel` carry no modifier
bits, and `App5InputEvent` / `SessionInput` mouse variants have no modifiers. Modifier state
is therefore updated only when a key event arrives, so holding Ctrl/Option/Shift and then
scrolling or clicking can use stale state. **Needs hardware check.**

**Parity target.** ClassicUO tracks `Keyboard.Alt`, `Ctrl` and `Shift` from every SDL event.
Ctrl+wheel zoom, Shift-click pathfinding, Alt-click look-at, modifier macros and Ctrl-drag item
placement work immediately after the modifier chord changes.

**Work.**

- Map `EV_MODS` into modifier state and pass `mods` on pointer and wheel events through the
  app pipeline into the UI/session input model.
- Preserve the repeat flag where key repeat matters for chat and text editing.
- Add regression tests for modifier-only press → click/wheel sequences and focus loss while a
  modifier is held.

### M3. IME, dead keys, non-US layouts and multi-scalar text

**Current.** `map_host_event` only handles `EV_TEXT` and takes the single scalar in `ev.b`.
`EV_PREEDIT` and `EV_COMMIT` are ignored, `SessionInput.TextInput` is a single `code_point: u32`,
and blooduo never calls `Window.set_ime_cursor`. The AppKit host enters its
`NSTextInputClient` path only when the IME cursor is active, so composed input is not
available, and a committed multi-scalar run cannot be represented. **Needs hardware check.**

**Parity target.** ClassicUO accepts full UTF-8 text input from SDL, including dead-key
composition, Option-character input on non-US layouts, IME candidate windows and committed
strings. Turkish layouts (for example `İ`, `ı`, `Ş`, `ş`, `Ğ`, `ğ`) must type correctly in
login fields, chat, books, server gumps and macro text.

**Work.**

- Route `Input.Preedit` / `Input.Commit` (UTF-8, with `composed`) into session text controls
  instead of reducing input to one scalar.
- Render preedit text and place the candidate window with `ui.ImeCursor` from the focused
  control's caret rectangle.
- Preserve multi-scalar commits and test dead keys, Option combinations, emoji and Turkish
  input in every text-entry surface.

### M4. Retina rendering and cursor scale

**Current.** Window resize events and `rt.width`/`rt.height` are logical point sizes. World,
login, UI overlay and perf Metal surfaces are allocated at those logical sizes and upscaled
by the native compositor on Retina displays. The graphics README already lists DPI-scale
resizes ("upload at physical pixels or scale scene") as pending work. Separately,
`app_sync_game_cursor` passes `controller.screen_scale` to `uo_metal_cursor_select` /
`load_game_cursor`; ClassicUO creates cursor surfaces with the full `dpiScale`
(`display scale × screen scale`), so cursor art and hotspots are not matched to backing scale.

**Parity target.** World and UI are crisp at native backing resolution on Retina displays,
follow display changes when a window moves between 1× and 2× screens, and cursors match
ClassicUO's DPI-scaled cursor art and hotspot.

**Work.**

- Separate logical layout coordinates from physical drawable pixel dimensions in the window
  geometry and Metal target creation.
- Recreate or resize Metal targets, overlay caches, glyph atlases and cursor images on backing
  scale changes and report the change through window geometry.
- Pass `controller.display_scale` (or `cursor_graphic_dpi`) into cursor scaling and verify
  hotspot placement at 1× and 2×.

### M5. Borderless, fullscreen and maximize state

**Current.** `WindowHost` exposes no borderless chrome or native maximize/restore. The window
runtime models those options with `SetLogicalSize` + `SetPosition` (and records rejected
effects), so Options → "Borderless window" and maximized restore produce a resized titled
window rather than ClassicUO's borderless/maximized behaviour. Native green-button zoom,
View → Enter Full Screen and Ctrl+Cmd+F bypass `SessionEvent.WindowFullscreen`, leaving
`GameController` and session state out of sync. `borders_retrieved` is never populated, so
border/position math assumes zero borders. Window size and maximized state are written by
`ses_window_finish_game` on scene unload; quitting while in-game does not update
`settings.window_size` or `settings.is_window_maximized` before `save_all_profile_state`.

**Parity target.** ClassicUO's window options (borderless, maximized restore, saved window
size/position) work natively, and user-driven window changes (titlebar zoom, full screen,
move/resize, quit) are persisted and reflected in option state.

**Work.**

- Extend the window host contract for borderless style and native zoom/maximize/restore, or
  document the deliberate divergence and remove misleading option state.
- Observe `NSWindow` fullscreen/zoom/resize notifications and sync them into the controller and
  session state (not only controller-initiated effects).
- Populate window border sizes and persist logical size, position, maximized and fullscreen on
  exit while in-game.
- Decide whether borderless should use a separate `NSWindow` style mask or an AppKit full-size
  content view.

### M6. Display-synchronized pacing and live resize

**Current.** `app8_live_run_window` polls with `wait_ms = 0`, renders, then sleeps a fixed
interval calculated from `--fps` (`app8_live_pace`). `pkg/ui` has a `CADisplayLink` path and a
synchronous live-resize path (`poll_window` / `presentWithTransaction`) that blooduo does not
use. On ProMotion displays the 60 Hz cap is timed by sleep rather than display refresh, and
interactive resize can present at stale sizes or stutter while AppKit runs its modal resize
loop.

**Parity target.** Stable pacing matched to the display refresh (or an explicit ClassicUO-like
FPS cap), smooth live resize, and no stale-size presentation. `docs/research/macos-performance.md`
already defines the benchmark scenarios for this.

**Work.**

- Drive presentation from a display link or refresh-rate source and keep the existing fixed-FPS
  cap as an option rather than the only clock.
- Adopt synchronous live-resize polling and presentation, including resize events during the
  AppKit tracking loop.
- Run the resize/fullscreen/Retina/ProMotion matrix on a baseline Mac and record frame pacing.

## P1 — Mac polish and parity

### M7. Trackpad scroll precision and momentum

**Current.** `UiWindowBackend.map_host_event` discards scroll precision, phase and momentum
bits from `HostEvent.mods`; `App5InputEvent.MouseWheel` reduces scroll to `up: dy > 0`; the
non-interactive session path sends `x: 0, y: 0`. Precise trackpad deltas and horizontal scroll
are not normalized, so momentum events can flood journal, skills, map and container scroll
areas.

**Parity target.** Wheel and trackpad scrolling feel controlled in ClassicUO style: discrete
mouse steps and precise trackpad deltas both map predictably, horizontal scrolling works where
the UI supports it, and momentum does not overshoot.

**Work.**

- Preserve precise/phase/momentum metadata from the host and accumulate deltas in the app
  before emitting discrete scroll actions.
- Send the actual pointer position with wheel input in all paths and decide how momentum
  events are throttled.
- Keep Ctrl+wheel zoom working once M2 is fixed; consider an optional pinch/Cmd+wheel binding
  if Mac conventions warrant it.

### M8. App bundle, paths and lifecycle

**Current.** The client is launched from a terminal (`blood run classicuo.app.main -- ...`);
there is no `.app` bundle, `Info.plist`, icon, signing or notarization. Settings and profiles
are rooted at `.` (`session.configure_profile_storage(".", ...)`, `ProfileManager.new(".", ...)`),
which generated `blood/settings.json` and `blood/Data/Profiles` inside the working tree during
the smoke run. The Dock reopen event (`EV_REOPEN`) is not mapped by `UiWindowBackend`.

**Parity target.** A double-clickable, signed Mac application with a sensible app menu,
standard file locations, and predictable lifecycle. ClassicUO ships a Mac launcher/app bundle
with its own icon and UO data setup.

**Work.**

- Package a release `.app` with an app icon, bundle identifier, `Info.plist`, minimum macOS
  version and a clear Intel/Apple Silicon support decision (the current toolchain targets
  macOS 15+ arm64 while ClassicUO also ships x64).
- Move settings, profiles, logs and screenshots to `~/Library/Application Support/BloodUO/`
  (or another documented location), migrate old `./settings.json` / `Data/Profiles` data, and
  remove cwd dependence from `live.blood` and `bootstrap.blood`.
- Map `EV_REOPEN` to restore/focus the main window and define Dock/Cmd+Q/close behaviour
  consistently.
- Sign and notarize for Gatekeeper, and document first-launch expectations.

### M9. First-run setup and UO data directory

**Current.** When no UO installation is configured, the client logs `data directory not found`
or `UO data directory ... is required` and exits. There is no native folder picker, welcome
screen or Options control for `ultimaonlinedirectory`. ClassicUO's launcher prompts for the UO
install path on first run.

**Parity target.** A new Mac user can point the client at their UO installation without editing
JSON or remembering a CLI flag.

**Work.**

- Add a first-run or missing-data screen/native `NSOpenPanel` flow and an Options entry to
  change the UO data directory.
- Validate the selected directory using the existing asset inspection path and persist the
  result in settings.
- Show actionable errors in-window instead of console-only failures when validation fails.

### M10. CoreAudio device and route handling

**Current.** `audio_engine/native/aud_coreaudio.c` opens an `AudioQueue` on the default output
device with fixed 44.1 kHz stereo PCM16 and two 512-frame buffers. There are no listeners for
default-output/device changes, route changes, interruptions or sleep/wake, and no sample-rate
adaptation. When native output fails, `AudioEngineAdapter` falls back to the memory backend and
only reports the reason in runtime metrics/logs.

**Parity target.** Sound and music stay healthy across AirPods, display speakers, 48 kHz
devices, hot-plugging and sleep/wake, and failures are visible to the user.

**Work.**

- Register for default-device and route-change notifications, rebuild or restart the queue,
  and adapt to the device's nominal sample rate.
- Handle sleep/wake and audio interruptions without counting recovery as sustained underruns.
- Surface audio backend/device fallback in logs, perf output and ideally the options UI.
- Test with Bluetooth, 48 kHz output, hot-plug and a long idle session.

### M11. Native menus, context menus and editing services

**Current.** `pkg/ui` installs generic App/Edit/View/Window menus, but the game view does not
implement the responder actions (`cut:`, `copy:`, `paste:`, `selectAll:`, `undo:`, `redo:`) the
Edit items target. Blooduo handles Cmd shortcuts through its own key routing and its session
clipboard, which covers chat/login/server-gump `StbTextBox` cases, but standard menu actions
and right-click context menus are not consistently backed across books, inspector, macro and
label editors. Clipboard read/write is also implemented separately in `uo_metal.m` and the
`pkg/ui` host clipboard API.

**Parity target.** Standard Mac text-editing affordances work wherever text is editable, and
the menu bar exposes game-relevant commands (Options, Screenshot, Full Screen state, About)
with the app named BloodUO.

**Work.**

- Back the Edit menu and right-click context menus with real text-editing actions for all
  editable controls, or explicitly limit and document which editors support them.
- Audit clipboard handling (copy/cut/paste/select-all/undo/redo, password-field restrictions,
  multi-line normalization) across every text surface.
- Unify clipboard access on one host API and add BloodUO-specific menu items and app naming.

### M12. Screenshots and capture locations

**Current.** PrintScreen writes under `./Data/Client/Screenshots`, which shares the cwd problem
in M8. The implementation checklist still has open items for capturing the game cursor,
drag/targeting indicators and masking sensitive regions before export (`implementation.md`
items 59 and 66). Captures are also logical-resolution on Retina until M4 is fixed.

**Parity target.** Screenshots land in the standard user data folder, match what is on screen
(including cursor/indicators where enabled), and never leak password or credential pixels
through automation exports.

**Work.**

- Move screenshot output under the resolved application data directory and make the path
  configurable.
- Add cursor/drag/targeting capture options and document their defaults.
- Finish the redaction/masking checklist before enabling automated capture export of login
  states.

## P2 — Quality and verification

### M13. VoiceOver and accessibility export

**Current.** `pkg/ui` exposes `Window.push_a11y` / `Window.flush_a11y`, but blooduo never
publishes its normalized UI tree to the native accessibility bridge, so VoiceOver sees an
opaque game window.

**Work.** If Mac accessibility is a goal, project the existing automation tree (roles, names,
bounds, actions) into `pkg/ui` accessibility nodes and add a VoiceOver smoke script. This is a
stretch goal relative to ClassicUO parity.

### M14. Automated Mac verification

**Current.** `tests/automation/native_smoke.py` is a manual script requiring Python 3.11+ and
Pillow (the development machine in this audit only had Python 3.9). The macOS performance
document states that hardware-dependent scenarios (long Metal/Retina/ProMotion/sleep sessions)
are defined but not run on a baseline Mac, and there is no macOS native CI job for blooduo.

**Work.**

- Add a macOS runner job or documented local command that runs `blood check`/`blood test` and
  the native window smoke tests.
- Script the scenarios defined in [macos-performance.md](macos-performance.md): resize,
  fullscreen, 1×/2× display move, 60/120 Hz pacing, minimize/resume, audio route change and
  quit-while-in-game persistence.
- Record a manual pre-release checklist for physical pointer, trackpad, keyboard-layout and
  VoiceOver checks that automation cannot cover.
