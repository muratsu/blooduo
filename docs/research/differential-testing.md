# Differential testing

Use [ModernUO](https://github.com/modernuo/ModernUO) to record a short interaction on a private Mac. Save what ClassicUO received, what the user did and what ClassicUO produced. **Every regression run uses the saved recording and BloodUO alone.** The server is already stopped when ClassicUO checks its own recording.

```text
Capture on the recording Mac
    ModernUO on loopback <--> ClassicUO  -->  private capture
    ModernUO stops

Reference validation
    private capture --> offline ClassicUO --> compare with live observations
    only a match produces validated.json

Regression on any prepared Mac
    validated capture --> offline BloodUO --> report.html + report.json
```

See the [implementation plan](differential-testing-plan.md) for priorities and acceptance criteria. The [scenario catalog](differential-scenarios.md) describes each proposed recording, its server setup and the evidence to compare.

## Use the configured Mac

Run commands from the BloodUO repository root. In a new shell, set the asset directory if it differs from the default.

```sh
export PATH="$HOME/.blood/bin:$PATH"
export BLOODUO_DATA_DIR="$HOME/Downloads/Ultima Online Classic"
lab=tools/blooduo/differential/lab.py
```

### Verify the installation

```sh
python3 "$lab" smoke
```

This checks the plumbing without a gameplay script. It creates a unique name, starts a private shard, opens ClassicUO, enters the world, waits two seconds, closes the client and stops the shard. It then validates the capture in a separate offline ClassicUO process and runs Blood headlessly. Leave the client window alone during this check. The terminal prints the recording name and report paths.

### Record

```sh
python3 "$lab" record my-recording
```

A disposable local account signs in automatically. The client selects an existing character or creates one if the character list is empty. Recording begins at world entry. Finish by pressing Return **in the terminal**. Alternatively, supply `--seconds 15` to stop automatically. Use a new name for each recording. Letter, digit, hyphen and underscore names are supported. Existing recordings are preserved.

The command stops ModernUO and runs the same inputs and server events through a fresh offline ClassicUO process. It writes a validation marker only after the compared state and ordered actions agree. If this check fails, inspect the reference report first. A reference failure is a recording or replay problem until investigated.

To recheck an unchanged recording against its original client build, run

```sh
python3 "$lab" validate my-recording
```

### Run a regression offline

```sh
python3 "$lab" test my-recording
```

This command uses the Blood compiler or its cached client, Python 3.11+, Pillow, the local game files and a validated recording. It skips the server, C# client, .NET SDKs and account entirely. It uses a private local debug mailbox, launches Blood with `--offline`, and never supplies a shard endpoint. Expected state and outgoing actions are comparison data only.

For a second Mac, copy the recording's `manifest.json`, `validated.json`, `capture/frames.jsonl` and referenced `capture/*.png` into the same relative directory under `.local-differential/captures/<name>/`. Use a trusted private transfer. Leave server files, passwords, logs and earlier reports behind. Install the same assets locally. The manifest checks the client version, viewport, tiledata and capture file digests. It does not fingerprint the entire asset installation or authenticate untrusted recordings.

### Synthetic gump parity without a recording

To compare gump rendering alone, without ModernUO, an account, or a saved
recording, use the synthetic layout harness. It feeds the same `0xB0` gump
packet to the offline ClassicUO UI layer and to a headless BloodUO session, then
crops both captures to the gump bounds and reports any changed pixels:

```sh
python3 tools/blooduo/differential/gump_parity.py --list
python3 tools/blooduo/differential/gump_parity.py --case basic-panel
```

Built-in cases cover panels, tiled semi-transparent gump art with
`checkertrans`, and text/control rendering. Add your own layouts with
`--layout-file cases.json`; outputs stay under `.local-differential/gump-parity/`.
See the [differential README](../../tools/blooduo/differential/README.md#synthetic-gump-parity)
for the schema and options.

For **client-native gump/UI states** (skills, status, paperdoll, options, etc.),
use the companion runner and committed case catalog:

```sh
python3 tools/blooduo/differential/ui_parity.py --list
python3 tools/blooduo/differential/ui_parity.py --case skills-trade-expanded
```

It opens the same native gump at explicit coordinates in both clients, applies
the same pointer/scroll setup actions, and compares the UI-layer gump bounds
plus margin. Outputs stay under `.local-differential/ui-parity/`. See
[Native UI state parity](../../tools/blooduo/differential/README.md#native-ui-state-parity).

## Reading results

Each execution writes a separate directory under `.local-differential/captures/<name>/`.

| File or directory | Purpose |
| --- | --- |
| `capture/` | Live ClassicUO event stream, reference observations and PNGs |
| `manifest.json` | Capture format, repository revision, server pin, ClassicUO binary digest and input checksums |
| `reference-*/` | Offline ClassicUO self-check, observations and reports |
| `validated.json` | Binds the successful self-check to this manifest |
| `blood-*/` | Offline Blood observations and reports for one run |

Open `report.html` for paired frames and differences. Use `report.json` for automation. Exit code 0 means no automated failure, 1 means a mismatch or a blocked comparison, and 2 indicates a launch or input error. Check `visual_status` even on success. Manual review can still be pending. An interrupted process can also leave a partial directory. No validation marker means no regression run.

1. Start at the earliest differing checkpoint and compare its inputs and packets in `capture/frames.jsonl` with the corresponding output row.
2. Check whether both clients received the same sequence and whether the difference reflects input routing, timing or field interpretation. Later differences may follow from an earlier action because playback continues with the original server responses.
3. Review screenshots separately. The three panels show captured ClassicUO, the replay and the difference image. The changed-pixel count uses an RGBA channel threshold of 3. Animation phase, lighting, the OS cursor and renderer differences can affect pixels even during self-replay. **A state match does not certify visual parity.**

### Visual scoring and review

Blood reports compare each screenshot with the capture and exclude locations where the validated ClassicUO replay also changed by more than 3 in any RGBA channel. Hover over a cell for raw, noisy and remaining counts. The percentage divides remaining changes by the entire region area. A single replay can mask a real difference at the same location. Inspect the linked self-replay and raw difference before attributing a cause.

The initial thresholds are 2% for review, 15% for failure and 30% for critical failure in **any** region. Noise covering 30% also requests review. These defaults need calibration across scenarios. The toolbar, scene and message bands use fixed 640 × 480 viewport coordinates. The pointer crop and backpack bounds come from the recording when available. Regions overlap and include the background and overlays. A high message score alone cannot identify a text bug.

The lab stores per-frame counts in `visual_review[].regions` and groups flagged or review-worthy checkpoints in `visual_analysis.groups`. Three or more affected checkpoints mark a region as recurring. The following commands rebuild a saved run's reports and derived diffs in place, then list regions that recur within a run or across runs. Neither command starts a client or server. Rescoring uses the current validated reference for that recording.

```sh
python3 tools/blooduo/differential/lab.py rescore 21-rising-chest blood-1798262498759496000
python3 tools/blooduo/differential/lab.py recurring
```

Each scored run includes `visual-review.md` with links to image trios. Start with peaks and trigger frames. Grouping by region helps prioritize investigation and can combine unrelated causes. For an optional model review of one frame, run the following from the repository root only if the images may be shared with your configured Codex provider. The automated lab never sends them.

```sh
case_dir=.local-differential/captures/21-rising-chest
run="$case_dir/blood-1798262498759496000"
ref=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["visual_analysis"]["baseline"])' "$run/report.json")
codex exec --sandbox read-only --ephemeral -o "$run/review-194.md" \
  -i "$case_dir/capture/194.png" -i "$case_dir/$ref/194.png" -i "$run/194.png" \
  "Compare the attached capture, ClassicUO replay and BloodUO at checkpoint 194. Identify visible differences unique to BloodUO by location and impact. Separate observations from hypotheses."
```

## Storage and cleanup

Reusable scenario definitions, setup templates, scripts and checks live in the
repository. Generated private captures, screenshots, reference reports and
BloodUO runs live under `.local-differential/captures/` and are disposable; a
validated scenario with its reference and two Blood runs is typically 55–85 MB.
When a recording is no longer needed locally, remove it and regenerate the
capture, reference and comparison when you next run it end to end:

```sh
python3 tools/blooduo/differential/lab.py clean my-recording
python3 tools/blooduo/differential/lab.py clean --all --dry-run
python3 tools/blooduo/differential/lab.py clean --all
```

## What is covered

- The private format `modernuo-local-v1` stores decoded inbound world packets beginning with 0x1B, ordered logical input, ClassicUO update intervals and event positions within each checkpoint. This preserves server responses without a running server. The [synthetic v1 tools](../../tools/blooduo/differential/README.md) remain separate.
- The test client captures a 640×480 logical view. Supported input includes pointer movement, left and right buttons, vertical wheel direction, unmodified Tab, Return, Escape, F1, F2 and arrow keys. Text, unsupported keys and extra buttons invalidate a capture. Avoid resizing and keep interactions short. A capture is bounded to two minutes and 16 MB of incoming packet data. Blood's bounded trace can fill earlier and blocks on overflow.
- Checkpoints compare world entry, player serial, position, map, facing, graphic, health, targeting, number of health bars and whether an item is held. Ordered semantic actions include movement, clicks, attacks, item transfers, status and target replies. The Blood trace begins after world entry, so its initial outgoing handshake is excluded. Ping traffic is excluded. This is a subset of the protocol.
- ClassicUO uses recorded update order. Blood approximates elapsed time with fixed simulation steps and queues recorded events in checkpoint order. Timing-sensitive discrepancies require inspection. Screenshots are sampled on control changes and at the end. Audio, full UI trees, arbitrary text, live server decisions after divergence and exact frame pacing are outside the current comparison.
- Only use the dedicated local account. The private stream can contain world coordinates, names, messages, UI content and visible game artwork. It is distinct from the [sanitized recording format](../../tools/blooduo/recording/README.md). Never publish or commit the private directory. The account password stays in `.local-differential/local-password` and reaches the capture process through its environment. Login packets and raw outgoing messages are excluded from the event stream.

## Set up a new recording Mac

Use an Apple Silicon Mac with Homebrew, Git, Python 3.11+, Blood and the game assets. Install the [Python requirements](../../tools/blooduo/requirements.txt) in your environment, then run

```sh
python3 -m pip install -r tools/blooduo/requirements.txt
bash tools/blooduo/differential/setup-mac.sh
python3 tools/blooduo/differential/lab.py smoke
```

The [setup script](../../tools/blooduo/differential/setup-mac.sh) initializes submodules, installs Homebrew dependencies and prepares SDKs. ClassicUO uses .NET 10 under `~/.dotnet`. ModernUO uses .NET 11 under `.local-differential/dotnet`. The [server launcher](../../tools/blooduo/differential/modernuo.py) pins [ModernUO ad44b97](https://github.com/modernuo/ModernUO/tree/ad44b97a5866980a979b342c2ddaefdfcaf0e074). Its version calculation needs Git history. Server sources, builds, configuration and world data stay local.

After editing the harness, run `python3 tools/blooduo/differential/lab.py setup` to rebuild. The test client lives in `reference/ClassicUO/bin/Differential/net10.0`. The ordinary client build has no capture hooks. The lab uses client version 7.0.118.46, isolated settings and profiles, and no assistant plugins.

ModernUO binds only to `127.0.0.1:25934`. The ping service and external address detection are disabled. First boot accepts the server's default expansion and maps and declines owner account creation. The launcher checks the listener and configured asset path before startup. If startup fails, inspect `.local-differential/server.log`. For a client error inspect the run's `classic.log`. Correct the cause before recording under a fresh name.

Run the Python checks independently with `python3 -m unittest discover -s tests/polish/differential`.
