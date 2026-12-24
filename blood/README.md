# BloodUO — Blood port workspace

This directory is the incremental Blood port of ClassicUO. The C# tree under `../src` stays as the
reference implementation and remains untouched while modules are ported bottom-up.

## Commands

```sh
export PATH="$HOME/.blood/bin:$PATH"
cd blood
blood test          # inner loop
blood check         # finish gate
blood lint          # finish gate
```

## Layout

| Blood package | C# source | Status |
| --- | --- | --- |
| `packages/utility` | `src/ClassicUO.Utility` | Started: StringHelper/CP1252, HuesHelper, UInt16Converter, TextFileParser, MathHelper, ClientVersion, Easings, AverageOverTime, FileSystemHelper, BWT, Adler32, ZLib, Crypter, ColorQuantizer, Extensions, Profiler, Logging, StbRectPack, UnsafeMemoryManager, PlatformHelper, QueuedPool, ValueStringBuilder, RandomHelper |
| `packages/collections` | `src/ClassicUO.Utility/Collections` | Started: CollectionHelper, ReadOnlyArrayView, Bag, Deque, PooledList, OrderedDictionary |
| `packages/io` | `src/ClassicUO.IO` | Started: StackDataReader/Writer, UOFileIndex, UOP hash/index/fill, DefReader, UOFilesOverrideMap, file-backed FileReader/FileBacked/UOFile/UOFileMul, Audio Sound/UOSound/UOMusic models |
| `packages/assets` | `src/ClassicUO.Assets` | Started: headless decoders for URL cache, string dictionary, hues, lights, texmaps, skills, speeches, cliloc, tiledata, animdata, verdata, multi/multimap, TileArt, professions, gumps, animations, sounds, art, maps, fonts, UOFileManager |
| `packages/network` | `src/ClassicUO.Client/Network` | Started: CircularBuffer, Huffman, NetStatistics, PacketsTable, LoginCrypt, MD5/Blowfish/Twofish behaviours, EncryptionHelper, outgoing packet builders (all 120 methods), NetClient, socket wrappers, PacketLogger, Plugin/PluginHost |
| `packages/game` | `src/ClassicUO.Client/Game` | Started: SerialHelper, full game data tables (all spell schools, abilities, paperdoll order, entity flags, etc.), Pathfinder, EntityCollection, ItemHold, Weather, LinkedObject, NewLegacySeason, full headless manager set, and GameObjects |
| `packages/world` | `src/ClassicUO.Client/Game` (root) | Started: World, GameActions, GameCursor, UltimaLive, UoAssist, ChunkMesh |
| `packages/client` | `src/ClassicUO.Client` (root) | Started: Client/GameController lifecycle models, PluginHost, CuoEnvironment, DllMap parsing, boot/argument planning |
| `packages/scenes` | `src/ClassicUO.Client/Game/Scenes` | Started: Scene lifecycle, LoginScene, GameScene, RenderLists, drawing sort, input routing |
| `packages/packets` | `src/ClassicUO.Client/Network/PacketHandlers.cs` | Started: headless packet dispatch + all 5 handler ranges (dispatch, TargetCursor..DropItemAccepted, DeathScreen..UnicodeTalk, DisplayDeath..DisplayClilocString, UnicodePrompt..BoatMoving, PacketList..ApplyTrans) |
| `packages/resources` | `src/ClassicUO.Client/Resources` | Started: all 680 resource strings, culture table lookup, formatting, embedded asset names |
| `packages/bootstrap` | `src/ClassicUO.Bootstrap` | Started: bootstrap plugin host, library loader adapters, internal plugin/reflection model, startup/crash flow |
| `packages/embed` | `external/FileEmbed` | Started: file discovery/globbing, CUOEMB01 embed format read/write, diagnostics, source/byte-table emission, resource payload helpers |
| `packages/graphics` | FNA/renderer backend | GPU command encoder, software rasterizer, headless audit backend, `pkg/ui` window backend, PNG smoke output |
| `packages/ui_renderer` | UI draw layer | Renders `classicuo.ui.Ui` control trees to `Renderer`/software frames with real gump/art textures or fallbacks, labels/fonts, controls, clipping, caching |
| `packages/uo_renderer` | classic game scene renderer | Real asset-driven isometric world renderer: land/statics/art/gumps/text/texmaps/lights/hues/multis via `UODataSet` + GPU/software backend |
| `packages/asset_set` | full UO data loading | Unified `UODataSet.load` for all ported asset decoders with verdata/art.def/override/loose-file handling and diagnostics |
| `packages/audio_engine` | audio playback backend | PCM/WAV decode+encode, mixer/voices/fades/streaming, AudioDevice adapters, WAV file backend, macOS CoreAudio AudioQueue backend |
| `packages/mp3` | `external/MP3Sharp` | Bit-exact MPEG-1/2/2.5 Layer III decoder, seekable PCM stream, `MusicStream`/file adapter, reference-fixture tests |
| `packages/netio` | real socket transport | Non-blocking TCP, RFC6455 WebSocket and wss:// TLS clients (native SecureTransport/OpenSSL shims), ICMP echo + TCP-fallback server ping probes, HTTP CONNECT proxy, redirect/subprotocol/cookie/header and permessage-deflate handshake support, NetClient/Socket driver integration, loopback tests |
| `packages/session` | end-to-end client session | Unified dispatch for all 5 packet handler parts, UIManager/UODataSet hooks, login/character/container/party/chat/target/house/trade flows, UI tree snapshots/input/gump responses, frame tick, outgoing bytes/render commands |
| `packages/app` | runnable integration | CLI app: `--self-check`, `--render-demo`/`--world-demo`, `--window`, `--live --connect`, and `--interactive` rendered login/character-selection/character-creation/in-game gump UI |
| `packages/input` | `src/ClassicUO.Client/Input` | Started: keyboard/mouse event types and state, SDL key codes, KeysTranslator |
| `packages/login_ui` | login/server/character/creation screens | Interactive `classicuo.ui` control-tree login flow: account/password, server list, character selection/delete, character creation, popup dialog, session action dispatch |
| `packages/configuration` | `src/ClassicUO.Client/Configuration` | Started: Settings, Profile, ConfigurationResolver, ProfileManager, JSON point/rect converters |
| `packages/renderer` | `src/ClassicUO.Renderer` | Started: headless renderer core + GPU pipeline over `classicuo.graphics` (textures, batch2d, sprite fonts, mesh layer, renderer frame/present APIs) |
| `packages/textedit` | `src/ClassicUO.Utility/StbTextedit` + book/text controls | Started: text editing state machine, BookDocument/BookPages, StbTextBox, LongTextBox |
| `packages/ui` | `src/ClassicUO.Client/Game/UI` | Started: headless control tree, layout/hit testing/events, gump lifecycle, basic + remaining controls (ColorPickerBox, HtmlControl, HotkeyBox, HSliderBar, ContextMenu, MacroControl, ItemGump, PaperDollInteractable, etc.), scrollbars/scroll areas, combobox, tooltips |
| `packages/uimanager` | `src/ClassicUO.Client/Game/Managers/UIManager.cs`, `TextRenderer.cs` | Started: gump registry/layering/routing/drag/focus and text renderer draw-order/hit-testing model |
| `packages/gumps` | `src/ClassicUO.Client/Game/UI/Gumps` | Started: headless gump state/layout/event models (OptionsGump, WorldMapGump, HouseCustomizationGump, Login/CharCreation, Container, Paperdoll, Trading, Journal, CombatBook, RaceChange, etc.) |

