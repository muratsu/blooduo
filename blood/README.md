# BloodUO workspace

The [main README](../README.md) covers installation and play on macOS. This directory contains the complete Blood client. [workspace.blood](workspace.blood) includes every package under [packages/](packages/), and [package.lock](package.lock) pins the packages supplied by Blood.

## Follow a frame through the client

1. [app](packages/app/) starts at `blooduo.app.main`, reads [configuration](packages/configuration/), and runs the frame loop. [asset_set](packages/asset_set/) brings together the archive readers in [io](packages/io/) and the decoders in [assets](packages/assets/).
2. [netio](packages/netio/) handles the connection. [network](packages/network/) and [packets](packages/packets/) handle protocol data. [session](packages/session/) processes incoming messages and player actions, updating the [world](packages/world/) and the active [scenes](packages/scenes/).
3. [input](packages/input/) and [uimanager](packages/uimanager/) route keyboard and pointer events to [UI controls](packages/ui/). [login_ui](packages/login_ui/) builds the login flow. [gumps](packages/gumps/) implements game windows and dialogs.
4. [uo_renderer](packages/uo_renderer/) draws the world and [ui_renderer](packages/ui_renderer/) draws the interface. [graphics](packages/graphics/) presents the layers through Metal. [audio_engine](packages/audio_engine/) mixes audio and feeds Core Audio.

## Development loop

Run these commands from this directory with `blood` on your path.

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

For interaction tests, see the [automation CLI](../tools/blooduo/README.md). The [differential testing notes](../docs/research/differential-testing.md) describe how to compare client behavior with the [ClassicUO reference source](../src/).
