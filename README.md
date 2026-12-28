<p align="center">
  <img src="docs/assets/blooduo.png" width="256" alt="BloodUO">
</p>

# BloodUO

BloodUO is an open-source Ultima Online client for **macOS**, built by rewriting [ClassicUO](https://github.com/ClassicUO/ClassicUO) in [Blood](https://github.com/anomalyco/blood). The conversion covers the entire client, from reading the first map tile to logging into a shard and playing in the world.

The client uses AppKit for its window, Metal for graphics, and Core Audio for sound. You can build and run it without .NET, FNA, SDL, or the original ClassicUO submodules. The [Blood workspace](workspace.blood) uses packages from the Blood toolchain and native macOS frameworks.

**macOS is the only supported platform today.** Windows, Linux, and browser builds are not yet supported.

## Run BloodUO

You’ll need a Metal-capable Mac, Apple’s Command Line Tools, and the [Blood toolchain](https://github.com/anomalyco/blood). This checkout has been tested with Blood 0.0.20.

From the repository root, fetch the pinned Blood packages once, then run a quick check without game files or a server.

```sh
export PATH="$HOME/.blood/bin:$PATH"
blood pkg fetch
blood run blooduo.app.main -- --self-check
```

Look for `self-check: ok`. This exercises packet handling, world updates, and UI events without opening a window.

To play, point `DATA` at your legally obtained Ultima Online Classic installation containing the map and art files. Replace `127.0.0.1:2593` with the address of a shard that allows custom clients.

```sh
DATA="$HOME/Downloads/Ultima Online Classic"
blood run blooduo.app.main -- --data-dir "$DATA" --interactive \
  --connect 127.0.0.1:2593 --audio-backend coreaudio
```

Enter your credentials in the login window. If your shard requires a specific protocol version, pass `--client-version VERSION`. See the [app guide](packages/app/README.md) for settings, profiles, and launch options.

You can also explore the game’s windows and dialogs, known as *gumps*, offline. Use the left and right arrow keys to browse them.

```sh
blood run blooduo.app.main -- --data-dir "$DATA" --playground
```

## Inside the rewrite

- **Game data.** BloodUO reads MUL and UOP archives directly from your installation, including maps, terrain, art, animations, fonts, and sounds.
- **Live play.** The Blood client handles TCP connections, login, server and character selection, packet processing, movement, and world updates.
- **Interface.** The same input and rendering systems drive the login screens, paperdoll, inventory, skills, chat, and dialogs sent by the shard.
- **Rendering and audio.** Metal draws the world and UI on separate layers. The Blood audio engine decodes and mixes sound effects and music for Core Audio playback.
- **Testing.** The client can render offscreen, save frames as PNGs, and accept input through the [automation tools](tools/blooduo/README.md). This makes it possible to replay interactions and inspect the result without driving the macOS desktop.

## Development

Start with the [Blood package guide](packages/README.md). The active client lives in [packages/](packages/). The [ClassicUO reference](reference/ClassicUO/) is only needed for source comparisons and differential tests. A normal checkout works without initializing submodules.

```sh
blood check --all-errors
blood test
```

## Credits and license

BloodUO builds on the work of the ClassicUO contributors. ClassicUO credits [OrionUO](https://github.com/hotride/orionuo), [Razor](https://github.com/msturgill/razor), [UltimaXNA](https://github.com/ZaneDubya/UltimaXNA), and [ServUO](https://github.com/servuo/servuo) as references.

The source is distributed under the [BSD 2-Clause License](LICENSE.md). BloodUO does not distribute Ultima Online game assets. Do not use this client on official Ultima Online servers.

Ultima Online® © Electronic Arts Inc. All rights reserved.
