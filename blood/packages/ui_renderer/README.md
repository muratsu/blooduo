# classicuo.ui_renderer

Draws `classicuo.ui.Ui` control trees to a frame through the existing
`classicuo.renderer.Renderer` / `GpuBatcher2D` / `CommandEncoder` command stream
and `classicuo.graphics.SoftwareBackend`. It replaces ClassicUO's `AddToRenderLists`
draw lambdas for UI controls with a single deterministic tree walk.

- Uses real gump/art textures from a `UiTextureProvider` (`UODataSet` or an
  in-memory provider) with a texture cache.
- Falls back to deterministic coloured panels, sprites and a tiny 5x7 bitmap
  font when no provider / font / texture is available, so UI renders headlessly
  without UO archives.
- Renders to an active `Renderer` frame, a standalone `SoftwareFrame`, or over an
  existing world `SoftwareFrame`.

## Files

| File | Responsibility |
| --- | --- |
| `package.blood` | Manifest (`classicuo.ui_renderer` v0.1.0) and deps. |
| `types.blood` | `UiStyle`, `UiDrawOptions`, `UiDrawStats`, `UiTextureImage`, `UiTextureProvider`, `UiNoTextures`, `UiMemoryTextures`, `UODataSet` provider impl, fallback hue palette. |
| `cache.blood` | `UiTextureCache` (gump/art/text/solid textures, negative misses) and `UiCachedTexture` / `UiTextureCacheStats`. |
| `font.blood` | `GpuSpriteFont` text path and the fallback 5x7 bitmap font rasterizer/cache. |
| `render.blood` | Tree walk, scissor/ScrollArea clipping, every `ControlKind` renderer, public draw APIs and `UiRenderer`. |
| `ui_renderer_tests.blood` | Synthetic tree tests with pixel, stats, clipping, caching, UODataSet adapter, GpuSpriteFont, overlay, ButtonTileArt and PNG smoke checks. |

## API

```blood
// Draw onto the currently active Renderer frame (e.g. after a world pass).
let stats = draw_ui(mut renderer, ui, provider)?

// With options / optional GpuSpriteFont / caller-owned cache.
let stats = draw_ui_with(mut renderer, ui, provider, UiDrawOptions {})?
let stats = draw_ui_font(mut renderer, ui, provider, .Some(font), UiDrawOptions {})?
let stats = draw_ui_cached(mut renderer, ui, provider, mut cache, .Some(font), opts)?

// Standalone frame (fresh renderer/cache).
let (frame, stats) = render_ui_frame(width, height, ui, provider, clear, opts)?
let (frame, stats) = render_ui_frame_font(width, height, ui, provider, clear, font_opt, opts)?

// Composite one UI tree over an existing world SoftwareFrame.
let (frame, stats) = draw_ui_over_frame(world_frame, ui, provider, font_opt, opts)?

// ButtonTileArt overlay at control screen position + tile offset.
let stats = draw_button_tile_art(mut renderer, ui, tile, provider, mut cache, opts)?
```

Stateful renderer (owns its `Renderer`, software backend, texture cache, font
and style; cached texture uploads persist across frames):

```blood
let mut uir = UiRenderer.new(640, 480)
uir.set_font(move font)                 // optional GpuSpriteFont
uir.style = UiStyle.new()               // optional colour overrides
let (frame, stats) = uir.render_frame(ui, set, clear, UiDrawOptions {})?
let png = uir.render_png(ui, set, clear, UiDrawOptions {})?
let cache = uir.cache_stats()
```

GPU overlay rendering (`UiOverlayCache.render_gpu`) keeps the UI tree/canvas in
logical points (`width`/`height`) while rendering into `target_w x target_h`
physical backing pixels with an explicit `scale_x`/`scale_y`/offset transform.
Changing the target dimensions (for example 1×↔2× backing scale) recreates the
Metal backend and persistent texture cache, so text/glyph/art textures refresh
for the new backing resolution.

Texture providers:

```blood
// Real UO data:
let set = UODataSet.load(options)
let (frame, stats) = uir.render_frame(ui, set, clear, opts)?

// Synthetic / in-memory:
let provider = UiMemoryTextures.new()
provider.add_gump_solid(0x0BB8, 8, 8, [80, 80, 100, 255])
provider.add_gump(5, UiTextureImage.new(w, h, rgba_pixels))
provider.add_art_solid(0x1000, 8, 8, [0, 200, 0, 255])

// No textures at all (fallback only):
draw_ui(mut renderer, ui, UiNoTextures.new())?
```

