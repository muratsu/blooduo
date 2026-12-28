# Working on BloodUO

BloodUO is a native macOS client written in Blood. The repository root is the
Blood workspace. Run commands here. See [README.md](README.md) for setup and
[packages/README.md](packages/README.md) for the client architecture.

## Where to work

- Implement client changes in `packages/`. Start at `packages/app/main.blood`
  for startup and the frame loop. Keep gameplay, rendering, audio and protocol
  changes in their owning packages, with regression tests alongside the code.
  Check for package-specific `AGENTS.md` instructions.
- Keep the macOS client independent of the C# build and its submodules.
  `reference/ClassicUO/` is a behavioral reference for source comparisons
  and differential testing. Change it only for explicit reference or harness work.
  See [reference setup](reference/ClassicUO/README.md) for optional dependencies.
- Automation lives in `tools/blooduo/`. Its Python tests and scenarios live in
  `tests/automation/` and `tests/polish/`. Keep private recordings under
  `.local-differential/`. Never commit game data or credentials.
- `workspace.blood` discovers `packages/*`. On a fresh checkout run
  `blood pkg fetch` to obtain the packages pinned in `package.lock`.

Run `blood guide` for syntax/laws, `blood guide std` for typed stdlib signatures, and `blood guide list` for all topics.
Run `blood check` and `blood test` after edits (both auto-sync disk).

## Testing the app

```sh
export PATH="$HOME/.blood/bin:$PATH"
blood check --all-errors
```

Fast package loop after app changes:

```sh
blood test packages/app
blood test packages/session packages/scenes packages/uo_renderer
blood test -k "substring of one test name"
blood test 'blooduo.app.exact test name'
```

Run the full `blood test` before finishing Blood changes. GPU/rendering tests skip gracefully only when no
Metal device exists; test `provide { ... }` blocks must include `blooduo.graphics.NativeMetal`
when exercising Metal world, UI, login or perf-overlay paths. App tests use in-memory/preloaded
`UODataSet` fixtures (`app9_test_dataset`) and never depend on a developer's UO install.

### Run the executable

The entry point is `blooduo.app.main` (not `blooduo.app`):

```sh
blood run blooduo.app.main -- --help
blood run blooduo.app.main -- --self-check
```

`--self-check` needs no UO data. Rendering modes require a usable UO data directory with map
and art files; for example `DATA="$HOME/Downloads/Ultima Online Classic"`:

```sh
# Real Metal world renderer, headless PNG (one explicit readback):
blood run blooduo.app.main -- --render-demo --headless --frames 2 \
  --width 320 --height 240 --data-dir "$DATA" --output /tmp/blooduo-demo.png

# Real Metal window presentation, bounded for a smoke test:
blood run blooduo.app.main -- --render-demo --window --frames 2 \
  --data-dir "$DATA" --output /tmp/blooduo-window.png
```

Verify generated PNGs are real PNG data with the requested dimensions (for example with
`file`/`sips` or by reading the IHDR width/height).

### Interactive window/headless smoke

Default launch opens an interactive window with no implicit deadline. For
bounded smoke runs pass `--frames` (and `--headless` for CI/offscreen):

```sh
# Windowed interactive login screen (default window behavior; omit --window):
blood run blooduo.app.main -- --offline --interactive --frames 2 \
  --width 640 --height 480 --data-dir "$DATA"

# Headless interactive login/UI recording (still Metal offscreen, not software):
blood run blooduo.app.main -- --offline --interactive --headless --frames 2 \
  --width 640 --height 480 --data-dir "$DATA" --record /tmp/blooduo-login.png
```

The windowed run should log `gpu: native Metal renderer active (world + UI layers)` and
`window: presented=... frames ... closed=true`; a missing UO dataset or unavailable Metal
must fail cleanly, not fall back to CPU rendering. Do not use `timeout` on macOS (it is not
installed); bound the app with `--frames`/`--timeout`.

For a real shard use `--settings PATH`, `--profile PATH`, `--connect HOST:PORT` and
`--live`/`--interactive` as needed. Keep credentials in private settings/profile files or the
automation environment (`BLOODUO_USERNAME`/`BLOODUO_PASSWORD`); never commit credentials or
put them in tracked command lines. `--no-encryption` is only for servers that require it.

### Automation harness

The [automation launcher](tools/blooduo/README.md) needs Python 3.11+, Pillow and
a local game installation. Set the asset directory before running the offline tests.

```sh
export BLOODUO_DATA_DIR="$HOME/Downloads/Ultima Online Classic"
tools/blooduo/blooduo launch
tools/blooduo/blooduo fixture gump
tools/blooduo/blooduo observe --annotate --output /tmp/game.png
tools/blooduo/blooduo stop
python3 tests/automation/test_client.py
python3 tests/automation/test_regression.py
tools/blooduo/blooduo suite tests/automation --jobs 3
```

Add `--window` to `launch` for a native window. Automation runs stay
offscreen by default via the private debug mailbox.

### What the app test suites cover

- `packages/app`: CLI/config parsing, asset inspection, live TCP/loopback protocol flows,
  interactive login/character/creation/gump UI, PNG recording, audio adapter/backend selection,
  perf recorder/JSON, debug automation, and Metal world/UI/perf rendering + headless/window loops.
- `packages/session`: right-click steering, right-button double-click pathfinding, monotonic
  timing, renderer-matched world picking, input/UI routing, mobile animation state and gump flows.
- `packages/scenes` / `packages/uo_renderer`: scene input handlers, mobile frame timing,
  roof filtering narrowing, world projection, picking geometry and renderer determinism.
- `packages/graphics` / `packages/ui_renderer`: Metal backend parity, layer composition, UI
  overlay GPU rendering and command-stream transforms.

App state (settings, profiles, logs, plugins, screenshots) is rooted under the
platform data directory (`~/Library/Application Support/BloodUO` on macOS, or
`BLOODUO_DATA_ROOT` when set) rather than the working directory; `BLOODUO_DATA_DIR`
remains the UO assets directory. Set `BLOODUO_DATA_ROOT` to a temp directory for isolated
smoke runs. Legacy cwd `settings.json`/`Data/Profiles` are migrated best-effort without
overwriting destination files. Keep credentials, captures, logs and generated profile
files out of commits.
