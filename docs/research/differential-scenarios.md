# Differential testing scenarios

These are proposed recordings for the [offline differential workflow](differential-testing.md). Use ModernUO to put a character seconds away from an interesting decision. Record the decision and its consequences in ClassicUO, shut down the shard, validate in ClassicUO, then compare in BloodUO. No progression grind or live encounter is required on a regression machine.

## First recording batch

Follow the [implementation plan](differential-testing-plan.md) for prerequisites, rollout phases and the definition of done.

Start with **01, 02, 06, 09, 13 and 21**, in that order. The first two establish whether a player can trust what they click and drag. The next two test recovery after the server changes the situation. The last two put the same basic interactions under pressure. Try **24** as the first endgame showcase once we can observe non-player health and identity.

Keep each recording around 5–15 seconds. Give each branch its own recording. For example, record a successful drop and a rejected drop separately. Once the input or server decision changes, the remainder of a saved stream may no longer make sense.

## Reading the checks

- **Measured** covers existing player state, targeting mode, held-item flag, health-bar count and supported outgoing actions after world entry. Inspect the actual reference trace before setting an expectation.
- **Visual** means inspect the paired screenshots. The existing report counts changed pixels but cannot judge whether the behavior is correct. Capture intermediate states with an explicit screenshot trigger or an added checkpoint when no control change occurs.
- **Extend** identifies additional observations or controls needed to automate the deciding check. A state match alone cannot certify these cases.

Server arrangements below are proposals. The current launcher creates a local player and enters the world. It does not furnish these rooms, kits, scripted helpers or encounters. The recording player should have normal player permissions so access, weight and targeting rules still apply.

## Beginner · Learn to trust the interface

| ID | Recording and server setup | Player action | Deciding evidence |
| --- | --- | --- | --- |
| 01 | **Two identical sheep.** Put two visually identical mobiles a tile apart and bring them across each other. | Drag a bar from the first sheep before they cross. After the crossing, target its bar, then target the other sheep in the world. | **Measured** One bar, two distinct target serials in the right order. **Visual** The bar stays with the original animal. Have the server damage only that animal. |
| 02 | **The full backpack.** Supply a bag at its item limit, a second empty bag and an unstackable item. | Drop into the full bag, wait for rejection, then retry in the empty one. | **Measured** Pickup and drop order, held flag clears, second pickup succeeds. **Extend** Check the item's parent after each attempt. **Visual** Exactly one copy, no ghost under the cursor. |
| 03 | **The wrong side of the door.** Put a door across a diagonal route and a usable object just beyond it. | Try the blocked route, open the door, move through, then use the object. | **Measured** Position and facing recover, one use goes to the object. **Visual** The open door's old footprint stops intercepting clicks. |
| 04 | **Dress in a hurry.** Equip a sword and shield and place a two-handed weapon in the pack. | Try equipping it, resolve any conflict the reference reports, then restore the original gear. | **Measured** Equip actions and item serials. **Extend** Compare equipment layers and displaced items. **Visual** Paperdoll and world agree even after rejection. |
| 05 | **One coin short.** Open a provisioner with fixed stock. Give the player one gold less than the intended basket costs. | Submit the basket, reduce it by one item and retry. | **Visual** The rejection is readable, quantities remain usable and the successful purchase updates once. **Extend** Compare vendor replies, gold and inventory totals. |
| 06 | **Last bandage.** Start injured, with one bandage and the player's own bar already opened through recorded input. | Double-click the bandage, target the bar, then wait for the heal. | **Measured** One use, one target reply for the player, target cursor clears and HP changes. **Visual** The last bandage disappears and the bar fills without reopening. |

## Adventurer · Interruptions and recovery

