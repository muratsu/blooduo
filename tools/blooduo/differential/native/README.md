# Native ClassicUO differential harness

The test-only harness source is `src/ClassicUO.Client/DiffHarness.cs` plus
`src/ClassicUO.Client/GameController.DiffHarness.cs`, compiled only when the
C# project receives `-p:BloodUoDiffHarness=true` (define
`BLOODUO_DIFF_HARNESS`).

Build:

```sh
dotnet build src/ClassicUO.Client/ClassicUO.Client.csproj -c Debug -p:BloodUoDiffHarness=true
```

Run one canonical bundle:

```sh
bin/Debug/cuo --blooduo-diff tools/blooduo/differential/cases/drag-threshold \
  --output /tmp/classicuo-drag \
  --fixture-digest <sha256> --source-revision <git-rev> --assets synthetic
```

## Exact blocker on this machine (2026-12-25)

```text
$ dotnet --info
zsh: command not found: dotnet
```

No `dotnet` binary exists on `PATH` or in
`/usr/local/share/dotnet/dotnet`, `/opt/homebrew/share/dotnet/dotnet`,
`~/.dotnet/dotnet`, `/usr/local/bin/dotnet`, `/opt/homebrew/bin/dotnet`.
Therefore `dotnet build` and the native harness could not be compiled or
executed. `runner.probe_native()` records `DOTNET_NOT_FOUND` with step
`dotnet --info`, and every `run` writes `classicuo-run-XX/native-blocked.json`.
No parity result is emitted without a native reference.

The harness also needs the local UO assets and profile isolation; the synthetic
bootstrap currently creates the player only. Full nearby-entity/gold/static
bootstrap (cases `target-overlap`, `drag-gold-reject`) must be supplied by the
native harness test setup once the toolchain is available.
