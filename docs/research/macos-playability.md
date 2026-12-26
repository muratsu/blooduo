# Can you play BloodUO comfortably on a Mac?

**First priority — restore steering with the right mouse button.** Blood has the movement logic and tests for it, but the interactive client appears to stop short of calling it. A player could log in, move with the keyboard and still be unable to steer in the familiar way.

This is a source review against the ClassicUO client in this repository. No hands-on Mac session or shard test has been run. The findings below distinguish code paths from predicted symptoms. The [performance review](macos-performance.md) covers frame pacing, memory and audio.

## What to fix first

| Priority | Player task | Finding | First check |
| --- | --- | --- | --- |
| P0 | Start a normal session | Direct launch defaults to a 10-second runtime and requires an explicit window flag. | Stay at character selection for a minute, then enter the world. |
| P0 | Steer and run | The scene movement function has only test callers. | Hold secondary click in open terrain, change direction and release. |
| P0 | Open a door, use an item or select a character | Double-click timing depends on frame count. The recognizer accepts only left clicks. | Repeat a 250 ms pair at 30, 60 and 120 FPS. |
| P1 | Select an enemy or aim a spell | The world picker uses approximate rectangles and player elevation for ground hits. | Aim between overlapping sprites and at a higher tile. |
| P1 | Type, use macros and switch apps | Multiple input handlers can see one key. Focus loss needs a held-input test. | Type a bound key in chat and switch apps while steering. |
| P1 | Manage inventory on a trackpad | Scroll magnitude and horizontal direction are lost in the interactive route. | Scroll a journal horizontally, then drag an item across windows. |

## Getting into the world

