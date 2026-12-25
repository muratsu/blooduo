# BloodUO gameplay visual/interaction audits (P0 macOS polish)

Offline-first audit harness for the six P0 visible-gameplay / pointer-interaction
cases in [`docs/research/visual-interaction-audits.md`](../../../docs/research/visual-interaction-audits.md).

## Single local run command

From the repository root with Blood on `PATH` and local UO assets available:

```sh
export PATH="$HOME/.blood/bin:$PATH"
export BLOODUO_DATA_DIR="$HOME/Downloads/Ultima Online Classic"
python3 tools/blooduo/audits/run --suite offline --repeat 5 --seeds
```

Useful variants:

```sh
# all six offline cases, one run
python3 tools/blooduo/audits/run --suite offline

# native Metal window subset (bar, health bar, targeting, gold) on the host display
python3 tools/blooduo/audits/run --suite native --repeat 5

# native at an additional resized window size
python3 tools/blooduo/audits/run --suite native --native-sizes 640x480,1024x768

# choose cases / output directory
python3 tools/blooduo/audits/run --suite offline --case target-occlusion --out /tmp/audit-report

# approve local reviewed baselines after inspecting the actual crops
python3 tools/blooduo/audits/run --suite offline --approve-baselines --reviewer "your-name"

# require reviewed local baselines (missing/unreviewed baselines block required checks)
python3 tools/blooduo/audits/run --suite offline --require-baselines

# automated detector unit tests and seeded integration proof
python3 tests/polish/audits/test_detectors.py
python3 tests/polish/audits/test_seeds.py
```

The runner writes its aggregate report to `tools/blooduo/audits/reports/latest/`
(local, git-ignored) by default. Each case/config/repeat has its own output
directory with `results.jsonl`, `manifest.json`, `timeline.jsonl`, `case.json`,
`timeline_audit.json`, `start/`, `calibration/`, checkpoint frames and
`checks/<checkpoint>/<check>/` evidence.

Exit status is nonzero when any **required** check is `fail` or `blocked`, when a
required validation/incomplete-recording/unsupported-event/missing-asset error
occurs, when launch fails, or when seeded self-checks fail. Optional observation
gaps and optional missing baselines are reported as blocked/skipped rows without
masking the status. `skipped` is reserved for explicitly optional checks; the
current suite reports observation gaps as `blocked` with an explicit reason.

## Case definitions

Case modules live in [`tests/polish/audits/cases/`](../../../tests/polish/audits/cases/).
The shared example v1 snapshot is copied byte-for-byte in
[`tests/polish/audits/shared-example/`](../../../tests/polish/audits/shared-example/)
and is validated by the local adapter and the canonical validator.

| Case id | Fixture / setup | State checks | Visible / interaction checks |
| --- | --- | --- | --- |
| `drag-player` | `world`; shared example drag + local `dragging` checkpoint at tick 2, then bar target click | starting pixel picks player; one bar bound to player via `gump-open` event serial; no held item / no pickup packet; expected bar offset `(end - (60,18))` and 145×52 classic size inside viewport; target cursor cleared + outgoing `0x6C` | transient bar preview changes ≥200 pixels at tick 2; composite/UI bar opacity and change from start; exact reviewed crop baseline |
| `health-update` | `world`; player bar opened via normal pointer drag; injected `0xA1` health updates | player `hits`/`max_hits`/`hits_percentage` match full/half/zero/half/full; bar does not move | procedural fill measurement on composite + UI layers against the live track interior (`GumpPicWithWidth` 0x0806, 109×8, 3px texture inset), exact column count (`103/51/0`), contiguous left-to-right growth, clipped within track, old fill absent, + half-state stale seed fails |
| `target-occlusion` | `world`; mobile A behind opaque 0x0BB8 gump, mobile B beside raised 0x000D object; synthetic 0x78 objects | target cursor state, covered click leaves targeting active and sends no `0x6C`, exposed click selects mobile B / raised object / ground tile, Escape cancels without changing `last_target`; independent probe-recipient matrix | hover owner agrees with visible pixel/UI layer; target crosshair arms visible on empty world and disappear after cancel; cursor selection via event ring; cursor appearance explicitly blocked |
| `gold-drag` | `container`; gold stack 0x0EED amount 5 in backpack; pointer down/move through P1/P2, `release`, drop on ground, server `0x27` deny | held serial/amount/container at P1/P2/drop point; cancel keeps hold and sends no `0x08`; drop sends one `0x08`; reject restores backpack parent/amount and visible node | held-item preview pixels near pointer **excluding** badge rect at P1 and P2, centroid delta tracks pointer movement, no ghost at previous pointer / after drop / after reject, + badge-only seed fails |
| `chat-submit` | `world`; Enter focuses chat, synthetic `"WASD hello"` typed, Enter submits | focus moves to chat textbox; typing preserves focus, player stays idle (no walk-request), one outgoing `0xAD`, focus/textbox clears; exact typed value is an explicit blocked observation gap | caret inside input before/after typing, glyph pixels inside input before submit, feedback row transparent after submit; invisible-glyph seed erases glyph pixels and fails while focus/outgoing state checks pass |
| `resize-stack` | `world`; two opaque stacked 0x0BB8 server gumps A/B, overlapping activate buttons, close controls, labels, HTML scroll area; click A textbox raises/focuses A; resize 520×400; scroll; click overlap; close last via close control | observed viewport = requested 520×400; window order and focus survive resize; close controls actionable/topmost; scroll routes to A HTML; overlap click replies `101` only and closes A (no leaked `202`); close control replies `0` and closes B | labels visible inside owner window/viewport (scrolled HTML content excluded), click recipient probe and composite crops, + local exact baseline |

