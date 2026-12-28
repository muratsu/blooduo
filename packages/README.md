# BloodUO workspace

The [main README](../README.md) covers installation and play on macOS. This directory contains the complete Blood client. [workspace.blood](../workspace.blood) includes every package under [packages/](./), and [package.lock](../package.lock) pins the packages supplied by Blood.

## Follow a frame through the client

1. [app](app/) starts at `blooduo.app.main`, reads [configuration](configuration/), and runs the frame loop. [asset_set](asset_set/) brings together the archive readers in [io](io/) and the decoders in [assets](assets/).
2. [netio](netio/) handles the connection. [network](network/) and [packets](packets/) handle protocol data. [session](session/) processes incoming messages and player actions, updating the [world](world/) and the active [scenes](scenes/).
3. [input](input/) and [uimanager](uimanager/) route keyboard and pointer events to [UI controls](ui/). [login_ui](login_ui/) builds the login flow. [gumps](gumps/) implements game windows and dialogs.
4. [uo_renderer](uo_renderer/) draws the world and [ui_renderer](ui_renderer/) draws the interface. [graphics](graphics/) presents the layers through Metal. [audio_engine](audio_engine/) mixes audio and feeds Core Audio.

## Development loop

Run these commands from the repository root with `blood` on your path.

```sh
blood run blooduo.app.main -- --help
blood test packages/app
blood test packages/session packages/scenes packages/uo_renderer
blood check --all-errors
blood test
```

For a reproducible rendering check, set `DATA` to your game directory and capture a frame. Offscreen rendering still requires Metal.

```sh
blood run blooduo.app.main -- --render-demo --headless --frames 2 \
  --width 320 --height 240 --data-dir "$DATA" --output /tmp/blooduo-demo.png
```

For interaction tests, see the [automation CLI](../tools/blooduo/README.md). The [differential testing notes](../docs/research/differential-testing.md) describe how to compare client behavior with the [ClassicUO reference source](../reference/ClassicUO/src/).
