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
- `--profile PATH`, `--settings PATH`, `--username`, `--password`, `--ip`, `--port`, `--fps`.

## Runtime wiring

### Audio (`audio.blood`)

`AudioEngineAdapter` drives `classicuo.audio_engine.Mixer` over either the deterministic
`MemoryAudioBackend` (default) or the guarded native backend (`CoreAudioBackend` on macOS,
ALSA on Linux), selected with `--audio-backend memory|coreaudio|alsa|native|auto`,
`settings.json` `"audio_backend"`, or the `CLASSICUO_AUDIO_BACKEND` / `BLOODUO_AUDIO_BACKEND`
environment variable. Native open failures and stub platforms fall back to memory without
trapping; live frames pump through `process_frames_native` and close the device on shutdown.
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
move/down/up/double-click/wheel/key/text events are hit-tested by `LoginUi` handlers and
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
interactive and world paths. `PrintScreen` captures the current Metal frame via readback and writes `Data/Client/Screenshots/screenshot_<timestamp>.png` with the
shared `app5_write_png`/`screenshot_plan` helpers. Transport disconnects call
`Session.on_transport_disconnected`: in-game reconnect switches to a reconnect LoginScene
and re-dials a fresh login socket when the session reconnects, while non-reconnect
disconnects open the session `MessageBoxGump` connection-lost dialog and route OK through
`Session.on_connection_lost_message_box` instead of closing the app. Login rejection
codes 13/14 localize cliloc 1161061/1161062 with the `0xFD` delay range (falling back to
delay-inclusive text when the cliloc is absent) and surface through the login popup UI.

## Tests

`blood test packages/app` covers CLI/config/asset inspection/self-check, real preloaded
world render-demo determinism, audio memory backend/WAV/profile/no-op behavior, live audio
events, world renderer synthetic dataset/PNG/live wiring, transport selection,
plaintext protocol-0 login, encrypted Twofish loopback handshake, and the interactive UI:
login/server/character/creation snapshots and PNGs, UODataSet texture-provider overlay,
loopback form-driven login/relay/character creation/enter-world/gump overlay + `0xB1`
response + dispose, text-field walk suppression, WASD walking, popup dismissal and PNG
recording, plus bounded headless interactive runs.
