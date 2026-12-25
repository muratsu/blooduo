# classicuo.app

Runnable end-to-end integration for the ClassicUO Blood port: CLI parsing/configuration,
headless simulation, real UO data loading, `classicuo.audio_engine` playback, `TcpNetClient`
transport encryption, `classicuo.session.Session` packet/login/game flows, and rendering through
`classicuo.uo_renderer.UorWorldRenderer`; rendering requires a usable UO data set (no synthetic placeholder frames).

## Modes and flags

- `--self-check` — headless subsystem simulation without UO data files.
- `--render-demo` / `--world-demo` — render representative frames to PNG through the real
  `UODataSet` + `uo_renderer` world pipeline (requires a data directory with map/art files).
- `--window` / `--headless` — present frames through native Metal in a window or offscreen PNG output.
  Rendering never falls back to CPU software frames: the world, UI overlay and perf HUD are separate
  Metal surfaces composited by the native window (or read back explicitly for PNG/automation capture).
- `--frames N`, `--output PATH` — frame count and PNG output path.
- `--data-dir PATH` — load/inspect a UO installation (`UODataSet`); live and render pipelines use
  `UorWorldRenderer` when map+art are available.
- `--client-version VERSION` — ClassicUO client version (default `7.0.0`); selects packet table,
  protocol flags, and the version-calibrated encryption scheme.
- `--no-encryption` — force the plaintext transport path (including legacy protocol-0 versions).
- Default launch starts the live interactive client in a native Metal window (1280×800, no
  implicit timeout). `--headless` forces offscreen runs; automation (`--debug-server`) stays
  offscreen unless `--window` is explicit.
- `--live`, `--connect HOST:PORT`, `--timeout SEC`, `--record PATH` — live TCP session, paced
  frame loop, PNG recording, graceful shutdown. `--timeout 0` (default) has no session deadline.
- `--interactive` — live client with the interactive login/server/character/creation and
  in-game server-gump UI (implies `--live`; use `--width 640 --height 480` or larger for the
  fixed 640x480 login gumps). The TCP socket connects immediately but `Session.connect` waits
  for the login form submit; auto-login and `--create-character` fast paths remain for
  non-interactive `--live`.
- `--playground` — offline interactive gump playground: stages a demo world without login,
  shows a black backdrop and cycles every ported gump under `blood/packages/gumps` using the
  Prev/Next shell buttons or Left/Right arrow keys. Each gump opens centered with representative
  sample state and uses the normal input routing.
- `--profile PATH`, `--settings PATH`, `--username`, `--password`, `--ip`, `--port`, `--fps`,
  `--pacing auto|display|fixed` — `--fps` is an explicit fixed-FPS cap; window pacing defaults to
  display-synchronized refresh pacing in `auto` mode unless `--fps` or a non-default configured FPS
  requests the fixed cap.

## Application data, paths and lifecycle

User state is rooted outside the working tree. The resolved app data root is:

