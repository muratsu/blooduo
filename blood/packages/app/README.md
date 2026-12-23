# classicuo.app

Runnable end-to-end integration for the ClassicUO Blood port: CLI parsing/configuration,
headless simulation, real UO data loading, `classicuo.audio_engine` playback, `TcpNetClient`
transport encryption, `classicuo.session.Session` packet/login/game flows, and rendering through
either the deterministic synthetic Gpu pipeline or `classicuo.uo_renderer.UorWorldRenderer`.

## Modes and flags

- `--self-check` — headless subsystem simulation without UO data files.
- `--render-demo` — render representative frames to PNG (synthetic pipeline by default).
- `--world-demo` — render-demo through `UODataSet` + `uo_renderer` when `--data-dir` loads map/art;
  otherwise falls back to the synthetic pipeline.
- `--window` / `--headless` — present frames in a native window or force software/PNG output.
- `--frames N`, `--output PATH` — frame count and PNG output path.
- `--data-dir PATH` — load/inspect a UO installation (`UODataSet`); live and render pipelines use
  `UorWorldRenderer` when map+art are available.
- `--client-version VERSION` — ClassicUO client version (default `7.0.0`); selects packet table,
  protocol flags, and the version-calibrated encryption scheme.
- `--no-encryption` — force the plaintext transport path (including legacy protocol-0 versions).
- `--live`, `--connect HOST:PORT`, `--timeout SEC`, `--record PATH` — live TCP session, paced
  frame loop, PNG recording, graceful shutdown.
- `--profile PATH`, `--settings PATH`, `--username`, `--password`, `--ip`, `--port`, `--fps`.

## Runtime wiring

### Audio (`audio.blood`)

`AudioEngineAdapter` drives `classicuo.audio_engine.Mixer` and
`AudioEngine<MemoryAudioBackend>` with deterministic synthesized clips for
`SessionEvent.Sound`, `SoundPosition`, and `Music`. `apply_profile` integrates
`Profile.enable_sound` / `enable_music` / `sound_volume` / `music_volume` plus mute;
`process_frames` pumps PCM16 LE into the memory backend (512 frames per live tick);
`app9_audio_to_wav` / `app9_audio_write_wav` produce canonical WAV output. If the
backend is unavailable every play/process call is a safe no-op. `NoopAudio` remains
as the recording sink for the legacy adapter test, but live runs use `AudioEngineAdapter`.

### World rendering (`world.blood`)

`App9WorldStage` owns a `UorWorldRenderer` + loaded `UODataSet` and reuses the asset
cache across frames. When a data directory yields usable map/art data, render-demo,
window, and live pipelines compose a scene from the loaded map/art/gumps/fonts
(player camera in-game, map center otherwise) and call
`UorWorldRenderer.render_frame`. Without `--data-dir` the existing synthetic pipeline
is used unchanged and stays deterministic. Tests cover a synthetic preloaded
`UODataSet` (render-demo frames, PNG, metadata-file loading, live attachment).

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

## Tests

`blood test packages/app` covers CLI/config/asset inspection/self-check, synthetic
render-demo determinism, audio memory backend/WAV/profile/no-op behavior, live audio
events, world renderer synthetic dataset/PNG/live wiring, transport selection,
plaintext protocol-0 login, and encrypted Twofish loopback handshake.