The [app defaults](../../blood/packages/app/bootstrap.blood#L85) start at 320 × 240 with a 10-second limit. [Window selection](../../blood/packages/app/pipeline.blood#L1213) requires `--window`. The [interactive loop](../../blood/packages/app/interactive.blood#L1755) enforces the timeout throughout the session, including after login. The [automation launcher](../../tools/blooduo/client.py#L129) supplies its own dimensions and timeout, so a successful fixture launch can hide the direct-launch problem.

For a manual test, add the following flags to the configured client invocation. Keep the existing data directory, client version and shard settings. Enter credentials through the login form.

```text
--interactive --window --width 1280 --height 800 --timeout 7200
```

This still stops after two hours. Give normal interactive play a visible window, a readable initial size and no implicit session deadline. Preserve explicit limits for automation. Show connection failures in the window with a retry action. Verify the login form remains usable after a failed connection and that a returning character restores the saved UI layout.

## Movement and double-clicks

### Follow the secondary button through the client

1. The [window backend](../../blood/packages/graphics/ui_window.blood#L408) recognizes the right button. The [interactive handler](../../blood/packages/app/interactive.blood#L1097) queues mouse events for the session.
2. The [session mouse handler](../../blood/packages/session/ui.blood#L2057) cancels auto-walk on right press. The [macro input adapter](../../blood/packages/session/input_macros.blood#L242) excludes left and right presses from its scene dispatch. [Right release](../../blood/packages/session/ui.blood#L2300) can request a context menu.
3. The scene already implements [press and release](../../blood/packages/scenes/game_scene_input_handler.blood#L743) and [movement toward the pointer](../../blood/packages/scenes/game_scene_input_handler.blood#L342). The latter switches to running at a distance of 190 units from the camera center. Only [scene tests](../../blood/packages/scenes/game_scene_input_handler_tests.blood#L920) call it in the reviewed Blood tree. The [C# update loop](../../src/ClassicUO.Client/Game/Scenes/GameScene.cs#L774) calls it before keyboard movement.

**Proposed fix.** Give a world press ownership of steering until release or focus loss. Keep presses that start on UI controls with those controls. Evaluate direction on each simulation update, even when the pointer stops moving. Use the existing movement queue and respect server acknowledgements. Distinguish a short context click from steering so releasing a run does not open a menu.

**Regression test.** Feed a press, pointer movement, several ticks and release through the interactive entry point. Check outgoing movement directions and run flags at distances 189 and 190. Repeat while crossing a backpack, releasing outside the window and switching apps. Confirm a press that begins on a container never walks the character. Repeat with an external mouse and trackpad secondary click.

### Measure clicks in elapsed time

Both [login](../../blood/packages/app/interactive.blood#L927) and [world input](../../blood/packages/app/interactive.blood#L1103) calculate time as `tick_count × 16 ms`. The [recognizer](../../blood/packages/app/interactive.blood#L848) allows 350 ms and four units of movement per axis. That admits at most 21 ticks between presses.

| Actual tick rate | Time represented by 21 ticks | Expected effect |
| ---: | ---: | --- |
| 30/s | 700 ms | Separate clicks can merge. |
| 60/s | 350 ms | Close to the intended threshold. |
| 120/s | 175 ms | Ordinary double-clicks can split. |

Use monotonic event timestamps and a controllable clock in tests. Keep the [existing boundary checks](../../blood/packages/app/debug_tests.blood#L132), then exercise the actual event path at all three rates. Preserve the [guard against clicking through a closing window](../../blood/packages/session/ui.blood#L2337). Add a separate right-double-click route for [profile-controlled pathfinding](../../blood/packages/scenes/game_scene_input_handler.blood#L770), including the Shift requirement.

## Combat, inventory and text

### Hit what the player can see

[World picking](../../blood/packages/session/ui.blood#L1673) ranks nearby mobile and item rectangles by distance. If nothing wins, the ground calculation uses the player's Z coordinate. [Target dispatch](../../blood/packages/session/ui.blood#L1763) uses that result for object and position actions. Transparent pixels, overlapping characters and stairs are the first cases to test.

Build a fixture with two overlapping mobiles, a small item, a raised tile and a partly covering gump. Record the intended serial or tile before each click. Compare the visible frame, selected serial and outgoing target coordinates. Repeat after resizing, zooming and moving between displays. If they diverge, share the renderer's projection, visible draw order and sprite masks with picking. Resolve terrain elevation from the selected tile.

### Keep chat and shortcuts separate

The [interactive keyboard path](../../blood/packages/app/interactive.blood#L1141) gates plugin hotkeys during chat, but also forwards key-down to the [session macro route](../../blood/packages/session/ui.blood#L2355). Test whether typing a bound key triggers an action. [Command maps to GUI](../../blood/packages/app/pipeline.blood#L111), while the [chat clipboard helper](../../blood/packages/app/interactive.blood#L1034) checks Control and reads the session clipboard. The [existing clipboard test](../../blood/packages/app/surfacing_tests.blood#L203) covers internal sharing. Verify external paste independently.

- Bind a harmless action to W. Type `wasd` in chat and a server text field. Expect text only. Send once with Return and cancel a second draft with Escape.
- Paste a non-secret string from a Mac text editor with Command-V. Check accented text, input method composition and selection. Keep gameplay Control bindings independent of editing shortcuts.
- Hold a direction and Shift, switch apps, release both and return. The [focus branch](../../blood/packages/app/interactive.blood#L1082) updates activity and notifies plugins. Verify movement, modifiers, capture and pending clicks are clear.

### Make the trackpad predictable

The [window mapping](../../blood/packages/app/pipeline.blood#L210) sets `up` from the sign of vertical motion. The [interactive scroll handler](../../blood/packages/app/interactive.blood#L1125) uses only that Boolean. A purely horizontal event reaching this path becomes a downward step. Ignore zero vertical motion, accumulate small deltas and route scrolling to the control under the pointer. Verify scrolling a journal never zooms the world behind it.

Drag a stack from a backpack to a second container, split it, cancel a drag and simulate a rejected drop. Check the cursor, item serial, quantity and server-confirmed destination after every step. Repeat with a trackpad and mouse. A failed drop must leave the item recoverable without relogging.

## Visual artifacts that affect play

Start with defects that hide a target, obscure a doorway or make a moving character appear to be somewhere else. Check these in motion. A single screenshot can look correct even when two consecutive frames disagree. These are source-based risks pending visual confirmation on Mac.

### 1. Names and torchlight can drift away from a moving character

The [body draw](../../blood/packages/uo_renderer/render.blood#L900) includes movement offsets. The [name label](../../blood/packages/app/world.blood#L1023) and [equipped light](../../blood/packages/uo_renderer/render.blood#L2229) start from the projected tile center without those offsets. The [world picker](../../blood/packages/session/ui.blood#L1691) also projects integer tile coordinates. During a step the body, label, light and clickable area can disagree.

**Reproduce.** Keep the camera still. Have a named character carry a torch diagonally past another character at night. Pause at the start, midpoint and end of a step. Track the feet, name center, light center and selected serial. Repeat on stairs and mounted.

**Pass condition.** The label and light follow the same movement as the body, with their intended vertical offsets. A click on the visible character selects that serial throughout the step. Derive all four positions from the same interpolated screen position if they diverge.

### 2. Walking and combat animations can skip or restart mid-action

The [live scene builder](../../blood/packages/app/world.blood#L1012) initializes each mobile's frame to zero. The [renderer](../../blood/packages/uo_renderer/render.blood#L976) adds a shared clock advancing every 110 ms and wraps at eight. The [animation cache](../../blood/packages/uo_renderer/cache.blood#L665) then wraps by the clip length. For a six-frame clip this gives `0 1 2 3 4 5 0 1 | 0 1 …`. A longer clip cannot reach frame eight through this route.

**Reproduce.** Start two identical characters walking at different times. Stop one, turn the other, then trigger an attack. Record action, frame index and clip length alongside each image. Check the rider, mount, weapon and shield together. Look for synchronized feet, skipped recovery frames and equipment that detaches for one frame.

**Pass condition.** Each action starts at the correct phase and follows its own clip timing. Use per-character action start times, actual clip lengths and explicit looping or completion rules. Synchronize equipment with its wearer.

### 3. Roofs, walls and sprites can hide the wrong object

The renderer [derives a height cutoff near the player](../../blood/packages/uo_renderer/render.blood#L2084), then [filters visible sprites](../../blood/packages/uo_renderer/render.blood#L2176). While roof hiding is active, the height check also affects non-roof objects other than mobiles and effects. [Sprite ordering](../../blood/packages/uo_renderer/render.blood#L43) uses position, elevation and insertion order for ties.

**Reproduce.** Cross a doorway in both directions with a raised walkway, nearby outdoor items and a second building in view. Walk behind a tree, under a bridge and past overlapping characters. Repeat after reloading the same scene. Record which serials were culled and the draw order of overlapping sprites.

**Pass condition.** The player remains visible indoors, unrelated scenery stays stable and the frontmost visible target receives the click. If an object disappears, check whether it was culled before changing the sort order.

### 4. Terrain seams, shadow changes and Retina blur

At 1× the renderer [builds sloped terrain from four corners](../../blood/packages/uo_renderer/render.blood#L667). At other camera zoom levels it [uses a flat rectangle for that texture](../../blood/packages/uo_renderer/render.blood#L718). [Static shadows](../../blood/packages/uo_renderer/render.blood#L1432) require 1× and [mobile shadows](../../blood/packages/uo_renderer/render.blood#L909) change shape outside 1×. The [live world camera](../../blood/packages/app/world.blood#L384) starts at [1×](../../blood/packages/uo_renderer/types.blood#L70). Verify the effective camera zoom before attributing a Mac display issue to these branches.

| Test | Hold constant | Look for |
| --- | --- | --- |
| Render a hill, shoreline and tree at 0.75×, 1× and 1.25× in a renderer fixture | Window and display scale | Square patches, cracks between tiles, disappearing shadows |
| Move the native window between standard and Retina displays | Camera zoom and logical window size | Soft text, uneven pixel widths, shifted cursor or overlay |
| Resize by one point repeatedly, then toggle fullscreen | Camera position and animation time | One-pixel borders, stale edges, black frames or stretched UI |
| Put translucent text and a tooltip over alternating black and white backgrounds | Font, hue and opacity | Dark fringes, washed-out edges or a visible rectangular matte |

For terrain failures, keep shared tile corners aligned through the zoom transform. For UI fringes, inspect the [transparent overlay](../../blood/packages/ui_renderer/render.blood#L2072) and [native composition](../../blood/packages/graphics/ui_window.blood#L191) for mismatched alpha conventions before changing the artwork.

### Isolate the first incorrect frame

Use the [capture tools](../../tools/blooduo/README.md#capture-and-inspect) on a paused, repeatable scene. Save the world layer, UI layer, composite and a native window capture at the same state. Record the camera, animation tick, asset version, window size, drawable size and display scale. Repeat with software and Metal using the same settings.

| Where the defect appears | Inspect first |
| --- | --- |
| Both world renders | Shared scene data, projection, frame selection, culling and asset decoding |
| Metal world only | Texture coordinates, sampling, hue lookup, clipping and blend state |
| UI layer alone | Glyph rasterization, control bounds, clipping and transparency |
| Native window only | Display scaling, external texture timing and overlay composition |
| Only while moving | Consecutive frames, movement offsets, animation phase and presentation timing |

The [debug composite](../../blood/packages/app/debug.blood#L1362) is assembled separately from native presentation. A clean PNG cannot rule out window flicker. Capture a short native sequence with debug readback disabled as well. Use [image comparison](../../tools/blooduo/README.md#compare-screenshots) on fixed frames, review differences at native pixel size and avoid masking the edge or sprite under investigation.

## Hands-on release check

Run the same route on a MacBook trackpad and an external mouse. Include a Retina display and, when available, a second display with a different scale. Use an offline fixture for repeatability and a controlled shard for movement acknowledgements, targeting and inventory reconciliation.

1. Launch, pause at login, choose a character and reopen the backpack.
2. Walk, run, turn, stop, pathfind and interrupt the route manually.
3. Open a door, use an item, move a stack and recover from a denied drop.
4. Select a moving target, cast at a raised tile, cancel targeting and return to movement.
5. Chat, use a macro, switch apps mid-action, resize, reconnect and verify the saved layout.

For each failure, record the build, device, scale, FPS cap, input sequence, expected action and observed result. Capture the first incorrect event or outgoing action with credentials and chat content excluded. Prioritize unintended movement, wrong targets, lost items and forced exits before cosmetic issues.
