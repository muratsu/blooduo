# BloodUO automation

Run from the repository root on a POSIX host with Blood, Python 3.11+ and
Pillow installed (`python3 -m pip install -r tools/blooduo/requirements.txt`).
The launcher builds and reuses the development client. The default launch
starts a paused offline headless session. No shard account is needed.

```sh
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
world, paperdoll and gump fixtures. Re-query references after changing
screens. Use `why`, `pick X Y` and `audit` to investigate blocked input.
Direct activation bypasses hit testing.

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

## Regression checks

```sh
python3 tests/automation/test_client.py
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
