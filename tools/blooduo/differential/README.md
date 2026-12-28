# Differential testing

For local server recording and offline regression runs, start with the
[ModernUO capture and replay guide](../../../docs/research/differential-testing.md).
Use `lab.py` to record, validate and test. Only recording starts the shard.

## Storage and cleanup

Scenario definitions, server setup templates, scripts, checks and tests are
committed under `tools/blooduo/differential/` and `tests/polish/differential/`.
Private recordings and reports are generated under `.local-differential/captures/`
(ignored by Git). Each validated scenario is roughly 55–85 MB because live
captures, the ClassicUO reference run and two BloodUO runs retain screenshots,
crops and diff images.

Regenerate a scenario end to end when needed, then remove its generated artifacts:

```sh
python3 tools/blooduo/differential/lab.py record --scenario 01
python3 tools/blooduo/differential/lab.py test 01-crossing --runs 2
python3 tools/blooduo/differential/lab.py clean 01-crossing
python3 tools/blooduo/differential/lab.py clean --all --dry-run
python3 tools/blooduo/differential/lab.py clean --all
```

`clean` only deletes directories under `.local-differential/captures/`; it leaves
the private ModernUO checkout, local toolchains, setup outcomes outside that
directory, and every repository file untouched.

## Synthetic comparisons

Compares controlled interaction streams from Blood and the reference C#
ClassicUO client checkpoint-by-checkpoint. Inputs are canonical v1 bundles
owned by `tools/blooduo/recording/`; this package only adds the reader/runner,
equivalence preconditions, comparator, reports and the test-only C# harness.

## Synthetic gump parity

`gump_parity.py` isolates gump visuals from the world. It sends the same
synthetic `0xB0` server gump packet to the offline ClassicUO replay harness and
to a headless BloodUO debug session, captures only each client's UI layer, and
compares the gump bounds (with a 4px margin) into cropped side-by-side images
and a JSON/HTML report. No shard, account, recording, or login is required.

```sh
python3 tools/blooduo/differential/gump_parity.py --list
python3 tools/blooduo/differential/gump_parity.py
python3 tools/blooduo/differential/gump_parity.py --case basic-panel --output /tmp/gump-parity
```

Built-in cases cover resize-pic panels, tiled gump pictures with `checkertrans`,
text/cropped-text/button/checkbox controls, gump/art sprites with hues and
pic-in-pic sub-rectangles, button tile art, HTML runs, radio groups/pages, and
focused/empty text entries. `--layout-file cases.json` adds
custom cases: either a single case object or `{"cases": {"name": {...}}}` with
`layout` (list of ClassicUO command strings without braces), optional `lines`,
`x`, `y`, `sender`, `serial`, and `description`. Brace delimiters are added when
sending the packet, which is required by ClassicUO's parser.

Both capture at 640x480 to match the test-only ClassicUO local replay window.
The default channel threshold of 1 ignores single-level (1/255) alpha rounding
in transparency masks; use `--threshold 0` for exact comparisons. Text entry
focus/caret rendering is covered by the built-in text-entry cases.

Output defaults to `.local-differential/gump-parity/` (ignored by Git) with
`report.html`, `report.json`, full UI layers, crops, diffs, and side-by-side
previews per case. The script rebuilds `reference/ClassicUO/bin/Differential/net10.0/cuo.dll` when
the test-only C# harness sources change; pass `--rebuild` to force it.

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
- `gump_parity.py`: offline synthetic gump layout/UI-layer snapshots comparing
  ClassicUO and BloodUO, with built-in and JSON-defined cases.
- `native/`: macOS setup and C# harness build notes.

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

The [native reference](native/README.md) uses the .NET 10 SDK. The runner
checks PATH and standard locations including `~/.dotnet/dotnet`. On macOS
the C# client opens an FNA window using the local game assets. The runner
creates temporary settings and profiles and captures outgoing actions offline.
No RunUO server or shard account is needed.

## Test-only C# changes (inert unless `-p:BloodUoDiffHarness=true`)

- `reference/ClassicUO/src/ClassicUO.Client/ClassicUO.Client.csproj`: conditional
  `BLOODUO_DIFF_HARNESS` define when `BloodUoDiffHarness=true`.
- `reference/ClassicUO/src/ClassicUO.Client/Main.cs`, `Client.cs`: guarded `Configure(args)` and
  `TryRun(Game)` hook before `Game.Run()`.
- `reference/ClassicUO/src/ClassicUO.Client/GameController.cs`: class made `partial`; guarded
  hooks in `GameController.DiffHarness.cs` control clock advance and feed
  pointer events into `UIManager`/`Scene`.
- `reference/ClassicUO/src/ClassicUO.Client/Network/NetClient.cs`: guarded pre-encryption send
  capture list (`DiffCapturedSends`). No production transport behavior changes.
- `reference/ClassicUO/src/ClassicUO.Client/DiffHarness.cs`: reads canonical manifest/timeline,
  drives frames/draws, applies synthetic server events, translates captured
  sends into semantic actions and writes `metadata.json`/`observations.jsonl`.
- `reference/ClassicUO/src/ClassicUO.Client/LocalDifferential.cs`: offline replay; `--local-ui-layer`
  also saves `<frame>.ui.png` from the UI render target for gump parity. Replay
  rows with no world player are captured too, which allows login-screen frames.
- `reference/ClassicUO/src/ClassicUO.Client/GameController.DiffHarness.cs`: test-only access to the
  UI render target (`DiffUiRenderTarget`).

## Real run results on this Mac

Blood-only runs at 60 Hz, two fresh offline generations each, were repeatable
(no unstable fields between runs):

| Case | Blood checks | Repeatable | Earliest discrepancy |
| --- | --- | --- | --- |
| `drag-threshold` | 11/11 pass | yes | none; one health bar opens above threshold, no held item, no pickup |
| `target-bar-world` | 8/10 pass | yes | `input.selected_target` remains `null` at `bar_selected`/`world_selected`; target replies are ordered and match expected entities/cursors |
| `cancel-then-click` | 4/8 pass | yes | right-click at world `(320,400)` leaves `input.targeting=true` and sends no `target_cancel`; subsequent normal click produces no `single_click` |

The C# runner now produces a real stream on Apple Silicon. Inspect both
clients' `observations.jsonl` files before classifying discrepancies. The full
state comparison includes fields only one adapter exposes. A mismatch at
`start` can reflect different observation schemas even if the initial pick
and scene agree. The current `target-bar-world` timeline clicks the player
twice without first creating a bar, so it cannot prove health-bar targeting.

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
