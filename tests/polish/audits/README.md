# Audit case definitions and detector tests

This directory owns the audit case definitions, shared example snapshot,
automated detector/seeded tests and local baseline location for the P0
visual/interaction audits. Run the harness from the repository root:

```sh
export PATH="$HOME/.blood/bin:$PATH"
export BLOODUO_DATA_DIR="$HOME/Downloads/Ultima Online Classic"
python3 tools/blooduo/audits/run --suite offline --repeat 5 --seeds
python3 tests/polish/audits/test_detectors.py
python3 tests/polish/audits/test_seeds.py
```

* `shared-example/` — exact copy of the plan's v1 manifest/timeline example
  (validated locally and by `tools/blooduo/recording/schema.py`).
* `cases/` — private case definitions (`drag_player`, `health_update`,
  `target_occlusion`, `gold_drag`, `chat_submit`, `resize_stack`) with live
  geometry resolution, timeline building and expected check specs.
* `baselines/` — **local only, git-ignored** reviewed baselines and
  `baseline.json` reviewer metadata created with `--approve-baselines`.
* `test_detectors.py` — pure detector/baseline/mask/validation unit tests.
* `test_seeds.py` — offline six-case integration + seeded-defect proof (skips
  only when local UO assets are unavailable).

See [`tools/blooduo/audits/README.md`](../../../tools/blooduo/audits/README.md)
for full case details, thresholds, baseline review steps, native coverage and
observation gaps.
