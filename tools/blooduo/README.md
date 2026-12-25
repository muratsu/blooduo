# BloodUO automation

Run from the repository root on a POSIX host with Blood, Python 3.11+ and
Pillow installed (`python3 -m pip install -r tools/blooduo/requirements.txt`).
The launcher builds and reuses the development client. The default launch
starts a paused offline headless session. No shard account is needed.

```sh
export BLOODUO_DATA_DIR="$HOME/Downloads/Ultima Online Classic"
uo=tools/blooduo/blooduo
$uo launch
$uo fixture gump
$uo snapshot
$uo observe --annotate --output /tmp/game.png
$uo inspect gump.7.34.button.7
$uo uncheck gump.7.34.checkbox.21
$uo fill gump.7.34.textbox.22 example
$uo click gump.7.34.button.7
$uo step 1
$uo events --last 10
$uo reset
$uo fixture paperdoll
$uo click paperdoll.skills
$uo stop
```

Use `sessions` to discover clients and put `--session ID` before a command
to choose one. Use `reset` between login, servers, characters, creation,
world, paperdoll, container, tabs, gallery and gump fixtures. Re-query references after changing
screens. Use `why`, `pick X Y` and `audit` to investigate blocked input.

To exercise every ported gump without a login or shard, launch the playground:

```sh
$uo launch --playground --window --data-dir "$DATA"
# or automation: click the Gump playground "Next (Right)" button, or press arrowright
$uo launch --playground --headless --data-dir "$DATA"
$uo snapshot
$uo press arrowright
$uo observe --output /tmp/playground.png
$uo stop
```

The persistent shell (hover tooltip `Gump playground`) shows the selected name and
`N / total`; Left/Right arrow keys cycle backwards and forwards even while modal gumps are open.

## Sliders, scrolling and direct activation

On the login screen, use `$uo set login.volume 35` with an integer from
0 to 100. The client clicks the closest reachable pixel and returns
`requested_value` and `applied_value`. Intermediate values may differ
because the slider has fewer pixels than settings. The existing `scroll`
field also contains the applied value.

Use `$uo scroll 145 170 --button down --count 2` to move the pointer
and send two wheel events. A control selector also works in place of
the coordinates. Hovering over a server HTML text region scrolls its
own linked bar or flag. The count must be between 1 and 100.

Use `$uo activate gump.7.34.checkbox.21` in the gump fixture to invoke
a supported in-game control directly. This bypasses pointer hit testing.
The result, event log, recording and scenario report mark the action
with `"input_mode": "direct"`. Use `click` to test pointer reachability.

## Inspect and move inventory

The offline container fixture equips a backpack holding five gold pieces.
Run the same sequence with `launch --window` to watch the pointer actions.

```sh
uo=tools/blooduo/blooduo
$uo launch
$uo fixture container
$uo gumps
$uo state player
$uo inventory --container 0x40000002
$uo world --kind item --limit 1
$uo move container.1073741826 100 90
$uo drag container.1073741826.item.1073741840 --to 160 150
$uo step 1
$uo events --last 10
$uo stop
```

`gumps` lists visible windows with serials and active pages. `move` places
the window's top left at the requested viewport pixel using a drag handle.
`drag` accepts a key or viewport pixel pair at either end. The example
drops at (60, 60) inside the backpack. The offline fixture emits pickup
and drop packets without simulating a shard acknowledgement.

The drag result includes the held item and predicted target just before
mouse-up. To inspect a drag in progress, use `mousedown` on the item,
`hover` over the destination, then query `state held_item` and
`state drop_target`. Finish with `mouseup` at the destination. `release`
cancels pointer input without sending a drop. A picked-up item stays
held until resolved. Use `reset` to clear the offline session.

`inventory` walks known equipment and container contents, including cached
item properties, without opening windows. `world` accepts `--kind`,
`--graphic`, `--container` and `--range`. Range excludes contained items
because their coordinates are relative to a container. Use `--limit`
(up to 512) and pass the returned `next` value as `--offset` until null.

## Capture and inspect

Use `launch --window --data-dir "$HOME/Downloads/Ultima Online Classic"`
for an offline window with local assets. Omit `--window` for headless.
Use `screenshot --layer world`, `screenshot --layer ui` or the default
composite. Use `observe` to pair the image with the tree and state.
Use `dashboard` for a local HTML inspector and `benchmark` for timings.

