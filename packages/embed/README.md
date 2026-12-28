# blooduo.embed

Headless Blood port of [FileEmbed](https://github.com/NFH/FileEmbed)'s file-embedding core
(C# source generator under `reference/ClassicUO/external/FileEmbed`). The package keeps FileEmbed's
validation rules, diagnostics, UTF-8 literal rules, hint-name mapping and byte payload
semantics, and adds the pieces a headless Blood runtime needs: deterministic file
discovery/globbing/filtering, a binary container writer/reader, and Blood byte-table /
source emission.

No package dependencies; private helpers are prefixed `emb_`.

## Modules

- `diagnostics.blood` — FileEmbed01..FileEmbed13 diagnostics, message templates,
  `EmbedRequest` offset/length/max-size validation, method-signature validation and
  `FileEmbed_MaxEmbedSize` parsing.
- `format.blood` — `EmbedEntry`, `EmbedTable`, FileEmbed offset/length slicing, and the
  deterministic `CUOEMB01` binary container (`encode`/`decode`).
- `discovery.blood` — recursive `std.sys.Fs` discovery, glob matching (`*`, `?`, `**`,
  `[abc]`/`[a-z]`/`[!abc]`), extension/hidden/size filters and forward-slash relative
  path normalization.
- `emit.blood` — FileEmbed-compatible hint names (`EMBEDDED__<fileName>.g.cs`), duplicate
  suffix allocator, path-to-symbol mapping, UTF-8 literal eligibility/escaping, C#-compatible
  byte-array/value helpers and deterministic Blood source emission (`Vec<u8>` byte table).
- `assets.blood` — helper for `blooduo.resources`' embedded asset payloads
  (`cuologo.png`, `game-background.png`): load named files from a root, build a table from
  in-memory bytes, and look up exact payloads by path/basename/id. New file only; the
  resources package is untouched.

## Binary container (`CUOEMB01`)

All integers are little-endian:

```
Header (20 bytes)
  magic         [8]  b"CUOEMB01"
  version       u32  1
  entry_count   u32
  reserved      u32  0

Entry (entry_count times, stored order)
  id            u32  unique entry id
  path_len      u32  UTF-8 byte length
  path          [u8] normalized relative path
  source_offset u64  FileEmbed Offset into the source file
  data_len      u64  FileEmbed Length / payload byte length
  data          [u8] exact payload bytes
```

Encoding preserves input order and rejects empty paths, duplicate ids and oversized
fields. Decoding rejects bad magic, unsupported versions, truncation, invalid UTF-8
paths, duplicate ids and trailing bytes.

## Mapping from `reference/ClassicUO/external/FileEmbed`

| C# source | Blood mapping |
|---|---|
| `FileEmbed/FileEmbedAttribute.cs` | `EmbedRequest` defaults (`file_path`, `offset = 0`, `length = -1`) and `validate_request`; attribute constructors become `EmbedRequest.new` / `EmbedRequest.slice`. |
| `FileEmbed/FileEmbedGenerator.cs` | Attribute/signature/argument semantics in `diagnostics.blood` (`validate_signature`, `validate_request`, `parse_max_embed_size`, `Diagnostic.*`); file-path resolution and discovery in `discovery.blood`. Roslyn incremental generator plumbing and C# syntax/semantic target selection are skipped (see below). |
| `FileEmbed/CodeEmitter.cs` | `emit.blood`: hint name `EMBEDDED__<fileName>.g.cs`, duplicate `_0/_1/...` allocation, namespace/symbol source emission, C#-compatible `csharp_byte_array` / `csharp_value`, default 1 MiB limit via `DEFAULT_MAX_EMBED_SIZE`. The binary container in `format.blood` is the Blood byte-payload equivalent. The pointer-chunk fast path is skipped because it changes formatting/performance, not bytes. |
| `FileEmbed/Utf8LiteralConverter.cs` | `emit.escape_utf8_literal` / `utf8_literal_eligible` / `csharp_value`: same UTF-8 validation and escape set (`"`, `\`, NUL, `\a`, `\b`, `\f`, `\n`, `\r`, `\t`, `\v`), falling back to the byte table on invalid UTF-8. |
| `FileEmbed/Diagnostics.cs` | `diagnostics.blood`: all 13 descriptors as `DiagnosticCode` + `Diagnostic` constructors with matching ids, category `FileEmbed`, title and message text. |
| `FileEmbed/EmbedMethodGenerationData.cs` | `EmbedEntry` (`id`, `path`, `source_offset`, `data`) + `EmbedMethodSignature` + `SourceArtifact`; C# modifiers/nested types become emitter inputs (`namespace`, `symbol`) and artifact metadata. |
| `FileEmbed/LambdaComparer.cs` | Skipped: Roslyn incremental-pipeline cache equality comparer; deterministic sorting in discovery/emission provides stable output instead. |
| `FileEmbed/Polyfills.cs` | Skipped: .NET Standard 2.0 polyfills. |
| `FileEmbedTests/*`, `Snapshots/*` | Ported/expanded as `*_tests.blood`: exact payload round trips, nested/empty/binary/unicode paths, deterministic emission, UTF-8 literal rules, C# byte-array snapshot equivalents, all diagnostics/error cases, `MemFs` discovery and asset loading. |
| `EmbedExample/Program.cs` | Mirrored by `assets.blood` (`load_blooduo_assets`, `asset_payload`, `cuo_logo_payload`, `background_image_payload`) for the resources package's GUI assets. |

### Skipped MSBuild / compile-time integration

There is no native build system in this port:

- MSBuild's `build_property.projectdir` and `build_property.FileEmbed_MaxEmbedSize`
  option reading is replaced by explicit roots in discovery/asset helpers and pure
  `parse_max_embed_size`; `Diagnostic.no_project_dir` / `Diagnostic.invalid_max_length`
  remain available for callers that model those properties.
- Roslyn `IIncrementalGenerator`, syntax/semantic providers, `RegisterPostInitializationOutput`
  attribute emission, `SourceProductionContext.AddSource`, C# partial-method/type nesting,
  generated-code attributes and `ReadOnlySpan<byte>` signatures are compile-time C# plumbing
  and are not carried over. The Blood model exposes validation plus `SourceArtifact`s;
  the signature check is preserved as `validate_signature`.
- `Diagnostic.could_not_find_additional_file` is retained although the C# AdditionalFile
  lookup was commented out.
- `CodeEmitter.GenerateCodeWithPointers` (40 KiB char chunk reader) is skipped as an
  optimization; emitted byte content is identical to the byte table.

## Usage examples

```blood
// Discover and embed files (needs { std.sys.Fs }):
let filter = DiscoveryFilter.with_extensions([".png", ".bin"])
let files = discover_files("/project/Resources", "**/*.png", filter)?
let entries: Vec<EmbedEntry> = []
let id: u32 = 0
for file in files {
    let data = std.sys.Fs.read(file.full_path)?
    entries.push(EmbedEntry.new(id, file.relative_path, 0, data))
    id += 1
}
let container = encode(entries)?          // deterministic CUOEMB01 bytes
let table = decode(container)?            // exact payloads by path/id/name
let artifacts = emit_artifacts(table.entries, "generated.assets")

// blooduo.resources bridge:
let assets = load_blooduo_assets("/project/Resources")?
let logo = cuo_logo_payload(assets).unwrap_or([])
```
