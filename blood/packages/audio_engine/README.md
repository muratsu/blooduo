# classicuo.audio_engine

Headless/software audio playback engine and backend package for the ClassicUO Blood port.
`package.blood` declares `classicuo.audio_engine` v0.1.0 with deps `classicuo.io`,
`classicuo.assets`, `classicuo.utility` and a small FFI shim for guarded macOS CoreAudio output.
The Blood package `audio` was inspected with `blood pkg add audio --dry-run` (available in the
package store, requires `caps: [.Fs]`); it is a synthesis/score/effects library, not needed for
decoding or playback, so it is intentionally not a dependency.

## Files

| File | Responsibility |
| --- | --- |
| `types.blood` | `PcmFormat` (mono/stereo, 16-bit LE output), `ClipId`/`VoiceId`, `PlaybackState`, `VoiceParams`, `WavError`, `BackendStatus`. |
| `pcm.blood` | `PcmClip` normalized `f32` buffer, exact PCM16 LE round-trip (`/32768` decode, rounded `*32768` encode clamped to `[-32768,32767]`), PCM16 byte conversion, helpers. |
| `wav.blood` | RIFF/WAVE decoder (PCM 8/16/24/32 and IEEE float32, mono/stereo), WAV encoder, `classicuo.assets.read_wave_samples` UO fast path (`decode_uo_wave`), raw PCM `UOSound.wave_buffer` decoding (`decode_uosound_wave`). |
| `music.blood` | `decode_music_bytes`/`decode_music_file`: auto-detects WAV or MP3 (`classicuo.mp3`/MP3Sharp) and returns a `PcmClip` for music playback. |
| `streaming.blood` | `UOMusicPump`: concrete UOMusic-style 0x8000-byte chunk pump over `PcmMusicStream` or lazy `classicuo.mp3.StreamDecoder` (`new_mp3`), with repeat-on-EOF, `pump_until` queue targets and clean close. |
| `mixer.blood` | `Mixer`: clip registry, generation-tagged voice slots, spam guard, priority/voice stealing, per-clip instance cap, distance/pan/volume/fade envelopes, looping clips, streaming buffers with underrun tracking, `mix_frames`/`mix_samples`/`mix_into`. |
| `backend.blood` | Pure `AudioBackend` trait, `MemoryAudioBackend` (deterministic sink + write-limit fault injection), `WavFileBackend` (WAV render/save), `AudioEngine<B>` pump + backend-underun stats, `mix_to_wav`, `render_wav_file`. |
| `device.blood` | `classicuo.io` adapters: `MixerAudioDevice` (`AudioDevice`), `WavMusicStream` and `PcmMusicStream` (`MusicStream`), `MusicStreamFeeder<S>` (`pump`, `pump_until`, `close`), `add_uosound_clip` / `play_uosound`. |
| `native.blood` | Extern service `NativeCoreAudio`, `CoreAudioBackend` (inherent guarded API plus route/device queries and guarded `refresh_route`/`needs_restart`/`restart_native`), `CoreAudioEngine`, platform probe/error helpers, `native_backend_name` (`coreaudio`/`alsa`), `native_default_device_name`. |
| `native/aud_coreaudio.c` | C shim: macOS AudioQueue output over 16-bit signed LE PCM with a C-only callback draining a ring buffer, CoreAudio route/device listeners, nominal-rate adaptation with linear resampling; Linux ALSA `default` PCM with non-blocking S16_LE writes and `snd_pcm_recover`; guarded stubs elsewhere. |
| `audio_engine_tests.blood` | 37 deterministic tests: WAV formats/errors, volume/pan/distance/master, clamping/resampling, spam/priority/instances, looping, fades, pause/resume/stop/stale ids, streaming underrun/loop/feed, `UOMusicPump` chunk/loop/eof, backend lifecycle/engine controls, WAV file render/save, UOSound/UOMusic integration, CoreAudio guard and route/device/recovery API guards. |

## API summary

- **Decode/render:** `decode_wav` / `try_decode_wav`, `decode_uo_wave`, `decode_uosound_wave`,
  `decode_music_bytes`, `decode_music_file(path) needs { std.sys.Fs }`,
  `encode_wav_pcm`, `PcmClip.to_wav`, `mix_to_wav(mixer, frames)`,
  `render_wav_file(path, mixer, frames) needs { std.sys.Fs }`.
