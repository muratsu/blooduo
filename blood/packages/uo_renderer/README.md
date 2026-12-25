# classicuo.uo_renderer

Headless-real UO world renderer and scene composer for the Blood port. It connects decoded
`classicuo.asset_set.UODataSet` data to the `classicuo.renderer.GpuBatcher2D` /
`GpuTextureManager` command stream and the `classicuo.graphics` backends
(`SoftwareBackend`, `AuditBackend`, future window backends).

Everything is deterministic and CPU-verifiable; tests use synthetic preloaded UO byte images and
never read real UO data files.

## Files

| File | Responsibility |
| --- | --- |
| `package.blood` | Package manifest (`classicuo.uo_renderer` v0.1.0) and workspace/Blood deps. |
| `types.blood` | Public scene/camera/entity/HUD/light/cache/stats types and builders. |
| `math.blood` | Isometric tile/static/mobile screen math, culling, hue vectors, `HueSampler0` LUT builder. |
| `cache.blood` | Lazy decode + `GpuTextureManager` upload cache for art/land, art/static, gumps, texmaps, lights, text. |
| `render.blood` | Land/static/multi/mobile/item/effect/light/gump/text scene composer, `UorWorldRenderer`. |
| `uo_renderer_tests.blood` | Synthetic dataset render tests, hue/texmap/light/effect/multi/culling tests and PNG smoke artifact. |

## API

```blood
let scene = UorScene.new(UorCamera.new(player_x, player_y, player_z))
scene.add_entity(UorEntity.new(serial, .Mobile, x, y, z, body_graphic).with_hue(hue))
scene.add_gump(UorGump.new(0x0010, 10, 8))
scene.add_text(UorText.new("Hello", 10, 20))
scene.add_light(UorLight.new(1, light_x, light_y))

let renderer = UorWorldRenderer.new(640, 480)
let (frame, stats) = renderer.render_frame(set, scene)?
// or one-shot:
// let (frame, stats) = render_scene_to_software(set, mut batcher, mut cache, scene, scene.clear, mut software)?
```

Public entry points:

- `render_scene(set, batcher, cache, scene, clear)` — encodes a frame (`begin_frame`, draws,
  `end_frame`, `present`); drain with `batcher.take_commands()` for audit/software/window sinks.
- `render_scene_to_software(set, batcher, cache, scene, clear, software)` — renders and submits to a
  caller-owned `SoftwareBackend`, returning `(SoftwareFrame, UorFrameStats)`.
- `UorWorldRenderer` — owns `GpuBatcher2D`, `UorAssetCache` and `SoftwareBackend` so texture cache
  entries and backend resources persist across `render_frame` calls (`set_hue_lut`, `cache_stats`).
  `new_scaled(width, height, pixel_scale)` keeps layout/projection logical while allocating the
  Metal target at `surface_size(width, height, pixel_scale)` and transforming the command stream
  into physical backing pixels (`surface_size()` reports that target size).
- `UorAssetCache` — `art_land`, `art_static`, `gump`, `texmap`, `light`, `text`, `stats`, `clear`.
- Positioning: `iso_base`, `tile_center`, `tile_screen`, `static_dest`, `mobile_dest`,
  `cull_tile_range`, `rect_visible`.
- Hue/lighting: `hue_vector`, `hue_params`, `land_hue_vector`, `build_hue_lut`.
- `pixels_to_rgba8` — ClassicUO packed ABGR (`0xAABBGGRR`, R low byte like
  `HuesUtility.color16_to_32`) to straight RGBA8.

`UorScene` switches: `season`/`season_foliage`/`use_seasonal_graphics`, `prefer_texmaps`,
`draw_land`, `draw_map_statics`, `draw_entities`, `draw_gumps`, `draw_texts`, `draw_lights`,
`brightlight`, `clear`. Runtime overlays: `scene.set_tooltip(UorTooltip { ... })` draws the
session tooltip snapshot/layout (black background, gray outline, HTML tooltip parsed into per-tag/<basefont>/notoriety/item color runs with plain OPL fallback)
after world/UI text; `scene.set_death_screen(UorDeathScreen { ... })` draws the centered
`GameScene.CheckDeathScreen` "You are dead." overlay (white text, black border, font 3)
last and counts it in `UorFrameStats.death_screens_drawn`;
`scene.set_animated_static_offset(graphic, offset)` applies the session
`AnimatedStaticsManager` art offset to statics/multis/items. `UODataSet.with_map_patches` and
`with_live_map_files` make map-patch (`mapdif`/`stadif`) and UltimaLive chunk overrides visible
to `map_block*`/`map_cell_at`/`map_statics*` and the world renderer.

## Asset coverage

