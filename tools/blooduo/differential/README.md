# ClassicUO differential testing (P0)

Compares controlled interaction streams from Blood and the reference C#
ClassicUO client checkpoint-by-checkpoint. Inputs are canonical v1 bundles
owned by `tools/blooduo/recording/`; this package only adds the reader/runner,
equivalence preconditions, comparator, reports and the test-only C# harness.

## Layout

- `bundle.py`: canonical v1 bundle reader/writer, fixture digest, validation
  through `recording.schema.validate_bundle_files`.
- `comparator.py`: checkpoint/alias/action comparator, ignore list
  (framing/memory/wall time), opt-in timing tolerances with raw delta and
  rationale, narrow review exceptions, seeded mutation helpers.
- `equivalence.py`: metadata/protocol/assets/viewport/scale/zoom/animation
  phase/initial scene/initial pick/fixture digest/reference revision/setup
  checks. Missing reference, stale fixture or failed setup blocks parity.
- `cases.py` + `cases/`: six first comparison cases plus 30/60/120 Hz
  drag-threshold cadence variants (equal simulated duration, ~100 ms).
- `examples/mock/`: hand-authored mock observation streams for comparator proofs.
- `runner.py`: Blood offline runner (`recording.replay.run_bundle`), native
  probe/build/run, repeatability check, report writing.
- `reports.py`: `report.json`, `report.html`, `results.jsonl`, `evidence/`,
  paired crop comparison through `tools/blooduo/commands.py compare`.
- `cli.py`: local commands.
- `sample-report/`: mock-labelled seeded wrong-target report.
- `native/`: native blocker record and C# harness build notes.

## Commands

Run from the repository root with Blood on `PATH` and local assets configured:

```sh
export PATH="$HOME/.blood/bin:$PATH"
export BLOODUO_DATA_DIR="$HOME/Downloads/Ultima Online Classic"

python3 tools/blooduo/differential/cli.py validate tools/blooduo/differential/cases/drag-threshold
python3 tools/blooduo/differential/cli.py probe-native
python3 tools/blooduo/differential/cli.py mock-report drag-threshold --output /tmp/mock-drag
python3 tools/blooduo/differential/cli.py mock-report target-bar-world --mutation wrong-target --output /tmp/mock-wrong
python3 tools/blooduo/differential/cli.py run tools/blooduo/differential/cases/drag-threshold --output /tmp/diff-drag --runs 2
python3 tools/blooduo/differential/cli.py materialize
python3 -m unittest discover -s tests/polish/differential -v
```

Native C# reference build (blocked on this Mac — see below):

```sh
dotnet build src/ClassicUO.Client/ClassicUO.Client.csproj -c Debug -p:BloodUoDiffHarness=true
```

## Native C# blocker (2026-12-25)

`dotnet --info` fails with exit 127: `dotnet` is not on `PATH` and no SDK was
found in the standard install locations. `probe-native` records:

```json
{
  "available": false,
  "step": "dotnet --info",
  "command": "dotnet --info",
  "reason": "DOTNET_NOT_FOUND",
  "detail": "dotnet not found on PATH or standard install locations; cannot build or run ClassicUO.Client"
}
```

`run` records `native-blocked.json` under `classicuo-run-XX/` and marks parity
blocked. The C# harness below is test-only and has not been compiled in this
environment; it is compiled out of normal builds.

## Test-only C# changes (inert unless `-p:BloodUoDiffHarness=true`)

- `src/ClassicUO.Client/ClassicUO.Client.csproj`: conditional
  `BLOODUO_DIFF_HARNESS` define when `BloodUoDiffHarness=true`.
- `src/ClassicUO.Client/Main.cs`, `Client.cs`: guarded `Configure(args)` and
  `TryRun(Game)` hook before `Game.Run()`.
- `src/ClassicUO.Client/GameController.cs`: class made `partial`; guarded
  hooks in `GameController.DiffHarness.cs` control clock advance and feed
  pointer events into `UIManager`/`Scene`.
- `src/ClassicUO.Client/Network/NetClient.cs`: guarded pre-encryption send
  capture list (`DiffCapturedSends`). No production transport behavior changes.
- `src/ClassicUO.Client/DiffHarness.cs`: reads canonical manifest/timeline,
  drives frames/draws, applies synthetic server events, translates captured
  sends into semantic actions and writes `metadata.json`/`observations.jsonl`.

## Real run results on this Mac

Blood-only runs at 60 Hz, two fresh offline generations each, were repeatable
(no unstable fields between runs):

| Case | Blood checks | Repeatable | Earliest discrepancy |
| --- | --- | --- | --- |
| `drag-threshold` | 11/11 pass | yes | none; one health bar opens above threshold, no held item, no pickup |
| `target-bar-world` | 8/10 pass | yes | `input.selected_target` remains `null` at `bar_selected`/`world_selected`; target replies are ordered and match expected entities/cursors |
| `cancel-then-click` | 4/8 pass | yes | right-click at world `(320,400)` leaves `input.targeting=true` and sends no `target_cancel`; subsequent normal click produces no `single_click` |

Native ClassicUO comparison is blocked by `DOTNET_NOT_FOUND`, so none of these
can be classified against the reference yet.

## Canonical schema integration

- Every case directory validates through `recording.schema.validate_bundle_files`.
- `manifest.json`, `timeline.jsonl`, `checks.jsonl`, `expected/actions.jsonl`
  and `bootstrap.json` are canonical; `case-notes.json` is non-canonical fixture
  documentation excluded from the fixture digest.
- The fixture digest covers canonical inputs only (`manifest`, `timeline`,
  `checks`, `expected/actions`, `bootstrap`), never `results.jsonl`/reports.
- Runner output streams use `metadata.json`, `observations.jsonl` and
  `results.jsonl`; results rows follow the v1 result shape (`version`,
  `case_id`, `checkpoint`, `check`, `status`, `expected`, `actual`,
  `evidence`).
- `expected/actions.jsonl` is compared as ordered semantic actions, including
  duplicates; transport framing, memory addresses and wall time are ignored.

## Review policy

- Mock comparison reports are labelled `mock`, `parity_established: false`,
  and cannot establish client parity.
- Tolerances require `rationale`; raw deltas are always reported. Exceptions
  require `case_id`, `field`, `rationale`, `review_revision` and stay narrow.
- `baseline_refreshed` is always `false`; tests never update stored references.