The game only enables the local file mailbox with `--debug-server DIR`.
The launcher manages a private directory and serializes requests.
Use `jsonl` or `mcp` over stdio for persistent agent access. For example,
send this line to `jsonl` after loading the gump fixture.

```json
{"v":1,"id":1,"method":"click","params":{"target":"gump.7.34.button.7","after":{"image":true}}}
```

## Live connections

`launch --profile tools/blooduo/local.example.json` connects to the live
shard in the profile. Add `--headless` to run without a window. Supply
BLOODUO_USERNAME and BLOODUO_PASSWORD through your environment and run
`credentials` to populate the form. Submit separately with `click login.submit`.
Keep credentials out of profiles, command arguments, recordings and tests.
Login values are masked in observations. Treat mailbox files, captures,
logs and game state as private. Input can transiently contain plaintext.
Use `--read-only` with a bounded timeout for inspection, since it also
blocks the remote stop command.

## Validate a scenario before launch

```sh
tools/blooduo/blooduo validate tests/automation/container.json
```

`validate` reads the scenario without building or launching a client.
`test`, `replay` and each suite worker apply the same checks before starting
the scenario. A version 1 file contains up to 1,000 steps. For example,

```json
{
  "version": 1,
  "fixture": "gump",
  "steps": [
    {"method": "wait", "params": {"target": "gump.7.34.checkbox.21", "presence": "actionable"}},
    {"method": "uncheck", "params": {"target": "gump.7.34.checkbox.21"}},
    {"method": "expect", "params": {"target": "gump.7.34.checkbox.21", "is": {"checked": false}}}
  ]
}
```

Validation checks JSON syntax, duplicate fields, versions, fixtures,
parameter names and types, input limits, wait conditions, and baseline
file existence. A step error includes the zero-based `index` and, when
applicable, the offending `field`. Control existence, reachability and
actual screenshot dimensions require a running client.

For a failed `wait` or `expect`, compare `expected` with `last`. The last
sample includes the requested state value or an unavailable flag, up to
four matching controls with blockers, and recent event kinds for event
conditions. A missing string target can include similar keys. Login text
expectations are masked in diagnostics.

Each launched client uses its own `runtime/` data root (`BLOODUO_DATA_ROOT`)
and working directory inside the session directory. Settings, profiles, logs,
screenshots and relative writes stay there instead of the user's
`~/Library/Application Support/BloodUO`.
Set `BLOODUO_DATA_DIR` to the installed assets directory for headless tests, fixture audits and windowed runs. An explicit `--data-dir` overrides it.

## Regression checks

```sh
python3 tests/automation/test_client.py
python3 tests/automation/test_regression.py
tools/blooduo/blooduo suite tests/automation --jobs 3
tools/blooduo/blooduo test tests/automation/gump.json --width 1280 --height 720
# Optional macOS window and Metal checks with installed assets
python3 tests/automation/native_smoke.py "$HOME/Downloads/Ultima Online Classic"
```

Use `suite tests/automation --watch` during development. Offline recording,
checkpoints and replay reconstruct supported inputs and check fingerprints.
They do not save the entire VM or guarantee identical animation timing.
Some graphics have fallback names. See the [research checklist](../../docs/research/implementation.md)
for remaining coverage, diagnostics and performance goals.

## Reproduce a command sequence

```sh
uo=tools/blooduo/blooduo
$uo launch
$uo record --fixture gump
$uo advance 50
$uo click gump.7.34.checkbox.21
$uo fingerprint
$uo checkpoint toggled
$uo restore toggled
$uo stop
```

Use `replay FILE` with the scenario path returned by `checkpoint` to
repeat the run in a fresh client. Recording covers supported commands in
a writable offline headless session. Text entry and credentials are excluded.
A recorded step includes its starting tick, zero-based order within that tick,
semantic command and parameters, ending tick and state fingerprint.

`advance MS` rounds nonnegative integer milliseconds up to whole session
ticks, with a 6,000 tick limit. At 60 FPS the session clock adds 16 ms each
tick, so `advance 50` takes four ticks and reports 64 elapsed milliseconds.
Zero reads the clock without stepping. Use `step COUNT` for exact tick counts.