- **Art (`art.mul`/`artidx.mul`, `artLegacyMUL.uop`, loose `Art/Land`/`Statics`)** — land art,
  static art, item art, mobile body fallback art, effect art, multi components. Decoded through
  `UODataSet.art_land` / `art_static` and cached as per-entry GPU textures.
- **Land texmaps (`texmaps.mul`/`texidx.mul`, `TexTerr.def`)** — `prefer_texmaps` draws a valid
  texmap as a stretched land diamond through `GpuBatcher2D.draw_stretched_land` (flat Y offsets and
  normals) with `SHADER_LAND`/`SHADER_LAND_HUED`, falling back to land art when missing.
- **Map (`map*.mul`, `staidx*.mul`, `statics*.mul`)** — reads map cells through `map_block_at` and
  map static blocks through `map_block_size`/`map_statics`, clips to map size and viewport tile range,
  draws land back-to-front by `x+y` diagonal and statics/entities by tile depth key.
- **Multis (`multi.mul`/`multi.idx`, UOP collections)** — expands `UODataSet.multi` visible
  components at entity position + component offset and draws each component's static art.
- **Gumps (`gumpart.mul`/`gumpidx.mul`, `gump.def`, `Gumps/*.gump`)** — HUD gumps sorted by layer,
  with `GetHueVector(..., gump: true)` hue mode and vertex alpha.
- **Fonts (`fonts.mul`, `unifont*`) / hues (`hues.mul`, `radarcol.mul`)** — bitmap text rendered
  by `FontsLoader.generate_ascii` with `HuesLoader` color lookup, cached by
  `(font, hue, flags, width, text)`; `build_hue_lut` converts `hues.mul` to the 512x1024
  `HueSampler0` RGBA LUT for `SoftwareBackend.set_hue_lut`.
- **Tile data (`tiledata.mul`, `art.def` remap, `TileArt` flags)** — partial-hue flags and foliage
  checks feed hue/animation; seasonal land/static mapping uses `classicuo.game` season tables.
- **Lights (`light.mul`/`lightidx.mul`)** — additive light sprites with `SHADER_LIGHTS`/`SHADER_HUED`
  hue vectors; `light` textures are cached like art.

## C# drawing paths replaced

| ClassicUO C# path | `classicuo.uo_renderer` equivalent |
| --- | --- |
| `GameScene.DrawWorld` / `FillGameObjectList` / `RenderLists.DrawRenderLists` object passes | `render_scene` land → map statics/multi/entities sorted by depth → lights → gumps → text. |
| `GameScene.GetViewPort` (`winDrawOffsetX/Y`, tile/pixel ranges) + `GameObject.UpdateRealScreenPosition` | `UorCamera` + `tile_center`/`tile_screen`/`cull_tile_range`; `iso_base` matches `chunk_base_position`. |
| `LandView.Draw` (`GetLand`, `SHADER_NONE`/`SHADER_HUED`, stretched `SHADER_LAND*`, texmap `DrawStretchedLand`) | `uor_draw_land_layer` with land art or texmap stretched quad, seasonal land graphic and foliage skip. |
| `View.DrawStatic` / `StaticView.Draw` / `ItemView.Draw` (`GetArt`, `GetHueVector`, `DrawStaticAnimated` base quad) | `UorAssetCache.art_static` + `static_dest` + `hue_params`; items/statics/effects use static art placement. |
| `GameEffectView.Draw` / `LightningEffectView.Draw` blend states | `UorEntity.effect_blend` + `uor_effect_blend_mode` map Normal/ScreenRed to alpha, Screen/ScreenMore to the One/One `_screenBlendState`, and Multiply/ScreenLess/NormalHalfTransparent/ShadowBlue to the matching `classicuo.graphics` blend states; lightning is forced additive. |
| `MultiView.Draw` (`Multi` components from `multi.mul`) | `UorEntityKind.Multi` expansion into `.MultiPart` sprites. |
| `MobileView.Draw` base body quad / `Animations.GetAnimationDimensions` anchor | `mobile_dest` + mobile art fallback (see gaps for layered animation). |
| `GameScene.PrepareLightsRendering` light quads + additive blend | `uor_draw_lights` with cached `light.mul` textures, additive blend, `SHADER_LIGHTS`/`SHADER_HUED`. |
| `Gump` texture quads / `View.DrawGump` | `UorAssetCache.gump` + `UorGump` layer-sorted quads with gump hue mode. |
| `RenderedText`/`FontsLoader.GenerateASCII` world text blits / `RenderLists.AddGumpNoAtlas` | `UorAssetCache.text` (`FontsLoader.generate_ascii`) + `UorText` layer-sorted quads. |
| `ShaderHueTranslator.GetHueVector` and `HuesLoader.CreateHuesPalette`/shader LUT | `hue_vector`/`hue_params`/`land_hue_vector` and `build_hue_lut`. |
| `Texture2D` asset uploads in `Art`/`Gump`/`Texmap`/`Light`/font loaders | `UorAssetCache` lazy ABGR→RGBA8 conversion and `GpuBatcher2D.create_texture`. |

