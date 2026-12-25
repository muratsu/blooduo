# Canonical v1 example bundles

These bundles use the canonical schema owned by `tools/blooduo/recording/schema.py`.
Copy one into another test directory when a project needs an independent fixture.

- `drag-player/` is the shared example from the P0 plan: pointer down, move, up
  on the player, opening one player health bar with no held item or pickup.
- `health-target/` applies a typed health update, then a typed target request
  and a click on the player; the ordered reply action is `target_object`.
- `movement-correction/` applies a typed player movement correction.

Run from the repository root with `BLOODUO_DATA_DIR` set:

```sh
python3 tools/blooduo/recording/cli.py validate tools/blooduo/recording/examples/drag-player
python3 tools/blooduo/recording/cli.py inspect tools/blooduo/recording/examples/drag-player
python3 tools/blooduo/recording/cli.py replay tools/blooduo/recording/examples/drag-player --output /tmp/drag-report
python3 tools/blooduo/recording/cli.py repeat tools/blooduo/recording/examples/drag-player --count 10 --output /tmp/drag-repeat
```