`UiDrawOptions` fields: `style`, `alpha`, `depth`, `draw_base_backgrounds`,
`draw_placeholders`, `caret_visible`, `clip_to_viewport`, `viewport`,
`text_scale`.

`UiDrawStats` counts nodes visited/drawn/skipped, per-control draws
(`panels_drawn`, `gumps_drawn`, `sprites_drawn`, `buttons_drawn`,
`labels_drawn`, `texts_drawn`, `text_glyphs_drawn`, `entries_drawn`,
`carets_drawn`, `checkboxes_drawn`, `scrollbars_drawn`, `comboboxes_drawn`,
`lines_drawn`), `scissor_pushes`, `draw_calls` (batcher delta),
`texture_draws`, `fallback_draws`, `real_textures`, `fallback_textures`,
`clipped_primitives`, and text cache hits/misses.

## Tree and control coverage

- Walk: `ui.root` children in paint order; child `page == 0 || page == active_page`;
  `is_disposed` / `!is_visible` skip subtrees; control origin is
  `parent + x + offset_x/y` while children inherit `parent + x` (matches
  `Ui.hit_test`). `ScissorControl(do_scissor)`, `ScrollArea` and `ResizePic`
  clip descendants (renderer scissor push/pop + geometric crop for every
  primitive); the UI pass resets/restores the renderer camera matrix.
- `Gump`: fallback panel + highlight stripe, count `gumps_drawn`.
- `Base`: editable/keyboard Base controls render a text entry (value from
  `label.text`, focus border when `is_focused`/`ui.keyboard_focus`, caret after
  measured text when `caret_visible`); other Base nodes get a subtle fallback
  background when `draw_base_backgrounds` is true.
- `HitBox`: NiceButton marker (`button.graphic_normal == 0x4E42`) draws a
  button panel with selected (`tag != 0`) state.
- `Button` / `ButtonTileArt`: display graphic from
  `Ui.button_display_graphic` (pressed > over > normal), real gump texture when
  available else state-coloured panel; caption with hover/font hue, optional
  `font_center`; `draw_button_tile_art` overlays cached static art at
  `screen(control) + offset + tile_x/y`.
- `Label` / `HoveredLabel` / `CroppedText`: alignment, hue (HoveredLabel picks
  selected/over/normal hue and selection background when
  `draw_background_current_index`), `style.black_border`, `style.cropped`,
  `max_width` crop/wrap (wrap for HTML), `is_html` tag/entity stripping.