| ID | Recording and server setup | Player action | Deciding evidence |
| --- | --- | --- | --- |
| 07 | **The disappearing target.** A helper removes a creature just after a spell asks for a target. Place another one behind it. | Click the vacated pixel, then cancel any remaining cursor with Escape. | **Measured** Compare the actual recipient or cancellation against ClassicUO. Never reuse a removed serial. **Visual** Highlight and cursor clear together. |
| 08 | **Poison at half health.** Arrange a controlled poison tick, cure and delayed heal separated by a second. | Keep the player bar open while using the cure. | **Measured** Compare HP progression. **Extend** Observe poison flags and buff lifetime. **Visual** Check whether the bar switches appearance at cure time, independently of the heal. |
| 09 | **Rubber-band at the bridge.** Stage a narrow crossing and have the shard reject one movement request during a turn. | Hold right mouse to move, change direction on correction, then stop. | **Measured** Check walk order, facing and final tile. **Visual** Camera follows the corrected player without a second snap or continuing to walk in place. |
| 10 | **Loot before the corpse disappears.** Place a nearly expired corpse containing two items. | Loot the first, pick up the second just before decay and attempt a drop. | **Measured** Held state and action order. **Extend** Track deletion, final item ownership and closed container. **Visual** No orphaned loot window. |
| 11 | **The house that eats clicks.** Put a chest under a roof and an exterior sign along the same sight line. | Enter, use the chest, leave and use the sign from outside. | **Measured** Compare serials for both uses. **Visual** Roof visibility, clipping and click ownership change together. |
| 12 | **Craft with the last ingot.** Give the player a crafting tool and exactly enough resources for one guaranteed success. | Craft once, choose the repeat action, then close the resulting message. | **Visual** Gump updates in place and the failure is visible. **Extend** Compare gump button replies, tool uses and resource deltas. |

## Veteran · Multiple systems at once

| ID | Recording and server setup | Player action | Deciding evidence |
| --- | --- | --- | --- |
| 13 | **Die with a spell on the cursor.** Arm a target, then let a scripted attacker deal lethal damage beside a healer. | Try the pending target, accept resurrection and reopen the paperdoll. | **Measured** HP, body graphic, cursor state and absence of a stale target reply. **Visual** Ghost palette, death view and restored paperdoll. **Extend** Death flag and resurrection gump reply. |
| 14 | **Recall across facets.** Prepare a charged runebook with a valid cross-facet destination. Put distinctive scenery at both ends. | Recall with the backpack and a mobile bar open. Use an object at the destination. | **Measured** Map, position and destination serial. **Visual** Old terrain and mobiles disappear. Compare which windows survive with ClassicUO. |
| 15 | **Pet or look-alike?** Put a bonded pet beside an identical wild creature. Use a helper to wound the pet. | Open the pet's bar, issue a command through its context menu and bandage the pet while both creatures move. | **Measured** Target identities and bar count. **Extend** Pet ownership, context menu replies and remote health. **Visual** No swapped nameplates or bars. |
| 16 | **Field spell on a staircase.** Prepare a raised landing and place a spell field across its edge. | Aim at the upper tile, move alongside it, dispel a segment and try crossing. | **Measured** Target coordinates, graphic, Z and movement. **Visual** Check field depth against stairs and actors and removal of the correct segment. |
| 17 | **Boat in motion.** Put the player on a boat beside a pier with cargo on deck. A helper steers and turns it. | Stand still through the turn, then walk one tile and use the cargo. | **Measured** Position and use serial. **Extend** Compare deck-relative offsets. **Visual** Cargo, hull and player move together without sliding or duplicate sprites. |
| 18 | **The last-second trade.** A second local actor offers an item and changes the offer after the player accepts. | Observe the acceptance state, then approve the final offer. | **Visual** Acceptance resets when the reference resets it. **Extend** Compare trade revisions, acceptance flags and final ownership. Only the recorded player's client is needed offline. |

## Endgame · Crowds, transformations and encounter transitions

