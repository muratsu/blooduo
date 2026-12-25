# classicuo.graphics

Backend-neutral GPU/sprite presentation layer for the ClassicUO Blood port, plus two
concrete backends and a real-window adapter:

- **`AuditBackend`** — deterministic headless command audit (validates lifetimes and
  frame state, records ordered command kinds and counters).
- **`SoftwareBackend`** — CPU triangle/sprite rasterizer producing RGBA8
  `SoftwareFrame`s, with scissor clipping, render targets sampled as textures,
  nearest/bilinear sampling, alpha/additive/One-One-screen/opaque plus ClassicUO effect multiply/screen-less/normal-half/shadow-blue blending, and the UO shader
  hue/lighting modes (exact when a 512x1024 hue LUT is uploaded).
- **`UiWindowBackend`** — `pkg/ui` native window adapter: uploads a `SoftwareFrame` as
  an RGBA image, presents it through a one-node `ui.Scene`, and normalizes
  `ui.engine.HostEvent`s into `WindowEvent`s. Right/middle/extra buttons are decoded
  from host button bits (Ctrl+left maps to a secondary click on macOS), and a small
  guarded AppKit local-monitor adapter in `native/uo_metal.m` supplements right/other
  mouse down/up/drag events that pinned `pkg/ui` forwards to `NSApp`. `HostEvent`
  modifier-only changes (`EV_MODS`) map to `WindowEvent.Mods`; pointer/wheel events
  carry modifier bits, key/text auto-repeat is preserved separately (`KeyRepeat` /
  `Text.repeat`), and `EV_KEY_UP` no longer drops modifiers. `EV_SCROLL` decodes
  precision, direct-touch phase and momentum phase into `WindowEvent.Wheel {
  dx, dy, precise, phase, momentum_phase, mods }`. `EV_PREEDIT` / `EV_COMMIT` read
  full UTF-8 payloads through `ui.Window.ime_preedit` / `ime_commit` into
  `WindowEvent.Preedit` / `WindowEvent.Commit` (composed/repeat flags preserved);
  `UiWindowBackend.set_ime_cursor` / `clear_ime_cursor` place or deactivate the
  native IME candidate/caret rectangle. Requires `ui.WindowHost` and `NativeMetal`
  (FFI). `WindowEffect` covers native borderless
  (`SetBorderless`), zoom/maximize/restore (`Maximize`/`Restore`), explicit fullscreen
  (`SetFullscreen`) and the existing logical-size/min-size/position/visibility/fullscreen-toggle
  operations.
- **`HeadlessWindow`** — in-memory `WindowBackend` for event-loop/present tests in CI.

### Native macOS window state shim

`pkg/ui` intentionally exposes no borderless/maximize host ops, so `native/uo_metal.m`
adds a guarded AppKit adapter (`uo_metal_window_*`, declared on `NativeMetal`; non-Apple
builds use deterministic stubs in `native/uo_metal_stub.c`):

- Locates the active standard `NSWindow` via `NSApp` (main/key window, then visible
  standard windows; `NSPanel`/headless hosts are ignored). Every entry point is
  main-thread guarded and returns `0`/`None` when no AppKit window exists.
- `uo_metal_window_set_borderless` implements ClassicUO borderless through the AppKit
  full-size content view: it reduces the style mask to Titled + Resizable +
  FullSizeContentView, hides the traffic-light buttons, disables the shadow/titlebar
  separator and keeps Titled so the plain `NSWindow` can still become key/second.
  `uo_metal_window_maximize`/`restore` drive native `NSWindow zoom:`; fullscreen uses
  `toggleFullScreen:`; `uo_metal_window_state` returns borderless/zoomed/fullscreen
  flags, frame rect, content rect and frame-minus-content border insets in logical
  points.
- `UiWindowBackend.probe_native_state` snapshots that state. `poll_events` compares it
  with the previous snapshot and emits `WindowEvent.WindowState { .. }` before mapped
  host events when native zoom/fullscreen/resize/move changed outside the effect
  path. `WindowNativeState.to_event` projects the snapshot; state is logical, while
  border/display geometry is scaled by the backing scale by the app layer.