- **Mixer:** `Mixer.new(format)` / `with_max_voices(format, n)`, `add_clip` / `remove_clip`,
  `play_clip(clip_id, VoiceParams) -> Option<VoiceId>`,
  `play_stream(format, data, params, eof) -> Option<VoiceId>`, `push_stream`, `finish_stream`,
  `set_volume` / `set_pan` / `set_priority` / `set_looping` / `set_distance`, `set_listener`,
  `pause` / `resume` / `stop` / `stop_all` / `stop_all_except` / `pause_all` / `resume_all`, `fade_out(voice, ms)` /
  `cancel_fade_out`, `mix_frames(frames) -> Vec<u8>` (interleaved PCM16 LE),
  `mix_samples(frames) -> Vec<i16>`, `mix_into(frames, out)`.
- **VoiceParams:** `volume`, `pan`, `priority`, `looping`, `fade_in_ms`, `fade_out_ms` (tail fade),
  `max_instances`, `spam_guard_ms`, `spam_key` (override clip spam key; used by `play_uosound`),
  `distance`, `x`, `y`.
- **Stats/getters:** `active_voice_count`, `spam_rejects`, `limit_rejects`, `stolen_voices`,
  `finished_voices`, `stream_underruns`, `stream_underrun_frames`, per-voice underrun/position/
  queue queries, `now_ms`, `rendered_frames`.
- **Backends/engine:** `AudioBackend` (`name`, `status`, `open`, `format`, `write`, `flush`,
  `close`), `MemoryAudioBackend` (`pcm_bytes`, `chunk`, `set_write_limit`, counters),
  `WavFileBackend` (`to_wav`, `save needs { std.sys.Fs }`), `AudioEngine<B>` (`new(move backend,
  format)`, `process(frames) -> accepted_bytes`, `close`, `backend_underruns`, `dropped_bytes`,
  `chunks_processed`).
- **classicuo.io adapters:** `MixerAudioDevice` implements `classicuo.io.AudioDevice` over a
  `Mixer` (submitted buffers become a streaming voice; `peek_mix(frames)` renders a read-only
  deterministic preview, `mix_frames` mutates); `WavMusicStream` / `PcmMusicStream` implement
  `classicuo.io.MusicStream`; `MusicStreamFeeder<S>` pumps any `MusicStream` into a stream voice
  with optional repeat-on-EOF rewinding; `UOMusicPump` wraps a concrete `PcmMusicStream` feeder
  with `start`/`pump`/`stop`/`close` and chunk/eof/bytes counters.

## Mixing semantics

- Voices are generation-tagged slots; stale ids return `.None` and slots are reused for
  `Stopped`/`Finished` voices (old ids invalidated).
- Mono sources use equal-power pan (`pan_gains`), center = `0.7071` per channel; stereo sources
  use balance (`pan <= 0` keeps left, attenuates right). Mono output downmixes and ignores pan.
- Distance attenuation matches ClassicUO `AudioManager.PlaySoundWithDistance`:
  `max(0, 1 - chebyshev(listener, voice) / (view_range + 1))`, 0 beyond range; uses
  `classicuo.utility.distance`.
- Priority: a full voice pool steals the lowest-priority oldest voice when the new priority is
  `>=` the victim's; lower priority is rejected. `max_instances` caps concurrent clip instances
  and lets higher priority steal the lowest-priority instance, otherwise rejects.
- Spam guard: keyed by clip id (or `spam_key` when non-zero) with mixer timeline `now_ms()`;
  a trigger inside `spam_guard_ms` is rejected and counted in `spam_rejects`.
- Envelopes: `fade_in_ms` ramps over initial output frames; `fade_out_ms` is a tail fade over the
  last N ms of a non-looping clip; `fade_out(voice, ms)` schedules a linear fade that finishes the
  voice after its last faded frame; `cancel_fade_out` removes the schedule.
- Streaming: `push_stream` appends PCM16 LE bytes; while empty and not EOF the voice stays
  `Playing`, emits silence, increments underrun events once per dry spell and counts underrun
  frames; EOF without looping finishes after the last buffered frame; EOF with looping wraps to
  byte 0 continuously.
- Backend underrun: `AudioEngine.process` mixes a whole frame chunk and writes it; if the backend
  accepts fewer bytes than mixed, one backend underrun and the byte shortfall are recorded (the
  mixer timeline still advances, next call starts on a fresh frame boundary).

## Native device status

- **macOS CoreAudio: implemented and verified on this host.** `native/aud_coreaudio.c` builds an
  `AudioQueue` with 16-bit signed LE PCM (`kAudioFormatLinearPCM`, packed/signed integer), two
  512-frame buffers (`set_buffering` configurable) and a C-only output callback draining a ring
  buffer. Blood calls only scalar/`[u8]` FFI symbols; no callback ever re-enters Blood.