`fingerprint` returns a state digest and separate digests for the clock,
view, player, input, network, world and visible controls. Session-specific
references and presentation frame counts are excluded. New recordings use
`fingerprint_version` 2. Replay checks timing before each command and checks
the resulting tick and state afterward. On divergence, inspect the first
failing step, tick and changed groups. Legacy recordings without a version
use the original state digest and nominal frame rounding.

## Find controls and compare snapshots

```sh
uo=tools/blooduo/blooduo
$uo launch
$uo snapshot --full
$uo fixture gump
$uo snapshot --actionable
$uo find --ancestor gump.7.34 --role textbox
$uo inspect gump.7.34.textbox.22
$uo fill gump.7.34.textbox.22 needle
$uo find --text-match needle
$uo stop
```

A target can be a ref, key, name or an object of exact matches. For example,
`{"ancestor":{"role":"window"},"role":"textbox","text":"needle"}` checks
the field value or name and walks parents up to the root. Use `graphic`,
`kind`, `name`, `ref` or `key` to narrow a match. The CLI accepts a ref,
key or name with `--ancestor`. Inspect returns the action names and their
parameter requirements, excluding the target itself. Read-only sessions
advertise no writable node actions.

Server controls can take their names from a nearby caption. The association
requires one non-editable label on the same page and under the same parent,
within six pixels of the row center and 24 pixels of the control edge. A
caption shared by multiple candidates stays unassigned. Existing text and
tooltips take priority. In the offline `gump` fixture, try

```sh
$uo inspect Message
$uo fill Message example
$uo uncheck --role checkbox --name Enabled
$uo click Submit
```

When a string matches a control and its associated label alone, single-target
commands choose the control. Use `find --role label --name Message` for
the caption itself. Inspect `name_source` and `label_id` for inferred names.

When multiple server controls share a key, their individual keys include the
page and local coordinates, plus an occurrence number for exact overlaps.
These keys survive window movement. The original `base_key` still matches
the group. Use `find` to disambiguate it. A server layout change can move
a control, so refresh its key after a redesign.

Use `snapshot --actionable` for reachable controls with owner IDs and
hit points. Use `snapshot --full` for the entire undisposed tree, including
hidden controls. Pass a previous snapshot or observe revision to
`diff --revision REVISION` in the same session for added and changed nodes
and removed refs. The client retains fingerprints for 16 recent UI revisions.
After EXPIRED_REVISION, take a fresh snapshot. Plain `diff` still compares
visible nodes, player and world against the previous plain diff.

## Audit controls and switch pages

Run `tools/blooduo/blooduo audit --fixtures` without a session selection.
It creates a separate offline client, resets it between fixtures and stops
it after the scan. The JSON report lists issues by fixture, default roles
by Blood control kind, and kinds absent from the fixtures under `unseen`.
Node counts include hidden controls. The audit checks visible controls
for missing names, blocked input and missing actions. It also flags missing
or repeated keys on actionable controls. It inspects advertised
actions without invoking them. Use `audit` alone to inspect the attached UI.

The ten fixtures cover all 25 native control kinds. The offline `gallery`
fixture builds a debug window with the same constructors and event routing
as the client. Try the following in a fresh offline session.

```sh
uo=tools/blooduo/blooduo
$uo fixture gallery
$uo scroll gallery.scrollflag
$uo click gallery.combobox
$uo find --role option
$uo click gallery.combobox.option.1
$uo expect --target gallery.combobox --is '{"selected":1,"name":"Equipment"}'
$uo screenshot gallery --output /tmp/gallery.png
```

Dropdown options expose a zero-based `option_index`, their source control ID
in `option_source`, and a `current` flag. If the source has a semantic key,
each option uses that key followed by `.option.INDEX`. The option controls
disappear when the dropdown closes. A `via_child` hit means the combo box
or color picker receives clicks through its own background or arrow.
Scroll flag hit points follow the thumb while screenshots retain the track.

Server buttons that switch to a numbered page expose the role `tab`.
Their keys include the destination page, even when multiple buttons share
the same button ID. Inspect `target_page` and `current` to see which tab
is active. For example, in a fresh offline session run

```sh
uo=tools/blooduo/blooduo
$uo fixture tabs
$uo find --role tab
$uo click gump.7.34.tab.2
$uo expect --target gump.7.34.tab.2 --is '{"current":true}'
```