## Remaining gaps

- **Layered mobile animation / paperdoll**: mobiles render one static art frame (`graphic` looked up
  in static art) via `mobile_dest`; animation group/direction/frame selection, mounts, equipment
  layers, shadows, corpses and health bars are not composed yet. `UODataSet.animation_*` exists and
  can feed a future mobile frame cache.
- **Stretched land topology**: texmap stretched path uses zero neighbor Y offsets and flat normals;
  water wave animation and slope normals from neighboring cells are not computed, and zoomed
  texmaps use a scaled diamond quad instead of slope vertices.
- **C# draw-order parity**: full ClassicUO chunk/depth-stencil ordering, transparency tests, circle
  of transparency, roof hiding, `maxGroundZ` filtering and foliage gradient alpha are simplified to
  land diagonals + tile-depth sprite sort. Season alpha only hides non-evergreen foliage in
  winter/desolation; gradual alpha fading is not implemented.
- **TileArt extended art**: `TileArt` metadata is available in `UODataSet` but only `tiledata.mul`
  flags are consulted; UOP `tileart` appearance/light overrides are not applied to the draw pass.
- **Lights**: no ambient darkness/light map render target or alt-light blend, only additive light
  sprites; `SoftwareBackend` does not yet implement colored `SHADER_LIGHTS` palette sampling.
- **HUD/UI integration**: gumps/texts are direct atlas-less quads here (no `UIManager` control tree,
  scroll areas, click/drag hit testing, scissor clipping or render-target compositing). The world
  tooltip overlay is rendered from a prebuilt `UorTooltip`; full UI trees still draw through
  `classicuo.ui_renderer`. Text is baked with `generate_ascii`/Unicode fonts; tooltip HTML is
  parsed per tag (`<basefont>`/notoriety/item colors) and composed into glyph runs with the profile
  fallback hue for default-color text.
- **GPU/backend**: no native Metal/Vulkan/D3D shader backend; renderer emits the existing
  `classicuo.graphics` command stream and relies on `SoftwareBackend`/`AuditBackend`.
- **Atlas packing**: each art/gump/texmap/light/text gets its own texture instead of packing into
  `TextureAtlas`/`SpriteFont` pages; fine for headless correctness, not yet batched into few draw
  calls.

## Frame caching and traversal counters

- **Static map-chunk cache (`UorAssetCache`)** — pre-filtered map statics (buildings,
  walls, trees, etc.) are cached per `(map, 8x8 block, season/foliage/roof flags)`
  in a bounded FIFO (`UOR_STATIC_CHUNK_MAX_ENTRIES = 128`,
  `UOR_STATIC_CHUNK_MAX_SPRITES = 8192`). Cached entries store immutable static
  descriptors; depth `order`/sequence numbers are assigned when merging into the
  frame so painter order and pixels stay identical to uncached traversal. The cache
  is invalidated when `UorScene.map_revision` changes (session map patches,
  UltimaLive edits, map changes) or when the dataset fingerprint/map changes.
- **Dynamic state stays per-frame** — mobiles, equipment layers, mounts, items,
  multis/house entities, spell effects, weather, lights, gumps, texts, tooltips,
  world-map overlays and land/texmap water animation are never cached in static
  chunks. Land cells are still streamed per frame because stretched texmap normals
  sample neighboring tiles across block boundaries.
- **Allocation/sort reductions** — hidden roof filtering compacts the sprite buffer
  in place; sprite sorting is skipped when already depth-ordered; gump/text layer
  ordering avoids cloning element vectors, reuses source order when already sorted
  and otherwise sorts a small index buffer with stable `(layer, original index)`
  tie-breaks matching `sort_by` stability.
- **Counters** — `UorFrameStats` exposes `static_chunk_hits/misses`,
  `sprite_sort_runs/skips`, `gump_sorts/gump_order_reuses` and
  `text_sorts/text_order_reuses`; `UorCacheStats` exposes bounded entry/sprite
  counts, total hits/misses, evictions and invalidations.

## Verification

```sh
PATH="$HOME/.blood/bin:$PATH"
blood check packages/uo_renderer
blood test packages/uo_renderer
blood lint packages/uo_renderer
```

Tests render synthetic land/art/map-statics/multi/mobile/item/effect/gump/text/texmap/light/hues
data to `SoftwareBackend`, assert expected pixel colors, draw/cull/cache counts, same-cache reuse,
audit command counts, hue LUT/texmap/light/effect paths, and write a 160x120 PNG smoke artifact to a
temporary directory and verify its IHDR dimensions.