| Platform | Default root |
| --- | --- |
| macOS | `~/Library/Application Support/BloodUO/` |
| Linux | `$XDG_DATA_HOME/BloodUO/` or `~/.local/share/BloodUO/` |
| Windows | `%APPDATA%\BloodUO\` or `~/AppData/Roaming/BloodUO/` |

Set `BLOODUO_DATA_ROOT` to override the root (tests, portable installs and the
automation harness use this). `BLOODUO_DATA_DIR` still means the UO assets
directory and is not used for app state. Explicit CLI paths win over defaults:
`--settings`, `--profile` and `--profiles-dir` keep their historical cwd-relative
behavior when given relative paths, while app-managed state uses the data root.

Under the root the layout matches the previous executable-relative layout:

- `settings.json` — default settings file (unless `--settings` is supplied)
- `Data/Profiles/` — character profiles, `globalprofile.json`, `default.json`,
  `lastcharacter.json`, macros and gumps
- `Logs/Network/packets.log` — default `--packetlog` destination
- `Data/Plugins/` — plugin resolution root
- `Data/Client/Screenshots/` — `PrintScreen` captures
  (`screenshot_<timestamp>.png`)

At startup `build_config` best-effort migrates legacy cwd-rooted `./settings.json`
and `./Data/Profiles/` into the resolved root. Missing files are copied; existing
destination files are never overwritten; source files are left in place so the
copy is safe and repeatable. The resolved root is reported in help and used by
`live.blood`/`bootstrap.blood` for profile storage, global/last-character reads,
plugins, packet logs, screenshots and settings persistence (no cwd dependence).

### Dock, Cmd+Q, close and reopen

`UiWindowBackend` maps `ui.engine.HostEvent` kinds into `WindowEvent`s. Kind 19
(`ui.EV_REOPEN`) becomes `WindowEvent.Reopen { has_visible }` where `has_visible`
reflects the host's `a`/`mods` visible-window state. `EV_QUIT` with the
`ui.QUIT_APP` modifier maps to `WindowEvent.Quit` (Cmd+Q / Dock Quit); a plain
window-close event maps to `WindowEvent.Close`. Both stop the app loop and run
the normal shutdown path (`app8_live_finish` / `Session.save_all_profile_state`),
which persists profile, gumps, macros, last character and settings when quitting
from in-game or the login screen. `Reopen` restores/focuses the main native
window (`UiWindowBackend.restore_focus`) without closing the client and focuses
plugin input handling; the login and in-game interactive paths and the
non-interactive live loop all handle it. The app menu is the standard macOS
application menu supplied by the `NSApplication` bundle (`NSPrincipalClass`).

### macOS `.app` packaging, signing and first launch

`packages/app/macos/package_app.sh` builds a release binary and assembles
`BloodUO.app` with `macos/Info.plist` (bundle id `com.blooduo.app`, display name
`BloodUO`, minimum macOS `15.0`, `LSArchitecturePriority` arm64) and an
`AppIcon.icns` generated by `macos/make_icon.py` (or supplied with `--icon`).
No binary icon asset is committed. The release decision is **macOS 15+ arm64
(Apple Silicon)** to match the current Blood toolchain; ClassicUO's Intel x86_64
builds are not part of the default release (an x64 slice can be built with a
matching toolchain, but the script warns and does not notarize it).

```sh
# from the repository root; needs ~/.blood/bin on PATH
export PATH="$HOME/.blood/bin:$PATH"
blood/packages/app/macos/package_app.sh --version 0.1.0
# -> dist/BloodUO.app; pass --binary PATH to package an already-built executable

# Developer ID signing + notarization (Gatekeeper-ready distribution)
export CODESIGN_IDENTITY="Developer ID Application: Your Name (TEAMID)"
xcrun notarytool store-credentials BloodUO-notary \
  --apple-id "$APPLE_ID" --team-id "$APPLE_TEAM_ID" --password "$APPLE_APP_PASSWORD"
NOTARY_PROFILE=BloodUO-notary blood/packages/app/macos/package_app.sh \
  --sign "$CODESIGN_IDENTITY" --notarize