Coordinates are derived from live geometry in setup (picked player pixel, live
node rects/points, projected tile screen positions plus documented art
footprints) and written as resolved `manifest.json` / `timeline.jsonl` into the
run directory. The shared example's literal start pixel is validated as a
precondition and reported as blocked if it no longer hits the player.

## Private scenario adapter and canonical integration

`tools/blooduo/audits/adapter.py` implements the shared v1 manifest/timeline
semantics locally:

* manifest version 1, case id/source/fixture, requested logical width/height,
  backing scale, zoom, `complete`, and known optional canonical fields; an
  incomplete recording raises `INCOMPLETE_RECORDING` and blocks the run;
* rows are processed in file order; each tick begins with `advance`, sequence
  numbers start at zero, `flush` ends queued input, and checkpoints are read
  after the tick's simulation and presentation capture;
* expected outcomes live in each case's `checks(ctx)` definitions, separate
  from injected timeline events;
* unsupported row kinds / input ops / server events raise `UNSUPPORTED_EVENT`
  and block checks.

Integration point for the recording agent's canonical validator
(`tools/blooduo/recording/schema.py`): `validate_with_canonical()` tries
`recording.schema.validate_bundle_files(bundle_dir, require_complete=True)` first.
If the canonical module is absent it reports `validator: local`. If the bundle
uses only canonical rows the canonical validator must pass; a canonical
rejection blocks the case. Bundles with documented private extensions are
validated by the local validator and recorded as `validator: local-extended`,
`canonical: extended`, with the canonical rejection code saved in `case.json`
(e.g. the shared `drag-player` bundle passes canonical validation directly).

Documented private extensions (not currently accepted by the canonical schema):

| Kind | Fields / op | Why |
| --- | --- | --- |
| `input` | `key`, `key_down`, `key_up` (`key` string) | chat Enter/Escape and targeting cancel |
| `input` | `type` (`text`) | synthetic chat typing (excluded from recordings) |
| `input` | `scroll` (`x`, `y`, `button`, `count`) | wheel over window HTML in resize case |
| `input` | `resize` (`width`, `height`) | resize-with-stacked-windows case |
| `input` | `release` (no fields) | pointer cancel without drop (gold cancel) |
| `server_event` | `deny_move` (`code`, optional `entity`) | server `0x27` reject recovery |

Timing adapter note: the existing offline driver applies one input/packet
request and advances one simulation tick per request; it has no "flush queued
input without advancing" request queue. The adapter therefore requires **one
injected event per tick** with `delta_us` an exact multiple of the session tick
(16000 µs at 60 FPS), verifies the observed tick delta is exactly one tick, and
blocks with `UNSUPPORTED_TIMING` otherwise rather than silently drifting ticks.
Multi-event ticks remain an integration gap for a future driver queue. All
timelines here use one event per tick and only paused automation ticks, so no
full-speed timing claims are made.

## Evidence and report layout