## Local agent transport

Run `tools/blooduo/blooduo --session ID listen` in the foreground. The
first stdout line contains the Unix socket path. The socket has mode 0600
inside a temporary 0700 directory. Stop the bridge with Ctrl-C or SIGTERM.
Closing the bridge leaves the game running. It accepts up to eight connections
with a 30-second idle read timeout. The bridge and `jsonl` use the same
request format. Both attach to one instance. Session discovery removes only
closed or dead manifests and preserves artifacts.

One client holds the mailbox lock through a request, including its follow-up.
The game admits one command at the input boundary after window events and
before simulation. A multi-tick step holds that slot through its final tick.
Use `capabilities` for the active renderer, execution mode, supported methods,
protocol versions and limits. Example JSON Lines for an offline session follow.

```jsonl
{"v":1,"id":1,"method":"capabilities"}
{"v":1,"id":2,"method":"batch","params":{"steps":[{"method":"step"},{"method":"status"}]}}
{"v":1,"id":3,"method":"events","params":{"follow":true,"since":0,"timeout":1}}
```

Responses echo the request ID and include `ok` with either `result` or
`error`. A failed batch reports the zero-based failing index, completed
results and cause. Remaining steps are skipped. Put `after` on the whole
request. Errors include a phase and applied state. If a wait or observation
fails after a successful action, `applied: true` means inspect the current
state before acting again. An unknown outcome also requires inspection.

An events request with follow enabled waits for one available group or the
timeout, releasing the lock between polls. Each event line has v, id,
generation and event fields. The final response includes cursor, generation
and dropped count. Send the returned cursor as `since` with its generation
on the next request. On STALE_CURSOR, refresh the snapshot and restart at
zero. The game retains up to 512 events per generation.

Run `python3 tests/automation/test_transport.py` on a host that permits
Unix sockets to exercise discovery, routing, batch errors and event streaming.

## Capture changes efficiently

Use `screenshot --region X Y W H --scale 0.5` to clip a viewport rectangle
and downsample. The result includes the original viewport, clipped origin,
output size and effective per-axis scale. Convert an output point to viewport
coordinates by dividing each coordinate by its scale and adding the origin.
The local `--raw` option writes top-down RGBA8 with stride in bytes.
Output is limited to 16,777,216 pixels. Login regions are masked in the
runtime before crops, scaling or raw export.

Pass the previous pixel digest via `--if-changed SHA256` (JSON `if_changed`)
for the same capture settings. Identical pixels return `unchanged: true`
and metadata without writing an image. Sampling and hashing still run.
## Compare screenshots

```sh
tools/blooduo/blooduo compare approved.png actual.png --output delta.png \
  --mask 10 15 80 20 --threshold 3 --allow-pixels 8
```

Repeat `--mask X Y WIDTH HEIGHT` to exclude rectangles in the final image
after cropping and scaling. Masks must fit inside the image and leave at
least one pixel for comparison. A pixel counts when the largest absolute
difference across red, green, blue and alpha exceeds `threshold` (0–255).
The result passes when at most `allow_pixels` pixels count. Both default to
zero. The difference image and bounds include only counted pixels.

A scenario resolves the approved PNG relative to the scenario file.
For example, this step tolerates small rendering differences and ignores
a changing counter.

```json
{
  "method": "screenshot",
  "baseline": "approved.png",
  "masks": [[10, 15, 80, 20]],
  "threshold": 3,
  "allow_pixels": 8
}
```

A mismatch fails the scenario. Scenario failures and agent selector or wait
failures include an evidence path when capture succeeds. The runtime returns
the image, tree, player, entities and event history in one observation.
`failure.json` links to `failure.png` and includes up to 64 recent events
and 32 request summaries. The capture shows the first diagnostic observation
after the error. A running client may already have advanced.

## Diagnose a missed click

Run `why KEY` or `inspect KEY`. Both accept hidden controls, including by
ref from `snapshot --full`. A ref such as `@e15-a707cbb7b0` contains the
element number and a suffix scoped to this session, reset, screen visit
and control version. Refresh refs after a transition or server refresh.
A resent gump can reuse its window ID. Clearing the old contents advances
the window version. The client checks these versions again immediately
before dispatch. On STALE_REF, query the tree again and verify the target
before retrying. Event cursors remain valid across ordinary screen changes.

