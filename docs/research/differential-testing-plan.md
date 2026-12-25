# Differential testing implementation plan

**Goal** — Build a repeatable macOS regression suite covering 24 gameplay situations, from a first inventory interaction to the Harrower's transformation. Use ModernUO during recording only. A developer with BloodUO, matching local game assets and a validated recording must be able to run the comparison offline.

The [operating guide](differential-testing.md) explains the working commands. The [scenario catalog](differential-scenarios.md) specifies the server setup, player actions and evidence for each ID. This plan defines the order of work and how to decide whether a case is ready.

## Starting point

The world-entry smoke test has passed through live ClassicUO capture, offline ClassicUO validation and repeated BloodUO replay. The current comparison covers selected player fields, targeting, held-item state, health-bar count and supported outgoing actions. Screenshots are available for review. The 24 gameplay cases are proposed work.

## P0 · Make the recordings trustworthy

These three workstreams can proceed in parallel. Agree on scenario ID, variant, setup revision, entity roles and checkpoint names before collecting recordings.

| Workstream | Deliverable | Acceptance test |
| --- | --- | --- |
| Server preparation and reset | Add a local setup selector to the [launcher](../../tools/blooduo/differential/modernuo.py). Prepare the character, inventory, location, actors and encounter state before recording. Keep privileged commands on the server. | Prepare the same case twice from a clean world. Verify the intended starting conditions, ordinary player permissions and absence of leftovers. A missing actor blocks recording. |
| Comparable observations | Extend both client adapters to capture relevant mobile identity, body, hue and health, item parent and equipment layer, gump identity and replies. Map serials to roles such as player, pet and boss. | Change one recipient, duplicate one action and move one item to the wrong parent in test data. Each mutation must identify the first affected checkpoint. Missing required fields must block the check. |
| Visual checkpoints | Add capture triggers for changes such as a health update, a disappearing object or a body transformation. Save before, during and after frames with the relevant crop and pointer position. | Capture an intermediate change without extra mouse input. Seed a stale image while keeping state correct and verify that the visual check flags it. Keep unautomated judgments marked for review. |

Use the server's normal mechanics for outcomes. Trigger helper actions from observable events where possible. Record which triggers fired and the relevant entities so a recording cannot pass simply because nothing happened.

## First six recordings

Build these in order as soon as their P0 dependencies are ready. Cases 13 and 21 bring two harder problems forward so we learn whether the tooling handles death and changing elevation before expanding the suite.

| Order | ID | Situation | Decisive check |
| --- | --- | --- | --- |
| 1 | 01 | Two identical sheep cross | The original bar still targets the first sheep. Clicking the other sheep returns a different serial. |
| 2 | 02 | Full backpack | A rejected drop restores the item. A second drop into an empty bag leaves exactly one copy under the correct parent. |
| 3 | 06 | Last bandage | One use and one target reply consume the final bandage. The visible fill follows the delayed HP update. |
| 4 | 09 | Movement correction on a bridge | The scripted rejection occurs. Position, facing and subsequent walk requests recover without a second camera jump. |
| 5 | 13 | Death with an active spell cursor | Death clears stale targeting. Resurrection restores the expected body, health and paperdoll. |
| 6 | 21 | Rising treasure chest | One chest retains its identity through successive Z changes. The surfaced chest receives the intended click among guardians. |

## P1–P3 · Complete the catalog

| Phase | Remaining IDs | Coverage | Additional dependency |
| --- | --- | --- | --- |
| P1 · Beginner and adventurer | 03–05, 07–08, 10–12 | Doors, equipment, vendors, disappearing targets, poison, corpse decay, roofs and crafting | Vendor and crafting replies, status flags, object deletion and click ownership |
| P2 · Veteran | 14–18 | Cross-facet recall, pet control, spell fields, moving boats and trading | Scripted second actor, facet transitions, relative positions and trade revisions |
| P3 · Endgame | 19–20, 22–24 | Champion waves, Barracoon, Doom rooms and levers, Harrower transformation | Encounter staging, crowd identity, synchronized helpers and phase-change triggers |

Use **24** as the first boss showcase once remote health and identity are reliable. Verify that the same boss changes form, refills its bar and spawns tentacles. Record a separate clip for the drain if the sequence is too long for one reliable capture.

## Definition of done for each recording

1. Document the setup revision, actor roles, required checks and expected trigger. Aim for a 5–15 second clip. Give alternate outcomes separate recordings.
2. Verify that the setup and trigger actually occurred. Preserve the live ClassicUO evidence and stop ModernUO.
3. Replay in offline ClassicUO. Require the measured state and ordered actions to agree with the live recording. Investigate any discrepancy before accepting the reference.
4. Run BloodUO twice offline with both launchers unavailable. Require repeatable results. A reproducible BloodUO mismatch is a valid regression finding.
5. Record the first divergence, its evidence and any remaining visual judgment. Classify the finding as a client defect, intended difference, harness issue or unresolved. Keep incomplete coverage explicit.
6. Keep private recordings, screenshots, credentials and game data out of Git. Commit reusable setup definitions, checks and documentation. Reference changes require deliberate review.

## Release criteria

Track validated recordings, repeatable BloodUO matches, reproducible differences, blocked cases and outstanding visual reviews separately. Count each of the 24 IDs once even when it has multiple variants. A case is fully covered only when every required branch has a validated recording and its decisive checks have been evaluated. A passing smoke test alone does not count toward gameplay coverage.