Every checkpoint captures `full` (composite), `ui` and `world` layers in the
same frame/state (`observation.json` stores observation, events with seq/tick,
recent requests, picks, config, layer sizes and capture metadata) plus an
annotated pointer image. Check evidence adds expected/actual/diff crops and
measurement JSON under `checks/<checkpoint>/<check>/`. `results.jsonl` rows have
`version, case_id, checkpoint, check, status, expected, actual, evidence`
(evidence paths relative to that run's report directory) plus `required`,
`detector`, `description`, `impact`, `reproducibility` and optional
`detail`/`reason`. `index.html` groups by scenario + display config, links
failures/evidence, ranks required findings by player impact and
reproducibility, and lists coverage, blocked configurations, observation gaps,
repeat noise and seeded checks.

## Detectors, thresholds and baselines

All pixel rules are explicit in `tools/blooduo/audits/detectors.py`:

* **Health fill**: blue fill criterion `B ≥ R+20`, `B ≥ G+10`, `B ≥ 50`; track
  inset 3px per side from the 0x0806 texture measured on the local asset
  (109×8 track → 103 interior columns); expected columns =
  `round(interior_width * percent_px / 109)` mirroring
  `health_bar_calculate_percents`; tolerance **0 columns** offline; direction
  requires contiguous columns starting at interior left; clipping rejects fill
  in the transparent margins; zero HP requires zero blue pixels/pixels.
* **Gold held item**: badge rect `pointer+(12,10)` size 13×13 excluded with a
  1px margin; ROI radius 24; minimum 4 non-badge opaque pixels; centroid must be
  within 12px of pointer; pointer follow tolerance 2px centroid delta. Current
  0x0EED art is 4×3 px near pointer.
* **Chat**: background `(0,0,0,128)` or alpha 0; glyph = any other opaque pixel
  except bright caret (`R,G,B>230`); minimum 20 glyph pixels, minimum 4 caret
  pixels; observed values are 296 glyph pixels and a 12px caret; content/diff
  bbox must stay inside the live textbox rect; cleared requires zero alpha
  pixels in the input rect.
* **Target crosshair**: presentation arms for `d in [-16,10]` (four 7×2 / 2×7
  bars); present requires ≥3 arms and opaque pixels in ±20px ROI; absent
  requires zero opaque pixels and zero arms. Pointer is at an empty world point
  for crosshair checkpoints.
* **Masks/allowances**: exact comparison (`threshold=0`, `allow_pixels=0`, no
  masks) is the default for reviewed baselines. Any nonzero threshold, pixel
  allowance or mask must live in the check params and be documented here; the
  current baseline checks all use zero threshold/allowance and no masks. A mask
  that intersects `subject_rect` raises `MASK_COVERS_SUBJECT`; masks must be in
  bounds and leave pixels; an all-image mask raises `EMPTY_COMPARISON`.
  Expected regions are derived from live node geometry at the same checkpoint
  and bar/window motion is checked separately so a moving graphic cannot pass
  by moving its own crop.

### Baseline review instructions

1. Run the audit while unsaved/missing baselines are expected: baseline rows
   are optional and report `blocked` with reason `missing_baseline`.
2. Inspect the actual crop and diff evidence in each run's
   `checks/<checkpoint>/<baseline_check>/` directory and verify it matches the
   intended stable frame (and that the procedural checks passed).
3. Approve with `--approve-baselines --reviewer NAME`. This copies the actual
   crop into `tests/polish/audits/baselines/<case>/<config>/<id>.png` and writes
   `baseline.json` with `reviewed: true`, reviewer, sha256, source run and
   timestamp. Baselines are asset-derived and git-ignored; keep them local.
4. Routine runs compare reviewed baselines exactly. A missing or unreviewed
   baseline blocks its check (`missing_baseline` / `baseline_unreviewed`).
   `--require-baselines` makes baseline checks required so a missing baseline
   returns nonzero.
5. Repeat unchanged captures to measure noise (`--repeat 5`); repeat noise is
   reported per case/config in `summary.json` and the HTML index. Any baseline
   allowance for observed noise must be documented here before adding it.

## Native Metal coverage and known observation gaps

Coverage is reported from actual runs, never inferred from headless scaling:

* Host display: macOS `NSScreen.backingScaleFactor` = 2 on this machine
  (`Retina 2x`). No 1x native display is available → `native-window-*-1x`
  is listed as a **blocked configuration**.
* Native launch requests 640×480 (or `--native-sizes`), but entering the world
  currently observes a full-screen viewport (e.g. 2304×1186). The runner
  **flags the requested/observed mismatch** in `case.json`/coverage before any
  pixel diff, then issues a programmatic resize to the requested logical size
  and records both initial and post-resize observed viewports. Backend is
  `metal`, host backing scale 2. Runtime `backing_scale` is not exposed by
  `DebugObservation`; host display scale is recorded instead.
* Native windowed capture layer calibration (`calibration/`): UI overlay pixels
  are checked against the union of visible node rectangles. On this Retina 2x
  host the native UI readback is mis-scaled (observed UI alpha bbox rows 0..107
  while visible topbar nodes cover only 0..27; 51,840 opaque pixels outside any
  control). Pixel-dependent checks are therefore marked `blocked` with reason
  `native_layer_capture_mismatch`, while state/interaction checks still run and
  pass. This also explains the pre-existing `tests/automation/native_smoke.py`
  failure (observed 2304×1186 vs expected 640×480); native capture is not
  treated as passing. A 1x native display or a fixed native readback stride is
  needed to cover native pixel checks.
* Reused-client reset quirk: after a layer capture, an alternate reset of the
  `container` fixture can drop the container gump control while keeping world
  entities (and a bare `0x24` open packet clears the container snapshot). The
  `gold-drag` setup records a recovery re-feed of the full container fixture
  packet and rechecks the window/item; fresh client launches avoid it entirely.
* AppKit cursor pixels are absent from renderer captures. Cursor selection is
  checked through `cursor`/`target` event instrumentation; cursor appearance is
  marked `blocked` (`cursor_appearance_unverified`, optional).
* Exact typed chat textbox value is not exposed by debug node observation
  (`DebugNode.name` is empty for editable Base labels and client enrich maps
  `value` to it); `typed_text_exact_value_observation` is explicitly blocked
  and glyph pixels + outgoing `0xAD` count are used instead.
* Driver timing has no flush-without-tick input queue (see adapter note); only
  paused automation ticks are used, so full-speed timing claims are out of
  scope for this stream.

## Seeded detector self-checks

`python3 tools/blooduo/audits/run --suite offline --seeds` writes
`seeds/results.jsonl` and evidence copies:

* `invisible_chat_glyphs`: replaces typed glyph pixels with the empty-input
  baseline; `detect_chat_glyphs` fails while focus/movement/outgoing state
  checks pass.
* `badge_only_gold_drag`: erases all non-badge preview pixels; item preview
  detector fails while held serial/amount/parent state passes.
* `stale_health_fill`: pastes half-state fill into the zero-HP track; health
  fill detector fails while zero-HP state passes.
* `shifted_hit_region`: rotates probe recipients to adjacent points;
  independent recipient matrix fails while target-selection state passes.

Each seed also runs the unchanged control with the same detector and requires
it to pass. `tests/polish/audits/test_detectors.py` covers health fill, item
badge exclusion, chat glyph/caret, target crosshair, probe matching, baseline
exact comparison, mask rejection, noise, missing-baseline blocking and
warn/validation rules without launching a client.

## Ranked findings from the local runs

Offline six-case suite (5 repeats): all required state and procedural pixel
checks pass, 0 failures, local reviewed baselines pass, seeds pass. Remaining
items are observation/coverage findings, ranked by player/developer impact and
deterministic reproducibility:

1. **Native Retina 2x windowed capture readback is mis-scaled** (high coverage
   impact, deterministic): pixel-dependent native checks blocked with exact
   calibration evidence; native state/interaction checks pass after resize.
2. **Native in-world viewport ignores requested 640×480** (medium impact,
   deterministic): requests 640×480, enters world at 2304×1186; pre-existing
   `native_smoke.py` fails for this reason. Flagged before resize/pixel diffs.
3. **1x native Metal configuration unavailable on this host** (coverage gap):
   host backing scale is 2; listed as blocked configuration.
4. **Cursor appearance unverified** (low, deterministic observation gap):
   renderer captures exclude AppKit cursor pixels; selection verified via
   events.
5. **Exact typed chat value unobservable** (low, deterministic observation
   gap): glyph/outgoing-message checks used; node value is empty by design of
   the debug observation mapping.
6. **Multi-event tick timing blocked** (low, protocol coverage gap): offline
   driver lacks a flush-without-tick input queue; adapter blocks instead of
   drifting.

No gameplay failures were observed in the current offline fixtures; the seeded
detector proofs show the checks fail when the targeted visible defect is
injected even with passing underlying state assertions.