```

Without `--sign` the script applies an ad-hoc signature so local Apple Silicon
launches work, but ad-hoc builds are not notarized and may be blocked by
Gatekeeper after download. First launch expectations: a notarized build opens
directly on double-click; an unsigned/ad-hoc build may require right-click
Open or System Settings > Privacy & Security > Open Anyway. The first run
creates `~/Library/Application Support/BloodUO/` and migrates any legacy
`./settings.json`/`./Data/Profiles`; credentials stay out of settings unless
`save_account` is enabled.

## Runtime wiring

### Audio (`audio.blood`)

`AudioEngineAdapter` drives `classicuo.audio_engine.Mixer` over either the deterministic
`MemoryAudioBackend` (default) or the guarded native backend (`CoreAudioBackend` on macOS,
ALSA on Linux), selected with `--audio-backend memory|coreaudio|alsa|native|auto`,
`settings.json` `"audio_backend"`, or the `CLASSICUO_AUDIO_BACKEND` / `BLOODUO_AUDIO_BACKEND`
environment variable. Native open failures and stub platforms fall back to memory without
trapping; live frames pump through `process_frames_native` and close the device on shutdown.
Before each native pump (`process_live_audio` / `process_frames_native`) the adapter refreshes
route/device state and, when CoreAudio reports a default-output/route/nominal-rate/alive change,
service restart, interruption, stopped queue or failure, calls `CoreAudioBackend.restart_native`
to rebuild the queue on the current default device while preserving the mixer, voices and ring
buffer. Recovery failures record a device/route fallback reason and switch to bounded memory
without raising sustained underrun counters. Adapter getters/fields expose `backend_name()`,
`fell_back_to_memory()`, `fallback_reason()`, `device_name()`, `device_sample_rate` (native
device nominal Hz; 0 for memory), `device_id`, `route_changes`, `recoveries` and
`recovery_failures`; `refresh_route()` / `restart_native_queue()` are the guarded public
recovery hooks. Live report/log lines and `--perf-json` export include the audio device name,
device rate, route-change/recovery counters and fallback flag alongside the existing backend and
underrun metrics. The options UI does not yet show a dedicated audio-device/fallback indicator;
it remains available through logs, perf output and adapter getters.
Attaching a `UODataSet` wires real assets: `UODataSet.sound` / loose `Sounds/<id>.wav` decode
through `decode_uosound_wave` with the C# `UOSound.Delay` spam guard, and music config tracks
resolve case-insensitive `Music/Digital` / `Music` `.mp3`/`.wav` files through `prepare_music` +
WAV is decoded via `decode_music_bytes`; MP3 files are incrementally frame-decoded on demand.
Dataset music plays through `classicuo.audio_engine.UOMusicPump`, streaming 0x8000-byte chunks
into a mixer stream voice
with repeat-on-EOF and top-ups before each pump so long tracks loop without underrun. Without a
data set the adapter keeps its deterministic synthesized tones for `SessionEvent.Sound`,
`SoundPosition`, and `Music`. `apply_profile` integrates `Profile.enable_sound` /
`enable_music` / `sound_volume` / `music_volume` plus mute; duplicate normal/login music events
are suppressed while war-mode music restarts (matching `AudioManager`). Music can be paused,
resumed, faded out, or stopped with a fade; `stop_music_with_fade` keeps the voice until the
faded tail finishes. `process_frames` pumps PCM16 LE into the memory backend (512 frames per
live tick); `app9_audio_to_wav` / `app9_audio_write_wav` produce canonical WAV output. If the
backend is unavailable every play/process call is a safe no-op. `NoopAudio` remains as the
recording sink for the legacy adapter test, but live runs use `AudioEngineAdapter`.

### World rendering (`world.blood`)

`App9WorldStage` owns a `UorWorldRenderer` + loaded `UODataSet` and reuses the asset
cache across frames. When a data directory yields usable map/art data, render-demo,
window, and live pipelines compose a scene from the loaded map/art/gumps/fonts
(player camera in-game, map center otherwise). Windowed and headless pipelines render
world, UI overlay (including fixed 640x480 login screens scaled to fit), and perf HUD
through native Metal surfaces; any Metal/window failure stops the run instead of
falling back to software rendering. The CPU `SoftwareBackend` remains only as the
deterministic rasterizer for unit tests and non-GPU fixture checks. Without usable map/art data, render-demo/window/live rendering
fails with a clear “UO data directory … required” error instead of drawing placeholder
frames. The stage synchronizes its dataset/map index from
session map-loader revisions, map patches (`0xBF 0x18`), UltimaLive `0x3F`/`0x40` chunk
overrides and `MapChanged`/`MapDestroyed` events, and applies `AnimatedStaticsManager` offsets
plus the session tooltip overlay (background, border, per-tag/notoriety/item-color HTML tooltip runs with plain OPL fallback), the
death-screen "You are dead." overlay when `Session.death_screen_active()` is armed, and
journal/overhead text into live frames. Tests cover a preloaded `UODataSet`
(render-demo frames, PNG, metadata-file loading, live attachment), deterministic patched
map/static rendering, UltimaLive terrain/statics updates, tooltip overlay pixels,
death-screen overlay pixels and journal/overhead scene composition.

### Window sizing, backing scale and cursors

`App8LiveRuntime.width`/`height` stay logical points for layout, input, session
viewport and `window_client_size_changed`. The runtime also tracks
`backing_scale` and physical `surface_width`/`surface_height` (computed with
`classicuo.graphics.surface_size`, always scale `1` for headless runs). Each
windowed frame `app8_live_sync_window_environment` refreshes `WindowHostGeometry`
from `window_display` plus `UiWindowBackend.pixel_size`, updates session DPI
viewport/display environment, and synchronizes `GameController.display_scale`
(`backing scale × ScreenScale`) and cursor DPI metadata. When the backing scale
changes (window moved between 1× and 2× displays) it invalidates overlay/login GPU
caches and rebinds external slots; world/UI/login/perf Metal targets are recreated
at the new physical size while their logical scene layout and the `pkg/ui`
presentation viewport stay unchanged. World GPU rendering uses
`UorWorldRenderer.new_scaled` / `App9WorldStage.resize_gpu_scaled` to transform
logical commands into physical targets; the login canvas, in-game UI overlay and
perf HUD pass physical target sizes into `UiOverlayCache.render_gpu` /
`PerfGpuOverlay.render_scaled`. No coordinate is multiplied by the backing scale
twice: logical resize events and `rt.width`/`rt.height` remain logical.

`app_sync_game_cursor` passes the full `controller.display_scale`
(`backing scale × ScreenScale`, ClassicUO's `DpiScale`) into
`select_game_cursor`/`load_game_cursor`, and reloads cursor art when either the
scale or graphic id changes even if the cursor stayed on the same graphic. Native
`uo_metal.m` builds nearest-neighbour scaled cursor bitmaps and scales the hotspot
by the same factor. Headless/offscreen tests cover the scale math at 1×/2×; real
display switching and physical cursor placement still require a hardware check.

### Transport encryption (`transport.blood`, `live.blood`)

`settings.encryption != 0` makes live startup load the version-calibrated
`EncryptionHelper` via `TcpNetClient.load` and initialize LoginCrypt with the local
IP seed. Login-stream packets are encrypted through `NetClient.send`; old/relay
4-byte seed packets are sent unencrypted (`skip_encryption = true`) like C#. The
relay packet switches to the game cipher (Blowfish/Twofish-MD5) and enables Huffman
compression; incoming game data is decrypted/decompressed by
`TcpNetClient.collect_available_data`. `--no-encryption` or `settings.encryption == 0`
keeps the plaintext compatibility path (no compression switch). Loopback tests cover
plaintext legacy protocol 0, full encrypted Twofish-MD5 login/relay/character/game
flow, and audio event delivery.

### Interactive UI (`interactive.blood`)

`--interactive` wraps the live runtime in `classicuo.login_ui.LoginUi`: the login,
server-selection, character-selection and three-page character-creation screens share one
`classicuo.ui.Ui` tree, synced every frame from `Session.login_info()`, `servers()`,
`characters()`/`character_names()`, `cities()`, features and popup messages. Window mouse
move/down/up/double-click/wheel/key/text events (including right, middle, Ctrl-click
secondary and X1/X2 buttons mapped through `classicuo.input.MouseButtonType`) are hit-tested by `LoginUi` handlers and
drained `LoginUiAction`s are applied through `LoginUi.apply_action`/`Session.request_action`
(Connect, SelectServer, SelectCharacter, DeleteCharacter, StartCharacterCreation,
CreateCharacter, Back, Quit, popup dismissal, settings/audio hooks). Resizes update both the
login UI canvas and `Session.resize`.

Each window frame renders the `UorWorldRenderer` world through Metal, then renders the active
UI tree through a transparent Metal overlay surface (`UiOverlayCache.render_gpu`) using the
loaded `UODataSet` as the gump/art texture provider. Login screens render through Metal at
fit-to-window scale. Once the session enters game, the overlay switches to a cloned session UI
tree (`Session.ui_tree()`) containing server gumps/containers; mouse/key/text input is routed
to `Session.request_action(.Input(...))`, gump button clicks send `0xB1` responses and dispose
the gump, and arrow/WASD keys still send walk requests when no text field has focus. The
recorded PNG and native window presentation use the final composited frame.

Window focus drives `GameController` pacing: unfocused live loops use the 217 ms
`ReduceFPSWhenInactive` interval when the profile enables it. Key down/up/text events
are normalized through `KeyboardState` and routed by `GameController` so plugin hotkey
gates, UI/scene key handlers and `PrintScreen` screenshots stay consistent across the
interactive and world paths. Modifier-only (`EV_MODS`) changes, pointer/wheel modifier
bits and key-repeat flags are carried through `WindowEvent`/`App5InputEvent`/
`SessionInput`, updating `KeyboardState` and the UI/session modifier flags before click
or wheel dispatch; focus loss clears held modifier state. Wheel/trackpad input
preserves precision, direct-touch phase, momentum phase and modifiers from the host,
accumulates precise deltas into controlled scroll steps, throttles momentum (larger
threshold and at most one step per event), and sends the actual tracked pointer
position with wheel input in every interactive and non-interactive session path.
IME preedit and multi-scalar committed UTF-8 text (`EV_PREEDIT`/`EV_COMMIT`) flow
through `App5InputEvent` into login, chat, book and server-gump text controls without
scalar splitting (dead keys, Option combos, emoji and Turkish text included). The
focused control's caret rectangle is published to the native IME host with
`UiWindowBackend.set_ime_cursor` and cleared when no text control is focused. `PrintScreen` captures the current Metal frame via readback and writes `<data-root>/Data/Client/Screenshots/screenshot_<timestamp>.png` with the
shared `app5_write_png`/`screenshot_plan` helpers. Transport disconnects call
`Session.on_transport_disconnected`: in-game reconnect switches to a reconnect LoginScene
and re-dials a fresh login socket when the session reconnects, while non-reconnect
disconnects open the session `MessageBoxGump` connection-lost dialog and route OK through
`Session.on_connection_lost_message_box` instead of closing the app. Login rejection
codes 13/14 localize cliloc 1161061/1161062 with the `0xFD` delay range (falling back to
delay-inclusive text when the cliloc is absent) and surface through the login popup UI.

### Window pacing and live resize (`live.blood`, `interactive.blood`, `graphics/ui_window.blood`)

Windowed live loops (`app8_live_run_window`, `app11_live_run_window`) default to
display-synchronized pacing: the native window host's `CADisplayLink` emits `EV_TICK`
(kind 1, monotonic nanosecond target timestamp), and `UiWindowBackend.poll_events_live`
consumes those ticks into `take_tick_ns()`/`last_tick_ns()` instead of presenting them as
`WindowEvent`s. `AppWindowPacer` (pure helpers in `live.blood`, tested in `timing_tests.blood`)
estimates the display refresh interval from successive ticks with jitter filtering, skips
misaligned/deadline-overrun frames without catch-up bursts, bounds every poll wait to at most
16 ms (never layering a fixed sleep on top of the display wait), and falls back to the configured
FPS interval when no display tick arrives (for example a headless/unavailable display link).
While unfocused with `ReduceFPSWhenInactive`, pacing holds the 217 ms cadence even if ticks
arrive. `--pacing display` forces display sync; `--pacing fixed` (or an explicit `--fps N` /
non-default `settings.fps` in `auto`) uses the classic fixed-FPS sleep loop
(`app8_live_pace`), and presentation passes `active=false` to the host so unused display ticks
are not generated. Headless/offline loops keep their existing deterministic monotonic and
fractional-stepping semantics unchanged.

`UiWindowBackend.poll_events_live` polls through `pkg/ui`'s `Window.poll_window` synchronous
live-resize path, which runs modal `EV_RESIZE`/`EV_TICK` relayout/presentation inside AppKit's
live-resize tracking loop (`presentsWithTransaction` / `PRESENT_SYNC_TX` on macOS). Because
the callback consumes modal resize events, the backend compares its scene viewport with the
last presented scene size and emits a trailing `.Resize`; the live loops also fold
`window_size()` into the runtime before rendering, so a frame is never rendered at a stale
logical size. `UiWindowBackend.live_resize_presents()` counts synchronous relayout presents.
The tiny `pkg/ui` wrapper scene only carries the fixed-size external layer images, so while a
drag is in progress the synchronous relayout presents the previous Metal layer content at the
new window frame until the app's next display-synced loop frame renders the resized
world/UI surfaces.

Windowed runs log a `pacing:` line with `mode`, `frames`, `presented`, `ticks`, estimated
`refresh_hz`/`interval_ns`, `missed_ticks`, `missed_frames`, `fallback_frames`, `resize_events`
and `live_resize_presents`; use it with `--perf-json` and the
`docs/research/macos-performance.md` resize/Retina and 60 Hz/ProMotion scenarios to record
pacing on a baseline Mac. Hardware-only checks (resize/fullscreen/Retina/ProMotion matrix,
actual display-link cadence) still require a manual/windowed run; deterministic tests cover
tick estimation, missed-tick math, no-display fallback, resize-forced redraws and mode selection.

### Window options and native window state (`window_wiring.blood`)

`AppWindowRuntime` translates controller/scene/option window changes into
`classicuo.graphics.WindowEffect` logs and flushes them to `UiWindowBackend`.
Borderless toggles now queue the native `SetBorderless` effect alongside the
ClassicUO display-size/usable-position fallback; maximize/restore queue native
`Maximize`/`Restore` (plus the logical-size fallback kept for headless hosts); fullscreen
uses explicit `SetFullscreen` state; login/game load plans include restore/maximize/
borderless effects. On macOS the effects drive `NSWindow` through the graphics
`uo_metal_window_*` shim (full-size content view with hidden traffic lights/shadow for
borderless, native `zoom:` for maximize/restore, `toggleFullScreen:` for fullscreen);
other platforms reject the native chrome/zoom ops into `WindowEffectLog.rejected` and use
`ui.WindowHost` operations.

Native `WindowState` events emitted from `UiWindowBackend.poll_events` (and border probing
during display-environment sync) are reconciled into `GameController`, session runtime
(`set_window_maximized`, `sync_window_fullscreen`), profile/Options draft
(`sync_window_borderless_state`) and live UI/surfaces, so titlebar zoom, green-button/
Ctrl+Cmd+F fullscreen, user resize and move stay in sync without feedback toggles.
`WindowHostGeometry.with_native_state` populates `borders_retrieved` and border insets
from native frame-vs-content rects (scaled to physical pixels by backing scale) instead of
assuming zero borders. Quitting while in-game persists logical window size, position,
borderless/maximized/fullscreen settings (`is_win_fullscreen` is a BloodUO settings
extension; ClassicUO treats fullscreen as transient) in `app8_live_finish` before
`save_all_profile_state`. Fullscreen isn't auto-restored on startup. Hardware/AppKit
verification is still required on a desktop Mac session; unit tests cover planning,
state reconciliation, border scaling and exit persistence.

## Tests

`blood test packages/app` covers CLI/config/asset inspection/self-check, real preloaded
world render-demo determinism, audio memory backend/WAV/profile/no-op behavior, live audio
events, world renderer synthetic dataset/PNG/live wiring, transport selection,
plaintext protocol-0 login, encrypted Twofish loopback handshake, platform app-data
paths/overrides/legacy migration and reopen/quit-close lifecycle, and the interactive UI:
login/server/character/creation snapshots and PNGs, UODataSet texture-provider overlay,
loopback form-driven login/relay/character creation/enter-world/gump overlay + `0xB1`
response + dispose, text-field walk suppression, WASD walking, popup dismissal and PNG
recording, plus bounded headless interactive runs.