- `Html` text is rendered whenever `label.is_html` is true (the headless
  `HtmlControl` helper stores text outside `Control`, so callers project it
  into a Label's label state or set `label.is_html`).
- `Checkbox` / `RadioButton`: active/inactive gump texture when available,
  fallback check box/radio dot, caption text.
- `DataBox`: transparent layout container; children drawn in order.
- `Line`: packed colour fill (`Ui.line_color_rgba`).
- `ColorBox` / `ClickableColorBox`: deterministic hue swatch; Clickable paints
  its swatch over its background child (inset 3px like C#).
- `StaticPic`: cached static art (`art_static`) scaled to control bounds, else
  deterministic fallback sprite with hue tint.
- `AlphaBlendControl`: black overlay scaled by `control.alpha`.
- `CheckerTrans`: alternating 8px checker blocks in style colours.
- `GumpPic`: cached gump texture, else fallback sprite.
- `GumpPicTiled`: cached texture tiled over bounds, else fallback checker tile.
- `GumpPicWithWidth`: tiles/crops gump texture to `percent` width (clamped to
  control width), else partial fallback sprite.
- `ResizePic`: 9-slice using `Ui.resize_pic_piece_graphic` pieces and cached
  textures (C# draw sizes/tiling/offsets), else fallback gump panel.
- `ScrollFlag`: cached `BUTTON_FLAG`/`BUTTON_UP`/`BUTTON_DOWN` gumps, else
  track, arrow buttons and flag thumb at `Ui.scroll_slider_y`.
- `ScrollBar`: cached `BUTTON_UP_0`/`BUTTON_DOWN_0`/`SLIDER`/`BACKGROUND_0`
  gumps, else track, arrow caps and thumb using `ScrollBarMetrics`.
- `ScrollArea`: clips children to area bounds; children use the offsets written
  by `Ui.scroll_area_update`; scrollbar is a normal visible child.
- `Combobox`: fallback background when no ResizePic child, selected/empty text
  when no label child, fallback arrow when no GumpPic child; the modal dropdown
  built by `Ui.combobox_request_dropdown` renders as its own Gump with
  ResizePic, ScrollArea and HoveredLabel rows.
- Text: `GpuSpriteFont` when supplied (through `Renderer.draw_text`, scissored to
  the clip), else the 5x7 fallback bitmap font cached as RGBA text textures.
  Fallback text handles ASCII 32..126 (other scalars become `?`), newlines,
  word wrapping, alignment, hue palette override and 1px black border.

## Limitations

- No native Metal/Vulkan/D3D backend: output goes through `classicuo.graphics`
  commands and `SoftwareBackend` (or any future command sink).
- `GpuSpriteFont` uses the text-hue shader; coloured text needs a hue LUT set on
  the renderer/software backend (without one glyphs render white/grayscale).
  Black borders and HTML wrapping use the GpuSpriteFont's own metrics; per-line
  alignment is applied by the renderer.
- UO bitmap fonts (`fonts.mul` / `unifont*.mul`) are not wired; the fallback
  bitmap font is used unless a `GpuSpriteFont` is supplied.
- `ScrollArea.scissor` insets (e.g. `Rect { y: 16, height: -32 }`) still drive
  `Ui.scroll_area_update` layout, but the draw clip uses the full control bounds
  so the scrollbar child remains visible.
- `HtmlControl` text lives in the helper struct, not in the Ui arena; only
  `label.is_html` text in the tree is drawn. `StbTextBox` state is external to
  `Control`, so text entry draws `label.text` and a deterministic caret (no
  blink/selection highlight).
- `ButtonTileArt` tile art fields are not stored on `Control`; use the
  `draw_button_tile_art` overlay helper with the ported `ButtonTileArt` value.
- Text entry focus/caret is static (always visible when focused and
  `caret_visible`), not time-blinked; scrollbar/hover visuals use current
  state flags, not animation timers.
- `draw_ui*` one-shot helpers create a fresh texture cache per call. For
  multi-frame rendering reuse `draw_ui_cached` or `UiRenderer` so textures are
  not re-uploaded each frame and remain present in the same software backend.
- No culling/atlas packing: each texture/gump/text is its own cached texture;
  fallback tiled/checker fills cap cell counts for very large controls.

## Overlay caching

`UiOverlayCache` wraps a persistent `UiRenderer` and caches the transparent
in-game overlay frame by a deterministic digest of the full render-relevant UI
tree (controls, children, geometry, labels/button/checkbox/scroll/combobox state,
tooltips, hover/focus), `UiDrawOptions`/style, viewport, clear colour, provider
(dataset) identity and a caller external key (map/dataset revision/cursor/animation
inputs). Unchanged frames reuse cached pixels and stats; resize, provider changes
or explicit invalidation (login/reappearance/CPU fallback) recreate the renderer or
clear cached textures. `UiWindowBackend` separately hashes frame pixels
(`SoftwareFrame.content_digest`) and skips `upload_image`/`replace_image` when
content and dimensions are unchanged, counting `uploads`, `skips`,
`bytes_uploaded` and monotonic upload revisions. Dirty-region uploads are not yet
possible because the `pkg/ui` host ABI exposes only whole-image replacement.

## Verification

```sh
PATH="$HOME/.blood/bin:$PATH"
blood check packages/ui_renderer
blood test packages/ui_renderer
blood lint packages/ui_renderer
```

Tests cover: fallback gump panel/pic/label/button normal-hover-pressed pixels;
checkbox/radio/text entry/caret/scrollbar/combobox pixels; combobox dropdown
modal gump; in-memory gump/art textures + cache hits/uploads across frames;
synthetic `UODataSet` gump archive adapter; scissor and ScrollArea clipping;
page/visibility/disposal/offset; `GpuSpriteFont` glyph quads; world-frame
overlay compositing; `ButtonTileArt` overlay; ResizePic 9-slice, tiled/width
gump pics, Line/ColorBox/ClickableColorBox/AlphaBlend/CheckerTrans/ScrollFlag;
hovered-label selection; and a standalone PNG smoke test (signature + IHDR
dimensions).