## Ported modules

- `classicuo.utility`
  - `StringHelper`: CP1252 conversion, safe-char filtering, casing helpers, abbreviation formatting.
  - `HuesHelper`: BGRA/ARGB packing, 15-bit hue conversion, grayscale.
  - `UInt16Converter`: permissive decimal/hex/negative parsing.
  - `TextFileParser`: delimiter/comment/quote tokenizer across lines.
- `classicuo.io`
  - `StackDataReader`: bounds-checked numeric readers, ASCII/UTF-16/UTF-8 string decoding with the
    original fixed-length, null-termination and safe-char rules.
  - `StackDataWriter`: growable endian writer with seek/patch, zero padding, CP1252/UTF-16/UTF-8 text.

## Next steps

1. Remaining pure utility modules (`MathHelper`, `ClientVersion` parsing, `Easings`, collections).
2. `DefReader`, `UOFilesOverrideMap` and then file-backed IO (`UOFile`, `UOFileMul`, `UOFileUop`).
3. Asset loaders (`ClassicUO.Assets`), starting with headless format decoders.
4. Network packet framing and handlers, then renderer/UI behind Blood's `gpu`/`ui` packages.

Note: the C# `CapitalizeWordsByLimitator` test expects the first word after `". "` to be
capitalized, while the C# implementation capitalizes the delimiter-following scalar (the space).
The port follows the implementation.