- `layout.ancestry` runs from the root to the control. Each entry has local
  and screen rectangles in x, y, width, height order, its own offset,
  page and active page, layer and sibling order. The origin and scale
  describe how the login canvas fits the viewport. In-game units are pixels.
- `clip` is the intersection with the viewport and ancestor bounds, expressed
  as left, top, exclusive right and exclusive bottom. An empty clip is four
  zeros. `layout.clip_chain` shows which edges changed and who cropped them.
  A targeted screenshot uses the clipped rectangle.
- `layout.point` is the viewport point used for normal input, or null.
  The game samples the center and up to eight other points within the clip.
  `layout.hit_ref` identifies the winning control at the selected point or
  the center when all probes missed. A miss does not rule out a reachable
  pixel between probes. `layout.blockers` identifies modal windows, siblings,
  other overlaps, inactive pages, disabled ancestors and clipping.
- `visible` and `enabled` include inherited state. Check `hovered`, `focused`,
  `selected`, `checked` and editable `value` for interaction results. Login
  fields omit their values. Use `audit` for empty, transparent or off-screen
  nodes. The dashboard outlines the clip and marks actionable points in gold.

## Exercise input and wait for results

The [input scenario](../../tests/automation/input.json) checks a server
textbox, Unicode editing, keyboard shortcuts and right-button release.
Run it with `tools/blooduo/blooduo test tests/automation/input.json`.

```sh
uo=tools/blooduo/blooduo
$uo launch
$uo fixture gump
$uo wait --target gump.7.34.textbox.22 --presence actionable --stable-ticks 3
$uo focus gump.7.34.textbox.22
$uo clear gump.7.34.textbox.22
$uo type 'hé世界'
$uo expect --target gump.7.34.textbox.22 --is '{"value":"hé世界","focused":true}'
$uo press Ctrl+A
$uo press Backspace
$uo hover gump.7.34.button.7
$uo mousedown gump.7.34.button.7 --button right
$uo step 2
$uo expect --path right_down --equals true
$uo mouseup gump.7.34.button.7 --button right
$uo expect --target gump.7.34 --presence removed
$uo stop
```

- `focus` and `clear` return the resulting keyboard owner. The game verifies
  cleared login fields internally. Other fields are checked against the
  updated tree. Use synthetic text for tests.
- `hover` returns the actual hover owner and tooltip metadata (text or entity
  serial) when present. This describes the control, independent of any delay
  before the client draws a tooltip.
- `keydown Ctrl+K` and `keyup Ctrl+K` can span ticks. Use `keys_down`,
  `left_down` and `right_down` to inspect automation-held inputs.
  `rightclick` uses ordinary press and release handling. Coordinate targets
  are integer viewport pixels. The JSON `space` parameter accepts only
  `viewport`. Points in the login letterbox are rejected.
- `dblclick` uses the game's left-button recognizer (350 ms and four pixels
  per axis in game or login canvas coordinates). A recent press can complete
  the pair. Otherwise, the game processes the first click before rechecking
  the target on the next tick. If it changed, DOUBLE_CLICK_TARGET_CHANGED
  reports one completed click. Inspect the result before taking another action.

### Wait conditions

`expect` checks once. `wait` advances paused offline ticks or observes a
running session until all conditions match. It returns the attempt count
and number of matching observed ticks. Use `--stable-ticks N` to require
the specified conditions on N distinct successive tick observations. Other
UI updates do not reset the count. The default timeout is five seconds.
Failures include the last observation, up to four candidates for a target,
and the observed value for a state path when available.

| Presence | Matching condition |
| --- | --- |
| `exists` | Present anywhere in the current tree |
| `visible` | Visible in the current tree (default) |
| `actionable` | Reachable through input |
| `hidden` | Still present with visibility off |
| `removed` | No matching node, including hidden nodes |
| `mismatch` | The specified ref still exists and at least one supplied property changed |

Use `--is` with a JSON object of node fields such as role, value, x, y,
focused or actionable. For mismatch, supply a ref and the previous field
values. Missing fields never satisfy a property assertion. The older
`--gone` accepts either hidden or removed. State queries use `--path` and
`--equals` with typed JSON values. For example, true and 1 are distinct.