| ID | Recording and server setup | Player action | Deciding evidence |
| --- | --- | --- | --- |
| 19 | **A champion wave breaks.** Stage a Vermin Horde spawn one kill before a wave transition. Keep one old enemy alive and visible. | Finish the triggering enemy and select a new arrival through the crowd. | **Measured** Compare the target serial. **Extend** Count creates, deletes and persistent entities by serial. **Visual** Look for disappearing survivors, corpse layering and stuck animations. |
| 20 | **Barracoon's disguise.** Trigger Barracoon's polymorph on the player while ratmen are present. Record his self-transformation separately. | Keep a bar open and try to reselect the transformed mobile. | **Measured** Player graphic in the first variant and selected serial in both. **Extend** Track remote body and hue. **Visual** Old equipment layers vanish when appropriate. |
| 21 | **A treasure chest rises through the ground.** Place a decoded map at a known dig site. Position the character with a clear view. | Start digging, keep the cursor over the site and try the chest after it surfaces among guardians. | **Measured** Final use serial and target coordinates. **Extend** Sample chest Z, identity and hit recipient throughout the rise. **Visual** One rising chest, correct dirt layering and no underground duplicate. |
| 22 | **Doom locks behind you.** Stage a Gauntlet room at its activation boundary with its linked doors visible. | Cross the boundary, try the locked door, then have a helper finish the room and retry. | **Measured** Door use and final movement. **Extend** Record linked door graphics and hues, trap lifecycle and room state. **Visual** Check both doors and their click regions. |
| 23 | **The Doom lever puzzle.** Position the recording character on the designated pad and use local helpers for the remaining participants. | Complete the correct sequence while observing the room. Record a wrong sequence separately. | **Measured** Compare teleport destination or damage. **Visual** Bolt, camera recentering and cleanup. **Extend** Track puzzle controls and helper occupancy during capture. |
| 24 | **The Harrower refuses to die.** Stage the first form at low health and hold a bar on it. A helper delivers the phase-changing hit. | Retarget the new body, then select a tentacle and remain in drain range. | **Measured** Boss and tentacle target identities, player HP and bar count. **Extend** Verify the same boss serial changes to body 780, hue 0x497, refills HP and gains tentacles. **Visual** No false corpse, stale empty bar or two bosses. |

## Preparing the server for recording

1. **Create a local-only staging command outside the recorded input stream.** Select a named setup before login. Keep privileged operations on the server. Prefer a normal character over using owner privileges to play the test.
2. **Record setup outcomes.** Save the chosen facet, location, skills, inventory and relevant serials as private fixture metadata. A setup name alone cannot prove that the expected actors spawned.
3. **Use observable triggers.** For example, start a helper action on receipt of a target request or the first pickup. Use the server's normal mechanics for the outcome. Avoid fixed wall-clock sleeps where latency changes which action wins.
4. **Separate long encounters into short clips.** Stage prerequisites before world entry. For effects that require several minutes, stage the effect near expiration in a separate recording. Never accelerate only one replay client.
5. **Keep validation strict.** Reject missing setup, unobserved triggers, missing final effects, trace overflow and failed ClassicUO self-replay. Use a separate observation checklist for each case. If the decisive field is unavailable, report the case as partial even if every current comparison passes.

## Server implementation anchors

These links point to the pinned ModernUO revision used by the local launcher. They establish which mechanics can be staged. They do not imply that a fresh world already contains the encounters.

- [Treasure map and dig timer](https://github.com/modernuo/ModernUO/blob/ad44b97a5866980a979b342c2ddaefdfcaf0e074/Projects/UOContent/Items/Maps/TreasureMap.cs) and [champion definitions](https://github.com/modernuo/ModernUO/blob/ad44b97a5866980a979b342c2ddaefdfcaf0e074/Projects/UOContent/Engines/CannedEvil/ChampionSpawnInfo.cs)
- [Barracoon](https://github.com/modernuo/ModernUO/blob/ad44b97a5866980a979b342c2ddaefdfcaf0e074/Projects/UOContent/Mobiles/Special/Barracoon.cs), [Harrower transformation](https://github.com/modernuo/ModernUO/blob/ad44b97a5866980a979b342c2ddaefdfcaf0e074/Projects/UOContent/Mobiles/Special/Harrower.cs) and [tentacle drain](https://github.com/modernuo/ModernUO/blob/ad44b97a5866980a979b342c2ddaefdfcaf0e074/Projects/UOContent/Mobiles/Special/HarrowerTentacles.cs)
- [Doom Gauntlet](https://github.com/modernuo/ModernUO/blob/ad44b97a5866980a979b342c2ddaefdfcaf0e074/Projects/UOContent/Engines/Doom/GauntletSpawner.cs) and [lever puzzle](https://github.com/modernuo/ModernUO/blob/ad44b97a5866980a979b342c2ddaefdfcaf0e074/Projects/UOContent/Engines/Doom/LeverPuzzle/LeverPuzzleController.cs)