Limitations: borderless chrome and native zoom are macOS-only; Linux/Windows stubs
reject those effects (`WindowEffectLog.rejected`) while fullscreen/logical size still
go through `ui.WindowHost`. Hardware/desktop verification of AppKit chrome/zoom is
required on a real Mac session; unit tests cover the pure planning/state/effect seams.

On macOS, **`MetalBackend`** (`metal_backend.blood` + `native/uo_metal.m`) is a real
native GPU backend over the same `Command` stream. Vertex data is written into a
completion-tracked pool of shared `MTLBuffer`s that is reused within and across
frames (and grows for large batches) instead of allocating per draw call.
`MetalBackend.stats()` / the counters on `MetalStats` expose buffer allocations,
reuses, draw submissions/calls, triangles, encoded bytes and frame-encode/present
timing; `uo_metal.m` emits Instruments signposts under subsystem
`com.blooduo.metal`, category `render` (frame encode, draw, present, readback)
only when signposts are runtime-enabled.

No FNA/XNA, no SDL, no GPU driver calls live in this package yet. The command model is
the seam where a future Metal/Vulkan/D3D12/WebGPU driver plugs in.

## Files

| File | Responsibility |
| --- | --- |
| `types.blood` | IDs, rects, blend/sampler enums, `HueParams`, shader/hue constants, `SpriteVertex`/`SpriteQuad`, `TextureSource`, `SoftwareFrame`, `WindowDesc`/`WindowEvent`, `rgba8_tight_bytes` (uses `pkg/gpu`'s `RowLayout.tight`). |
| `command.blood` | `Command` enum, `CommandKind`, `CommandEncoder` (frame lifecycle, textures, render targets, viewport, scissor stack clipping, blend/sampler, sprite batch/triangle draws, present), `CommandSink` trait, `submit`. |
| `headless.blood` | `AuditBackend` (`CommandSink`) + `AuditSummary` + ordered `CommandKind` history. |
| `software.blood` | `SoftwareBackend` (`CommandSink`), rasterizer, hue/lighting shader emulation, optional hue LUT, `SoftwareStats`. |
| `window.blood` | `WindowBackend` trait + `HeadlessWindow` double. |
| `ui_window.blood` | `UiWindowBackend` over `pkg/ui` (`ui.Window` + `ui.Scene` + `ui.ImageId`), native state probing and `WindowEffect` application. |
| `window_effects.blood` | `WindowEffect`, `WindowEffectLog`, `WindowDisplayInfo` and `WindowNativeState`/event projection. |
| `native/uo_metal.m` / `native/uo_metal_stub.c` | Metal backend plus guarded macOS `NSWindow` state/borderless/zoom/fullscreen shim and non-Apple stubs. |
| `png.blood` | Minimal deterministic PNG encoder (stored deflate, filter 0, RGBA8) for `SoftwareFrame`. |
| `smoke.blood` | Runnable headless smoke app (`blood run classicuo.graphics.main`): sprite batch + triangle + render-target composite -> `classicuo_graphics_smoke.png`. |
| `window_smoke.blood` | Real-window smoke (`classicuo.graphics.smoke_window.main`) over `UiWindowBackend`. |
| `*_tests.blood` | Encoding/audit, software rasterizer, and window hook tests. |

## API sketch

```blood
let enc = CommandEncoder.new(640, 480)
let checker = enc.create_texture(2, 2, rgba_bytes)?
let rt = enc.create_render_target(160, 96)?
let white = enc.create_texture_solid(1, 1, color.Rgba.new(1.0f32, 1.0f32, 1.0f32, 1.0f32))?
let quad = SpriteQuad.axis_aligned(10.0f32, 20.0f32, 64.0f32, 64.0f32,
    0.0f32, 0.0f32, 1.0f32, 1.0f32, HueParams.from_vector(0.0f32, 0.0f32, 1.0f32))

enc.begin_frame(color.Rgba.new(0.0f32, 0.0f32, 0.0f32, 1.0f32))?
enc.set_render_target(.Some(rt))?
enc.clear(color.Rgba.new(0.05f32, 0.05f32, 0.05f32, 1.0f32))?
let _ = enc.push_scissor(Rect.new(0, 0, 100, 80))?
enc.set_blend(.AlphaBlend)
enc.set_sampler(SamplerState.point_clamp())
enc.draw_sprite_batch(checker, move quads, 0.0f32)?
enc.pop_scissor()?
enc.set_render_target(.None)?
enc.draw_quad_source(TextureSource.RenderTarget(rt), quad, 0.0f32)?
enc.end_frame()?
enc.present()?

let audit = AuditBackend.new()
let _ = submit(mut audit, enc.take_commands().clone())?
let sw = SoftwareBackend.new(640, 480)
let _ = submit(mut sw, enc.take_commands())?
let frame = sw.presented() ?? SoftwareFrame.new(1, 1, [0, 0, 0, 0])
let png = encode_png(frame)
```

Window hooks:

```blood
let win = HeadlessWindow.new(WindowDesc { title: "smoke", width: 64, height: 48 })
win.push_event(.Resize { width: 64, height: 48 })
let events: Vec<WindowEvent> = []
let _ = win.poll_events(0u64, mut events)
let _ = win.present_frame(frame)
win.close()
```

Real window (desktop session required):

```blood
pub fn main() -> u8 needs { ui.WindowHost } {
    let win = UiWindowBackend.open(WindowDesc { title: "demo", width: 64, height: 48 })
    if !win.is_open() { return 2u8 }
    let _ = win.present_frame(frame)
    // poll_events(...) then present_frame(new_frame) each frame
    win.close()
    0u8
}
```

## First-party package findings

- **`pkg/gpu`** — Pure defs/intrinsics and an in-memory `Gpu.Sim` service: linear
  handles (`Buffer`, `Texture`, `Shader`, `Pipeline`, `Encoder`, `RenderPass`,
  `CommandBuffer`), usage/format/descriptor validation, `RowLayout`/`DeviceBox`
  alignment and clipping, `LeaseTracker`, `FrameRing`, `LruIndex`, `CacheHeader`.
  It has **no native driver** (Metal/D3D12/Vulkan/WebGPU stay outside the package;
  the README says a raw-handle bridge comes with the first native backend), and
  `Gpu.Sim` does not rasterize clear/load/store or index buffers. Adopted here:
  `RowLayout.tight` validates every texture upload's byte count (`rgba8_tight_bytes`).
  Future GPU backends should either implement `gpu.Gpu` (plus raw-handle bridge) or
  lower `Command` streams to it.
- **`pkg/ui`** — Native desktop/iOS/Wasm UI with a real FFI host (`ui.WindowHost`,
  C sources for macOS Metal/AppKit, Linux Wayland/X11 + wgpu-native/Vulkan +
  HarfBuzz/FreeType, Windows D3D12/DirectWrite). `ui.Window.open`,
  `Window.upload_image`/`replace_image`/`release_image`, `Window.poll`,
  `Scene.step_with`, `Window.present`/`close` are enough to present arbitrary
  straight-alpha sRGB RGBA8 frames as a `v.image` node. It has no exposed direct GPU
  command API for external packages and no audio API. `ui.Size` fields are private
  (this package gets one from `ui.Scene.vp`); `HostEvent` is constructed internally
  for the poll buffer. FFI requires a `Dep { allow_ffi: true,
  allow_callbacks: ["blood_ui_live_relayout_cb"] }`; `ui.WindowHost` can be
  auto-wired by a `main needs { ui.WindowHost }` in an `allow_ffi` package.
- **`pkg/image`** — Full pure-Blood decoders/encoders (PNG/JPEG/GIF/WebP/BMP/QOI/PPM),
  resampling/resizing, diffing and LOD caching; all RGBA paths are tightly packed
  straight sRGB RGBA8. Gap found: `image.Image` fields (`w`, `h`, `pixels`) are
  package-private and there is **no public constructor or accessor**, so an external
  package cannot build an `Image` from a software frame or read decoded pixels.
  Tests here still use `image.inspect`/`image.decode` to validate the local PNG
  encoder; once `image` exposes `Image.from_rgba` / `pixels()` this package can drop
  `png.blood` and use `image.png_encode`/`image.diff` directly.
- **`pkg/color`** — Pure-Blood linear sRGB color science (`Rgba`, transfer curves,
  primaries/Bradford, `0xRRGGBBAA` packing, LUTs). Used for `color.Rgba` clear
  colors and `color.to_rgba_u32` byte packing; software shading works in sRGB bytes
  to match the original shader's `tex2D` sampling.
- **`pkg/audio`** — Pure-Blood zero-allocation DSP, synths, score DSL, WAV
  encode/decode, resampling, FFT, mixing/mastering and QA; **no audio output
  device, stream playback or SDL dependency** (only WAV file I/O uses `.Fs`). It is
  suitable for mixing/resampling UO effects/music, but replacing SDL audio needs a
  new native device package. The existing `classicuo.io.AudioDevice`/`MusicStream`
  traits and `MemoryAudioDevice` in `packages/io/audio_io.blood` are the seam.
- **`packages/renderer`** (workspace) — Already ports pure Batcher2D geometry/UV/
  flush-run logic, `PositionNormalTextureColor4`, `ScissorStack`, hue translation,
  `SpriteFont` layout/DXT3, `TextureAtlas`/`FontGlyphAtlas` packing and
  `RenderTargets` sizing. FNA `GraphicsDevice`, `Texture2D` creation/upload,
  `UltimaBatcher2D` flushes, `BasicUOEffect`, and `SpriteFont.Create` GPU upload were
  deliberately omitted — this package supplies those seams.

## Exact mapping plan

### FNA `GraphicsDevice` / `RenderTarget2D` / `Texture2D`

| ClassicUO / FNA call | `classicuo.graphics` equivalent |
| --- | --- |
| `new Texture2D(device, w, h, false, SurfaceFormat.Color)` + `SetData` | `CommandEncoder.create_texture(w, h, pixels)` (or `create_texture_solid`) |
| `texture.SetData(rect, data, ...)` | `CommandEncoder.update_texture(id, x, y, w, h, pixels)` |
| `texture.Dispose()` | `CommandEncoder.destroy_texture(id)` |
| `new RenderTarget2D(...)` / resize/dispose | `create_render_target(w, h)` / `destroy_render_target(id)` |
| `GraphicsDevice.SetRenderTarget(rt)` / `null` | `set_render_target(.Some(rt))` / `set_render_target(.None)` (emits viewport + scissor reset) |
| `GraphicsDevice.Clear(ClearOptions.Target, color, ...)` | `clear(color)` (later `Command.Clear`) |
| `GraphicsDevice.ScissorRectangle` + `ScissorStack` | `push_scissor(rect)` / `pop_scissor()` (clipped against target viewport and parent, emits absolute `SetScissor`) |
| `GraphicsDevice.BlendState = BlendState.AlphaBlend` / custom `GameEffectView` BlendStates | `set_blend(.AlphaBlend | .NonPremultiplied | .Additive | .Screen | .Opaque | .Multiply | .ScreenLess | .NormalHalf | .ShadowBlue)` (effect states mirror C# factor/operation sets in software and Metal) |
| `GraphicsDevice.SamplerStates[0] = SamplerState.PointClamp/LinearClamp` | `set_sampler(SamplerState.point_clamp() / linear_clamp())` |
| `GraphicsDevice.DrawIndexedPrimitives(...)` with bound texture | `draw_quad`, `draw_sprite_batch`, `draw_triangle` (or `*_source` with `TextureSource`) |
| `RenderTarget2D` passed as a `Texture2D` (e.g. `RenderTargets.Draw`) | `TextureSource.RenderTarget(rt)` in `draw_quad_source` / `draw_sprite_batch_source` |
| `PresentationParameters.BackBufferFormat/Width/Height` | `WindowDesc` / `SoftwareFrame.width/height` / `BeginFrame` size |

### `UltimaBatcher2D` / `BasicUOEffect`

- `PositionNormalTextureColor4` (four corners, each position/normal/UV/hue) maps
  directly to `SpriteQuad { v0..v3 }` of `SpriteVertex`; `Vec3 hue` becomes
  `HueParams { hue: x, shader: y.to_u8(), alpha: z }` via `HueParams.from_vector`.
  The ported `build_sprite_vertex`, `build_stretched_land_vertex`,
  `build_shadow_vertex`, `translate_vertex` stay in `classicuo.renderer`; an adapter
  converts their output to `SpriteVertex`/`SpriteQuad` (no cycle: renderer should
  depend on graphics, not vice versa).
- `SetVertex`/`Draw`/`DrawTiled`/`DrawStretchedLand`/`DrawShadow` become
  `draw_quad`/`draw_sprite`/`draw_sprite_batch` with source UVs normalized by
  `calculate_uvs`/`calculate_half_pixel_uvs` (already ported). `DrawTiled` can use
  the ported `tiled_quads` list to build a quad batch.
- `Flush()`/`flush_runs` segmentation: for each `DrawRun` (`texture`, `start`,
  `count`), convert the contiguous vertex range into a `Vec<SpriteQuad>` and call
  `draw_sprite_batch(TextureId { raw: run.texture + 1 }, quads, depth)`, preserving
  batch flush order. `DirectDraw`/`DrawDirectIndexed`/`MeshLayer` vertex/index
  buffers will need a `DrawIndexed`/mesh command (next step; current triangle/quad
  commands cover sprites/glyphs/primitives).
- `SetBlendState` → `set_blend`; `SetSampler` → `set_sampler`;
  `SetWorldOffset`/`ResetWorldOffset` → either apply `translate_vertex` before
  encoding (pure helper exists) or a future world-offset uniform in the shader block.
- `SetBrightlight`, `CircleOfTransparencyRadius`, `MatrixTransform`, `WorldMatrix`,
  `Viewport` (`BasicUOEffect` parameters) → next step: add an `EffectUniforms`
  command/state block; `SoftwareBackend.set_brightlight` already models one scalar.
  `ShaderHueTranslator`'s `x/y/z` triple already maps to `HueParams` and the
  `SHADER_*`/`GUMP_OFFSET` constants match `IsometricWorld.fx`.
- Emulated shader behavior (`IsometricWorld.fx PixelShader_Hue`): implemented in
  `SoftwareBackend.shade_sample` for NONE/HUED/PARTIAL_HUED/TEXT_HUE*/
  LAND/LAND_HUED/SPECTRAL/SHADOW/EFFECT_HUED, with `HUED` lookup using an optional
  512x1024 LUT (`HueSampler0`, upload via `set_hue_lut`). `LIGHTS` (`HueSampler1`)
  still needs a colored-light LUT; spectral circle transparency (`Hue.z > 1`) and
  `discard` ordering are next-step parity items.

### `SpriteFont` / `FontGlyphAtlas` / `TextureAtlas` / asset loaders

- `SpriteFont` XNB/DXT3 decoding and `layout_string`, plus `FontGlyphAtlas` packing,
  stay pure. Replace `SpriteFont.Create`'s `new Texture2D` with
  `create_texture`/`update_texture` on each atlas page (RGBA8 from decoded glyph
  bitmaps; use `update_texture` rects when packing incrementally, or re-upload the
  page after pack). Atlas page indices map to `TextureId { raw: page + 1 }`.
- Draw text: run `SpriteFont.layout_string`, map each `GlyphPlacement` to a
  `SpriteQuad.axis_aligned` using the glyph atlas page `TextureId` and source rect,
  with `HueParams { hue, shader: SHADER_TEXT_HUE or SHADER_TEXT_HUE_NO_BLACK, alpha }`,
  then `draw_sprite_batch`/`draw_sprite`. Solid/cropped glyphs use
  `create_texture_solid`.
- `Art.store`/atlas pages, `Gump`, `Texmap`, `MultiMap`, `SolidColorTextureCache`,
  `FontGlyphAtlas` upload decoded pixels via `create_texture`/`update_texture`;
  cache page `u64` ids as `TextureId { raw: page + 1 }`. Upload straight-alpha sRGB
  RGBA8; premultiply only in GPU pipelines that require it.
- `Primitives2D` (FillRectangle/DrawLine/DrawCircle/PutPixel) maps to a 1x1
  `create_texture_solid` + `draw_quad`/`draw_sprite`, or future line/triangle mesh
  commands.
- `RenderTargets`: `EnsureSizes` → `create_render_target`/resize+clear caches;
  `Draw` clears the backbuffer, draws the tiled background batch, composites
  `WorldRenderTarget` as `TextureSource.RenderTarget(world)`, applies the lights
  blend/hue, then composites `LightRenderTarget` and `UiRenderTarget`.

### SDL audio / sound

| C# / SDL surface | Mapping plan |
| --- | --- |
| `UOSound`/`UOMusic` data + `Sound` cache (`classicuo.renderer.sound`, `classicuo.io.audio_io`) | Keep pure models/traits; add native package implementing `classicuo.io.AudioDevice` (dynamic buffer stream / mixer) and `MusicStream` (MP3/ADPCM decode + streaming). |
| `DynamicSoundEffectInstance` + SDL audio device | New FFI/native backend: CoreAudio/AudioToolbox on macOS, WASAPI/XAudio2 on Windows, ALSA/PulseAudio/PipeWire on Linux (or SDL3 audio via C `Link` if matching the existing SDL dependency). Feed PCM16/float buffers through a lock-free ring buffer on an audio callback thread. |
| `MP3Stream`, UO effect decoding | Native/codec dependency (minimp3/dr_mp3 or platform codecs) or pure-Blood decoder; `classicuo.assets` already supplies raw sound bytes. |
| Mixing, resampling, volume/fades, format conversion | `pkg/audio` (polyphase resampler, WAV encode/decode, DSP, offline QA); no output device. |

Still needs FFI/native packages: audio device + codec; Metal/Vulkan/D3D12/WebGPU
rasterization; direct window surface / GPU canvas integration (or native view
hosting); `ui` already provides the FFI window shell on desktop.

### Logical vs physical sizing (Retina/DPI) and cursor scale

Window events, pointer coordinates, scene viewports and layout stay in **logical
points**. `UiWindowBackend.window_size()` reports that logical client size, while
`UiWindowBackend.pixel_size()` wraps `ui.Window.pixel_size` for the physical
backing drawable and `UiWindowBackend.backing_scale()` reports the native display
scale (falling back to the pixel/logical ratio, then `1.0`). Headless/offscreen
paths use scale `1.0` so tests stay deterministic.

Pure helpers in `types.blood` keep the conversion in one place:
`render_scale` (normalizes/clamps to `1..4`), `physical_dim` / `logical_dim`,
`surface_size`, `surface_scale_x` / `surface_scale_y`. Metal targets are allocated
at `surface_size(logical_w, logical_h, backing_scale)`. Renderers keep their
logical size for projection/layout and call `transform_commands` with the physical
target dimensions when submitting to Metal, so `BeginFrame`, quads, triangles,
viewport and scissor scale into native backing pixels. `present_gpu_layers` and
`present_world_overlay` keep the `pkg/ui` scene viewport in logical points while
binding physical-pixel external layers; the native compositor samples them into
the drawable at backing resolution. A backing-scale change requires recreating
Metal backbuffers/render targets and clearing overlay/text/atlas caches; callers
track `(logical_size, backing_scale, physical_size)` and invalidate when the scale
changes even if the logical size and graphic/cache keys are unchanged.

Game cursors use ClassicUO's **full DPI scale** (`display backing scale ×
ScreenScale`) rather than backing scale alone: `cursor_dpi_scale` normalizes it and
`cursor_scaled_size` / `cursor_scaled_hotspot` mirror ClassicUO's truncating
`(int)(value * dpiScale)` math. `load_game_cursor` rebuilds scaled cursor art even
if a slot already exists, and `select_game_cursor` clears every cached slot when
the scale changes, so the same graphic id reloads at 1×/2× with the hotspot scaled
to match the art. Switching scales on real displays still needs a hardware pass
(pointer/cursor placement across 1×↔2× screens).

### Window image upload caching and dirty-region boundary

`UiWindowBackend.present_frame` / `present_world_overlay` hash each
`SoftwareFrame` with `SoftwareFrame.content_digest` and keep a
`UiImageUploadTracker`. Identical RGBA bytes at the same dimensions skip
`ui.Window.upload_image` / `replace_image` while still stepping and presenting the
scene; resize, overlay removal, close and explicit invalidation clear the cached
digest. Counters (`UiWindowBackend.upload_stats`: uploads, skips, bytes uploaded,
revision, digest) are exposed for reports/tests. `pkg/ui` currently has no partial
`update_image`/dirty-rect host entry point, so updates remain whole-image; this
tracker is the boundary where a dirty-region uploader could be added later.

## Verification

From the isolated workspace root (`a8`):

```sh
blood test packages/graphics   # 12 tests: encoding/audit, software rasterizer, windows, PNG
blood check packages/graphics
blood lint packages/graphics   # 0 findings
blood run classicuo.graphics.main   # from packages/graphics; writes classicuo_graphics_smoke.png
```

`window_smoke.blood` (`classicuo.graphics.smoke_window.main`) is compile-checked by
`blood check`; it opens a real `ui.Window` and requires a desktop session.

## Recommended next steps

1. **Renderer adapter:** add a thin `classicuo.graphics.adapter` (or inside renderer)
   converting `classicuo.renderer.PositionNormalTextureColor4` → `SpriteQuad`,
   `DrawRun` → `draw_sprite_batch`, `ScissorStack` → encoder scissor, and
   `get_hue_vector` → `HueParams`; add `EffectUniforms` (world matrix, viewport,
   brightlight, circle-of-transparency radius) and `DrawIndexed`/mesh commands for
   `MeshLayer`.
2. **Wire asset/texture uploads:** replace omitted `GraphicsDevice`/`Texture2D`
   blocks in `Art`, `TextureAtlas`/`FontGlyphAtlas`, `SpriteFont.Create`, `Gump`,
   `Texmap`, `MultiMap`, `SolidColorTextureCache`, `RenderTargets`, `Primitives2D`
   with command encoder calls; upload `pkg/assets` hue palette as `set_hue_lut` for
   software parity and as a GPU texture for the shader.
3. **Native GPU backend:** implement Metal (macOS, Objective-C/C FFI) first behind
   the same `CommandSink`/`WindowBackend` seam (or an in-repo `gpu.Gpu` raw-handle
   layer), port `IsometricWorld.fx` to MSL/WGSL (using `pkg/shader` CPU reference for
   golden tests), then Vulkan/wgpu and D3D12. Keep `AuditBackend` + `SoftwareBackend`
   as CI oracles.
4. **Audio backend:** create `classicuo.audio.native` implementing
   `classicuo.io.AudioDevice`/`MusicStream` over CoreAudio/WASAPI/ALSA (or SDL3
   audio FFI), add MP3/ADPCM decode and a ring-buffered mixer using `pkg/audio`
   resampling/format helpers; test headless with `MemoryAudioDevice` first.
5. **UI/window polish:** map `HostEvent` keys to the ported SDL key codes, add
   multi-window/multiple `UiWindowBackend` support and clipboard/IME if needed;
   eventually expose a GPU-backed surface instead of CPU image upload.
6. **Upstream gaps to file:** `pkg/image` needs a public `Image` constructor and
   accessors (`from_rgba`, `pixels`, `width`, `height`) to drop local PNG encoding
   and use `image.diff` golden tests; `pkg/ui` could expose a public `ui.Size`
   constructor and a headless image-upload fake; `pkg/gpu` needs a native backend /
   raw-handle bridge; `pkg/audio` needs an output-device adapter.