- **Route/device handling and sample-rate adaptation:** a process-wide watcher registers
  `AudioObjectAddPropertyListener` callbacks (never calling Blood) for
  `kAudioHardwarePropertyDefaultOutputDevice`, `DefaultSystemOutputDevice`, `Devices`,
  `ServiceRestarted`, and for the current default device's `DeviceIsAlive`,
  `NominalSampleRate` and output `StreamConfiguration`. The callbacks only set an atomic event
  flag; the shim syncs device id/rate/alive, bumps a route-generation/counter, attaches listeners
  to the new device, and keeps a per-handle `needs_restart` state when the default device,
  device rate/alive state, CoreAudio service, or `AudioQueue` `IsRunning` state changes. Sleep/
  wake and interruptions are covered by service restart/device change/queue-stopped detection.
  `aud_native_rebuild` recreates the AudioQueue on the current default output device; the queue
  is created at the device's **nominal sample rate** and the ring buffer stays in the requested
  source format (44.1 kHz stereo PCM16 in the app). When the device rate differs, the C callback
  linearly interpolates source frames to device frames (carrying fractional phase across
  callbacks) and preserves the ring contents across a rebuild; recovery callbacks suppress
  underrun accounting while `recovering` and the rebuild resets the queue start threshold, so
  recovery silence is not counted as sustained underruns. A route change may lose the old
  queue's already-dequeued two buffers (roughly 20 ms at 512 frames) while the ring and mixer
  voices/positions continue seamlessly.
- `native_platform_supported()` is true on macOS/Linux and false on stub platforms. `open_native`
  returns false with `.Unavailable` off Apple/Linux and `.Failed` when AudioQueue/ALSA creation
  or start fails (for example no audio hardware); `write_native` returns accepted bytes (partial
  when the ring is full); `close_native` stops/disposes the queue; `status_code` exposes
  `AudioQueue` liveness. `refresh_route` updates default/queue device id, nominal rate, route
  change/event counters and `restart_required`; `needs_restart` is the guarded query;
  `restart_native` rebuilds and returns false (status `.Failed`) on failure so the app can fall
  back to memory. Device queries are `native_default_device_name()`,
  `aud_native_default_device_id/rate/alive`, `aud_native_route_changes` and per-backend
  `device_id`, `device_rate`, `source_rate`, `route_events`, `rebuilds`, `rebuild_failures`.
  Single-argument queries (`default_device_id/rate/alive`, `route_changes`) are global before a
  handle is opened; `CoreAudioBackend.refresh_route` populates the cached backend fields and the
  handle-specific counters after `open_native`.
- Observed test on macOS arm64: `blood test packages/audio_engine` opened a real stereo
  AudioQueue at the host output device's nominal rate (linear resampling from the 44.1 kHz
  source when needed), pumped 512 silent frames (2048 bytes, `accepted_bytes == 2048`,
  `write_calls == 1`, status 1), exercised guarded route queries and an explicit rebuild, then
  closed it (`status 0`, `.Closed`); all 37 deterministic tests passed.
- **Trait note:** Blood `trait` operations are strictly pure, so a backend needing extern service
  authority cannot implement the pure `AudioBackend` trait. `CoreAudioBackend` exposes the same
  contract as inherent `open_native`/`write_native`/`close_native` methods carrying
  `needs { NativeCoreAudio }`, plus `CoreAudioEngine` mirroring `AudioEngine` for native output.
  `AudioEngine<B>` + `MemoryAudioBackend`/`WavFileBackend` stay service-free for tests/headless.
- **Linux ALSA (implemented; stubs compile elsewhere):** `native/aud_coreaudio.c` has an
  `#elif defined(__linux__)` branch using `<alsa/asoundlib.h>`, opening `"default"` with
  `snd_pcm_open(..., SND_PCM_STREAM_PLAYBACK, 0)`, configuring `snd_pcm_set_params` to
  `SND_PCM_FORMAT_S16_LE` interleaved at the requested rate/channels, non-blocking writes via
  `snd_pcm_writei` with availability clamping and `snd_pcm_recover` on underrun (counting
  underrun frames), `snd_pcm_delay` for queued bytes, and `snd_pcm_drain`/`snd_pcm_close` on
  close. The manifest `linux: Link` links `libs: ["asound"]`. Open failures return 0 with the
  ALSA error in `aud_native_last_error()` so `CoreAudioBackend` reports `.Failed` and the app
  falls back to memory safely. WASM/other targets keep the guarded stub or use
  `WavFileBackend`; Linux can select the native path with `--audio-backend alsa|native|auto`.

## Verification

From the workspace copy: `blood check packages/audio_engine`, `blood test packages/audio_engine`
(37 passed), `blood lint packages/audio_engine` (0 findings).
