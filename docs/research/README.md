# BloodUO client automation research

**Partially implemented.** Start with the [working CLI and tests](../../tools/blooduo/README.md). These design documents describe the full target. The launcher manages a private game mailbox via `--debug-server DIR`. The optional `listen` bridge exposes JSON Lines over a private Unix socket. No server modifications are required.

The goal is to let a person or coding agent inspect and operate a running client without desktop automation. A test should be able to open a gump, find a button by name, click it through normal input handling and inspect the result in one request. When that fails, the result should explain what received the click and show the relevant pixels.

- [Implementation checklist](implementation.md) tracks all 170 items by original number and phase.
- [Runtime and protocol design](runtime.md) covers integration points, commands, observable state, input, capture and safety.
- [Testing and delivery](testing.md) defines milestones, fixtures, replay, benchmarks and acceptance checks.
- [macOS performance and stability](macos-performance.md) prioritizes Blood client fixes and proposes native gameplay benchmarks.
- [Mac playability](macos-playability.md) traces how player input reaches the game and defines a hands-on test route.

## Delivery order

| Milestone | Checklist items | First useful outcome |
| --- | --- | --- |
| M1 · Agent control | 1–68, 71–72, 78–79, 158–159 | Drive login through a gump interaction and capture the same frame in software and Metal sessions. |
| M2 · Reliable tests | 69–70, 73–77, 80–81, 93–106, 148–157 | Run repeatable assertions from the CLI or an MCP client and diagnose timeouts. |
| M3 · Offline reproduction | 82–92, 107–118, 160–161, 164–165 | Reproduce a reported bug without a shard connection or repeated login. |
| M4 · Diagnostics | 119–147, 166 | Trace rendering, interaction and performance regressions to their source. |
| M5 · Iteration speed | 162–163, 167–170 | Rerun affected cases after edits and inspect results locally. |

Build M1 incrementally. Start with a loopback login fixture, one semantic selector, one genuine click and a synchronized PNG. Extend that path to all controls, the in-game session and native presentation. Pull minimal test fixtures, redaction and basic diagnostics into the first slice. The later milestones expand those facilities.

## Research basis

| Exact reference | Technique to adapt to BloodUO |
| --- | --- |
| [Exact overview](https://github.com/expo/exact#built-for-agentsboth-as-authors-and-as-users) | Structured accessibility, layout geometry, source attribution and state inspection. |
| [Playtest session](https://github.com/expo/exact/blob/main/game/playtest/src/session.rs) | Bounded stepping, run-until, checkpoints and replay. |
| [Observation types](https://github.com/expo/exact/blob/main/game/playtest/src/types.rs) | Selective observations, facts, changes, gestures, events and explicit resource limits. |
| [Actionability](https://github.com/expo/exact/blob/main/game/playtest/src/actionability.rs) | Share the same reachability checks between inspection and clicks. |
| [JSONL runner](https://github.com/expo/exact/blob/main/game/playtest/src/stdio.rs) | Machine-readable commands, replay bundles and pixel picking. |
| [Game guide](https://github.com/expo/exact/blob/main/game/GUIDE.md) | Frozen starts, recorded inputs, deterministic scenarios and render workload reports. |

These links point to upstream main and may change. The design uses BloodUO's existing UI and renderers. The CLI, MCP adapter and optional dashboard should all use one runtime protocol.
