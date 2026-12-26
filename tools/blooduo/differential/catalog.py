"""Scenario catalog, coverage/release tracker and report CLI.

This module implements the catalog and release-tracking part of
``docs/research/differential-testing-plan.md``.  It is deliberately
independent of the ModernUO/ClassicUO launchers: it only reads local
capture directories and writes reports to explicit paths (or stdout).
Private captures are therefore treated as read-only input and remain under
the ignored ``.local-differential/`` tree.

Canonical naming conventions
----------------------------
Scenario IDs
    Two-digit zero-padded strings ``"01"`` through ``"24"``.  A scenario ID
    is counted once in the catalog and coverage report even when it has
    several required variant branches.

Phases and rollout
    ``phase`` is one of ``beginner``, ``adventurer``, ``veteran``,
    ``endgame`` (matching ``differential-scenarios.md``).  ``rollout`` is one
    of ``first-six``, ``P1``, ``P2``, ``P3``.  ``first_six_order`` gives the
    required implementation/recording order 1..6 for
    ``01, 02, 06, 09, 13, 21`` and is ``None`` otherwise.

Variants
    Lowercase kebab-case branch names, unique within a scenario.  Alternate
    outcomes get separate branches/recordings (for example
    ``02:full-bag-rejected`` and ``02:empty-bag-success``).  If a variant
    omits ``required_triggers``/``measured_checks``/``visual_checks``, every
    scenario-level trigger/check is required for that branch.

Actor roles / entities
    ``player`` is always the recorded player.  Helpers are ``helper``,
    ``attacker`` or ``healer``.  Duplicated entities use ``-a``/``-b``
    suffixes (``sheep-a``, ``sheep-b``, ``guardian-a``).  Items, containers,
    UI bars and terrain features use descriptive lowercase kebab-case roles
    (``bag-full``, ``bar-sheep-a``, ``door-a``).  ``entity`` names the
    observed type, for example ``mobile.sheep`` or ``ui.health_bar``.

Setup selector / revision
    ``setup.selector`` is the named local server staging selector and
    ``setup.revision`` is an integer incremented whenever staged conditions
    change.  A capture recording a different revision is blocked.

Trigger and check IDs
    Lowercase snake_case, unique within a scenario.  Captures record fired
    trigger IDs in ``case.json`` (or manifest) and observation checklist
    results in ``checks.json`` keyed by these IDs.

Capture directory binding
    Capture directories live under a capture root (by default
    ``.local-differential/captures``) and are named
    ``<id>-<variant>[-<suffix>]``, for example ``01-crossing-2026-01-01``.
    ``case.json`` or ``manifest.json`` may instead set
    ``scenario_id``/``scenario`` and ``variant`` explicitly.  Directories
    whose name starts with ``smoke`` are ignored as smoke plumbing and never
    count as gameplay coverage.  Unbound directories are reported as ignored.

Local capture artifact contract (all files are read-only inputs)
--------------------------------------------------------------
``manifest.json``
    Existing ``modernuo-local-v1`` manifest: ``format``, ``files`` mapping
    capture-relative names to SHA-256 digests, and any extra metadata.
    Optional keys used by the tracker: ``scenario_id``/``scenario``,
    ``variant``, ``setup_revision``, ``setup_verified``, ``triggers_fired``.
``validated.json``
    Existing marker: ``{"manifest": sha256(manifest.json bytes), "report":
    "reference-<timestamp>"}``.  The referenced ``report.json`` must exist,
    parse and have ``status == "match"``.
``reference-*/report.json``
    Offline ClassicUO validation report; ``status`` must be ``match``.
``blood-*/report.json`` and ``blood-*/frames.jsonl``
    Offline BloodUO runs.  At least two fresh run directories are required
    and their status, differences and parsed final state/action frames must
    agree to be repeatable.  Interrupted/malformed run directories block the
    capture.
``case.json`` (optional but required for full coverage)
    Scenario binding and setup/trigger evidence::

        {
          "scenario_id": "01",
          "variant": "crossing",
          "setup_revision": 1,
          "setup_verified": true,
          "missing_actors": [],
          "triggers_fired": ["bar_drag_created", "crossing_completed", ...]
        }

    Explicit ``setup_verified: false``, missing actors, a setup revision
    mismatch, or absent expected triggers block/partially cover the capture;
    a missing file leaves setup/trigger verification as ``missing``.
``checks.json`` (optional but required for full coverage)
    Observation checklist keyed by catalog check IDs::

        {"checks": {"<check_id>": {"status": "passed", "evidence": "..."}}}

    String statuses are accepted as shorthand.  Measured checks count as
    evaluated when ``passed`` or ``failed``; ``unavailable``/``missing`` or
    no entry leaves the decisive check unavailable and keeps the case
    partial.  Visual checks are resolved by ``passed``/``accepted``/
    ``reviewed``; ``review_required`` or absence keeps an outstanding visual
    review.  A passing BloodUO report alone never supplies these statuses.
``classification.json`` (required for reproducible mismatches)
    ::

        {"classification": "client_defect", "summary": "..."}

    ``classification`` must be one of ``client_defect``,
    ``intended_difference``, ``harness_issue`` or ``unresolved``.  Missing,
    malformed or unknown classifications are reported and never counted as
    classified reproducible differences.

Release criteria implemented
----------------------------
* Each of the 24 scenario IDs appears exactly once in the scenario list.
* A branch is fully covered only when its capture has a valid manifest and
  matching capture digests, a validated marker bound to that manifest with a
  matching reference report, verified setup and expected triggers, two
  repeatable BloodUO runs, decisive measured checks evaluated, all visual
  checks reviewed, and (for repeatable mismatches) a valid classification.
* A repeatable mismatch with a valid classification is a reproducible
  difference.  A repeatable mismatch without one is reported as an
  unclassified finding and keeps the branch partial.
* Missing, invalid, malformed, stale or smoke artifacts never count as
  gameplay coverage; they are reported as blocked, ignored or partial.
* Passing smoke/no-check comparisons do not satisfy decisive checks.

CLI examples::

    python3 tools/blooduo/differential/catalog.py catalog
    python3 tools/blooduo/differential/catalog.py report
    python3 tools/blooduo/differential/catalog.py report \\
        --captures .local-differential/captures /tmp/other-captures \\
        --json /tmp/coverage.json \\
        --markdown /tmp/coverage.md \\
        --html /tmp/coverage.html
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CAPTURES = ROOT / ".local-differential/captures"

SCHEMA = "blooduo-differential-catalog-v1"
REPORT_SCHEMA = "blooduo-differential-coverage-v1"
PHASES = ("beginner", "adventurer", "veteran", "endgame")
ROLLOUTS = ("first-six", "P1", "P2", "P3")
FIRST_SIX = ("01", "02", "06", "09", "13", "21")
CLASSIFICATIONS = (
    "client_defect",
    "intended_difference",
    "harness_issue",
    "unresolved",
)
MEASURED_EVALUATED = frozenset({"passed", "failed"})
MEASURED_OK = frozenset({"passed"})
VISUAL_RESOLVED = frozenset({"passed", "accepted", "reviewed", "resolved"})
UNKNOWN_STATUSES = frozenset({"unknown", "unavailable", "missing"})


def _trigger(id_, description):
    return {"id": id_, "description": description}


def _measured(id_, description):
    return {"id": id_, "description": description, "required": True}


def _visual(id_, description):
    return {
        "id": id_,
        "description": description,
        "automated": False,
        "review_required": True,
    }


def _variant(name, description, *, triggers=None, measured=None, visual=None):
    out = {"name": name, "description": description}
    if triggers is not None:
        out["required_triggers"] = list(triggers)
    if measured is not None:
        out["measured_checks"] = list(measured)
    if visual is not None:
        out["visual_checks"] = list(visual)
    return out


def _scenario(
    id_,
    *,
    phase,
    rollout,
    title,
    situation,
    decisive_check,
    variants,
    selector,
    setup_conditions,
    actors,
    triggers,
    measured,
    visual,
    dependencies,
    extensions,
    first_six_order=None,
):
    return {
        "id": id_,
        "phase": phase,
        "rollout": rollout,
        "first_six_order": first_six_order,
        "title": title,
        "situation": situation,
        "decisive_check": decisive_check,
        "variants": list(variants),
        "setup": {
            "selector": selector,
            "revision": 1,
            "conditions": list(setup_conditions),
        },
        "actors": [
            {"role": role, "entity": entity} for role, entity in actors
        ],
        "expected_triggers": [
            _trigger(trigger_id, description)
            for trigger_id, description in triggers
        ],
        "measured_checks": [
            _measured(check_id, description)
            for check_id, description in measured
        ],
        "visual_checks": [
            _visual(check_id, description)
            for check_id, description in visual
        ],
        "dependencies": list(dependencies),
        "extensions": list(extensions),
    }


_P0 = ("setup-selector", "comparable-observations", "visual-checkpoints")


SCENARIOS = [
    _scenario(
        "01",
        phase="beginner",
        rollout="first-six",
        first_six_order=1,
        title="Two identical sheep",
        situation=(
            "Two visually identical mobiles stand a tile apart and cross paths "
            "while a health bar is open on the first."
        ),
        decisive_check=(
            "The original bar still targets the first sheep. Clicking the other "
            "sheep returns a different serial."
        ),
        variants=[
            _variant(
                "crossing",
                "Drag a bar from the first sheep before they cross, then target "
                "its bar and click the other sheep in the world.",
            )
        ],
        selector="01-two-identical-sheep",
        setup_conditions=[
            "Two visually identical sheep mobiles a tile apart; only sheep-a "
            "takes scripted damage after the crossing.",
            "Recorded player has normal permissions and clear sight of both sheep.",
        ],
        actors=[
            ("player", "player"),
            ("sheep-a", "mobile.sheep"),
            ("sheep-b", "mobile.sheep"),
            ("bar-sheep-a", "ui.health_bar"),
        ],
        triggers=[
            ("bar_drag_created", "Health bar opened from sheep-a before crossing"),
            ("crossing_completed", "The two sheep swap positions across each other"),
            ("bar_selected", "Original bar targeted after the crossing"),
            ("sheep_b_world_clicked", "Other sheep targeted in the world"),
        ],
        measured=[
            (
                "health_bar_count",
                "One health bar exists and remains associated with the original animal.",
            ),
            (
                "bar_target_serial",
                "Selecting the original bar targets sheep-a and never sheep-b.",
            ),
            (
                "world_target_serial",
                "Clicking the other sheep in the world returns the distinct sheep-b serial in order.",
            ),
        ],
        visual=[
            (
                "bar_stays_with_original",
                "The bar stays visually attached to the original animal after crossing.",
            ),
            (
                "damage_updates_original_only",
                "Scripted damage appears only on the original sheep's bar.",
            ),
        ],
        dependencies=[
            *_P0,
            "mobile-identity-body-hue-health",
            "health-bar-role-mapping",
        ],
        extensions=[
            "Map non-player mobile serials to roles (sheep-a, sheep-b) and observe "
            "remote body, hue, health and damage on the original mobile.",
            "Track which serial each health bar targets before and after crossing.",
        ],
    ),
    _scenario(
        "02",
        phase="beginner",
        rollout="first-six",
        first_six_order=2,
        title="The full backpack",
        situation=(
            "A bag at its item limit, a second empty bag and an unstackable item "
            "exercise a rejected drop followed by a successful retry."
        ),
        decisive_check=(
            "A rejected drop restores the item. A second drop into an empty bag "
            "leaves exactly one copy under the correct parent."
        ),
        variants=[
            _variant(
                "full-bag-rejected",
                "Drop the unstackable item into the full bag and wait for rejection.",
                triggers=[
                    "pickup_item",
                    "drop_into_full_bag",
                    "rejection_received",
                ],
                measured=[
                    "pickup_drop_order",
                    "rejected_drop_restores_parent",
                    "held_flag_clears",
                ],
                visual=["exactly_one_copy_no_ghost"],
            ),
            _variant(
                "empty-bag-success",
                "Retry the drop into the empty bag and verify the resulting parent.",
                triggers=[
                    "pickup_item",
                    "drop_into_empty_bag",
                    "drop_accepted",
                ],
                measured=[
                    "second_pickup_succeeds",
                    "item_parent_correct",
                    "held_flag_clears",
                ],
                visual=["exactly_one_copy_no_ghost"],
            ),
        ],
        selector="02-full-backpack",
        setup_conditions=[
            "bag-full is at its item limit; bag-empty is empty and both are in the player's pack.",
            "item is unstackable, carried by the player and visible in the backpack.",
        ],
        actors=[
            ("player", "player"),
            ("bag-full", "container.bag"),
            ("bag-empty", "container.bag"),
            ("item", "item.unstackable"),
        ],
        triggers=[
            ("pickup_item", "Player picks up the unstackable item"),
            ("drop_into_full_bag", "Player attempts to drop the item into the full bag"),
            ("rejection_received", "Server rejects the drop with a suitable reply"),
            ("drop_into_empty_bag", "Player retries the drop into the empty bag"),
            ("drop_accepted", "Server accepts the drop into the empty bag"),
        ],
        measured=[
            ("pickup_drop_order", "Pickup, rejected drop, retry pickup and drop occur in order."),
            ("rejected_drop_restores_parent", "The rejected item is restored under its original parent."),
            ("held_flag_clears", "The held-item flag clears after rejection and after success."),
            ("second_pickup_succeeds", "The second pickup succeeds after rejection."),
            ("item_parent_correct", "After the accepted drop the item's parent is bag-empty."),
        ],
        visual=[
            (
                "exactly_one_copy_no_ghost",
                "Exactly one item copy is visible under the cursor/container with no ghost.",
            )
        ],
        dependencies=[
            *_P0,
            "container-parent-tracking",
            "held-item-and-drop-replies",
        ],
        extensions=[
            "Check the item's parent after each drop attempt (Extend).",
            "Observe item serials and parent changes after rejection and success.",
        ],
    ),
    _scenario(
        "03",
        phase="beginner",
        rollout="P1",
        title="The wrong side of the door",
        situation=(
            "A door across a diagonal route blocks the player from a usable object "
            "just beyond it; open the door, move through and use the object."
        ),
        decisive_check=(
            "Position and facing recover and one use goes to the object. The open "
            "door's old footprint stops intercepting clicks."
        ),
        variants=[
            _variant(
                "diagonal-door",
                "Try the blocked diagonal route, open the door, move through and "
                "use the object beyond it.",
            )
        ],
        selector="03-wrong-side-door",
        setup_conditions=[
            "A closed door sits across a diagonal route with a usable object just beyond it.",
            "Player starts on the near side with normal permissions and clear view.",
        ],
        actors=[
            ("player", "player"),
            ("door", "item.door"),
            ("object", "item.usable"),
        ],
        triggers=[
            ("diagonal_route_attempted", "Player tries to walk the blocked diagonal route"),
            ("door_opened", "Player opens the door"),
            ("moved_through_door", "Player moves through the open doorway"),
            ("object_used", "Player single-clicks/uses the object beyond the door"),
        ],
        measured=[
            ("position_facing_recover", "Position and facing recover after the blocked route."),
            ("single_object_use", "Exactly one use action targets the object."),
            ("door_use_serial", "The door and object serials match their roles."),
        ],
        visual=[
            (
                "open_door_footprint_no_intercept",
                "The open door's old footprint no longer intercepts clicks.",
            )
        ],
        dependencies=[
            *_P0,
            "object-deletion",
            "click-ownership",
        ],
        extensions=[
            "Track door open/closed state and click ownership of the vacated footprint.",
        ],
    ),
    _scenario(
        "04",
        phase="beginner",
        rollout="P1",
        title="Dress in a hurry",
        situation=(
            "A sword and shield are equipped while a two-handed weapon sits in the "
            "pack; try to equip it, resolve the reference conflict and restore gear."
        ),
        decisive_check=(
            "Equip actions and item serials agree through the conflict. Equipment "
            "layers and displaced items match and paperdoll and world agree even "
            "after rejection."
        ),
        variants=[
            _variant(
                "equip-conflict",
                "Attempt the two-handed weapon, follow the reference conflict "
                "outcome and restore the original sword and shield.",
            )
        ],
        selector="04-dress-in-a-hurry",
        setup_conditions=[
            "Sword and shield are equipped; a two-handed weapon is in the backpack.",
            "Player has normal permissions and a visible paperdoll.",
        ],
        actors=[
            ("player", "player"),
            ("sword", "item.weapon"),
            ("shield", "item.shield"),
            ("two-handed-weapon", "item.weapon_two_handed"),
            ("paperdoll", "ui.paperdoll"),
        ],
        triggers=[
            ("two_handed_equip_attempted", "Player attempts to equip the two-handed weapon"),
            ("conflict_reported", "Reference client/server reports the equip conflict"),
            ("gear_restored", "Player restores the original sword and shield"),
        ],
        measured=[
            ("equip_action_order", "Equip and restore actions occur in the reference order."),
            ("item_equipped_serials", "Equipped item serials match sword/shield roles."),
            ("equipment_layers", "Equipment layers match after the conflict and restore."),
            ("displaced_items", "Any displaced item returns to the correct parent."),
        ],
        visual=[
            (
                "paperdoll_world_agree",
                "Paperdoll and world appearance agree after the rejection and restore.",
            )
        ],
        dependencies=[
            *_P0,
            "equipment-layer-observations",
            "status-flags",
        ],
        extensions=[
            "Compare equipment layers and displaced item parents (Extend).",
            "Observe paperdoll equipment slot state and world graphic together.",
        ],
    ),
    _scenario(
        "05",
        phase="beginner",
        rollout="P1",
        title="One coin short",
        situation=(
            "A provisioner with fixed stock sells a basket the player cannot quite "
            "afford; submit the basket, reduce it by one item and retry."
        ),
        decisive_check=(
            "The rejection is readable, quantities remain usable and the successful "
            "purchase updates gold and inventory exactly once; vendor replies, gold "
            "and inventory totals match."
        ),
        variants=[
            _variant(
                "insufficient-funds-reject",
                "Submit the full basket with one gold short and observe the rejection.",
                triggers=[
                    "vendor_opened",
                    "purchase_submitted",
                    "insufficient_funds_reply",
                ],
                measured=[
                    "vendor_replies",
                    "gold_total",
                    "inventory_totals",
                ],
                visual=["rejection_readable_and_quantities_usable"],
            ),
            _variant(
                "reduced-basket-purchase",
                "Reduce the basket by one item and complete the purchase once.",
                triggers=[
                    "vendor_opened",
                    "basket_reduced",
                    "purchase_accepted",
                ],
                measured=[
                    "vendor_replies",
                    "gold_and_inventory_delta",
                    "purchase_reply",
                ],
                visual=["purchase_updates_once"],
            ),
        ],
        selector="05-one-coin-short",
        setup_conditions=[
            "Provisioner with fixed stock is open; player has one gold less than the full basket costs.",
            "Basket contains at least two distinct items so one can be removed.",
        ],
        actors=[
            ("player", "player"),
            ("vendor", "mobile.vendor"),
            ("item-a", "item.provisioner_stock"),
            ("item-b", "item.provisioner_stock"),
            ("vendor-gump", "ui.vendor_gump"),
        ],
        triggers=[
            ("vendor_opened", "Vendor purchase gump opened"),
            ("purchase_submitted", "Full basket submitted"),
            ("insufficient_funds_reply", "Server rejects the purchase for insufficient funds"),
            ("basket_reduced", "Player reduces the basket by one item"),
            ("purchase_accepted", "Reduced basket purchase is accepted"),
        ],
        measured=[
            ("vendor_replies", "Vendor reply sequence matches ClassicUO."),
            ("gold_total", "Player gold total matches after rejection."),
            ("inventory_totals", "Player inventory totals match after rejection."),
            ("gold_and_inventory_delta", "Gold decreases and inventory increases exactly once."),
            ("purchase_reply", "Successful purchase reply matches once."),
        ],
        visual=[
            (
                "rejection_readable_and_quantities_usable",
                "Rejection is readable and quantities remain usable after rejection.",
            ),
            (
                "purchase_updates_once",
                "Successful purchase updates inventory/gold display exactly once.",
            ),
        ],
        dependencies=[
            *_P0,
            "vendor-and-crafting-replies",
            "gold-inventory-observations",
        ],
        extensions=[
            "Compare vendor replies, gold and inventory totals (Extend).",
            "Track gump quantity fields and reply text/button state.",
        ],
    ),
    _scenario(
        "06",
        phase="beginner",
        rollout="first-six",
        first_six_order=3,
        title="Last bandage",
        situation=(
            "An injured player with one bandage and their own bar open through "
            "recorded input double-clicks the bandage, targets the bar and waits "
            "for the delayed heal."
        ),
        decisive_check=(
            "One use and one target reply consume the final bandage. The visible "
            "fill follows the delayed HP update."
        ),
        variants=[
            _variant(
                "last-bandage",
                "Double-click the only bandage, target the player's own open bar "
                "and wait for the heal.",
            )
        ],
        selector="06-last-bandage",
        setup_conditions=[
            "Player starts injured, carrying exactly one bandage.",
            "Player's own health bar is opened through recorded input before the bandage use.",
        ],
        actors=[
            ("player", "player"),
            ("bandage", "item.bandage"),
            ("bar-player", "ui.health_bar"),
        ],
        triggers=[
            ("bandage_double_clicked", "Player double-clicks the bandage"),
            ("player_bar_targeted", "Player targets their own health bar"),
            ("target_cursor_cleared", "Target cursor clears after the target reply"),
            ("heal_applied", "Delayed healing changes player HP"),
        ],
        measured=[
            ("one_use_one_target_reply", "Exactly one bandage use and one player target reply occur."),
            ("bandage_consumed", "The final bandage is consumed from the pack."),
            ("target_cursor_clears", "Target cursor clears after targeting."),
            ("hp_changes_delayed", "HP updates after the expected delayed bandage check."),
        ],
        visual=[
            ("bandage_disappears", "The last bandage disappears from the pack."),
            (
                "bar_fills_without_reopen",
                "The existing bar fills following the delayed HP update without reopening.",
            ),
        ],
        dependencies=[
            *_P0,
            "delayed-hp-and-bar-fill-checkpoint",
            "status-flags",
        ],
        extensions=[
            "Trigger a visual checkpoint on the intermediate/delayed bar fill.",
            "Observe bandage item removal, target reply, HP and bar fill order.",
        ],
    ),
    _scenario(
        "07",
        phase="adventurer",
        rollout="P1",
        title="The disappearing target",
        situation=(
            "A helper removes a creature just after a spell requests a target, with "
            "another creature behind it; click the vacated pixel then cancel."
        ),
        decisive_check=(
            "Compare the actual recipient or cancellation against ClassicUO. Never "
            "reuse a removed serial; highlight and cursor clear together."
        ),
        variants=[
            _variant(
                "vacated-pixel-cancel",
                "Click the removed creature's vacated pixel, then cancel any remaining "
                "cursor with Escape.",
            )
        ],
        selector="07-disappearing-target",
        setup_conditions=[
            "Target creature target-a is removed by a helper immediately after a spell target request.",
            "Second creature target-b stands behind the vacated pixel.",
        ],
        actors=[
            ("player", "player"),
            ("target-a", "mobile.creature"),
            ("target-b", "mobile.creature"),
            ("helper", "helper"),
        ],
        triggers=[
            ("spell_target_requested", "Spell targeting cursor is requested"),
            ("target_a_removed", "Helper removes target-a just after the request"),
            ("vacated_pixel_clicked", "Player clicks the vacated pixel"),
            ("escape_cancelled", "Player presses Escape and any remaining cursor cancels"),
        ],
        measured=[
            ("actual_recipient_or_cancel", "Actual recipient/cancellation matches ClassicUO."),
            ("removed_serial_not_reused", "No later action reuses target-a's removed serial."),
        ],
        visual=[
            (
                "highlight_cursor_clear_together",
                "Target highlight and cursor clear together when the target disappears.",
            )
        ],
        dependencies=[
            *_P0,
            "object-deletion",
            "click-ownership",
            "target-highlight-observations",
        ],
        extensions=[
            "Observe object deletion and click ownership at the vacated pixel.",
            "Capture target highlight and cursor state at the removal checkpoint.",
        ],
    ),
    _scenario(
        "08",
        phase="adventurer",
        rollout="P1",
        title="Poison at half health",
        situation=(
            "A controlled poison tick, cure and delayed heal are separated by a "
            "second while the player bar stays open."
        ),
        decisive_check=(
            "Compare HP progression through poison, cure and delayed heal; the bar "
            "appearance switches at cure time independently of the heal."
        ),
        variants=[
            _variant(
                "poison-cure-heal",
                "Keep the player bar open, tick poison at half health, cure and "
                "observe the delayed heal.",
            )
        ],
        selector="08-poison-at-half-health",
        setup_conditions=[
            "Player is poisoned at half health; a controlled poison tick, cure and delayed heal are staged one second apart.",
            "Player health bar is open throughout the observation.",
        ],
        actors=[
            ("player", "player"),
            ("bar-player", "ui.health_bar"),
            ("helper", "helper"),
        ],
        triggers=[
            ("poison_tick", "Controlled poison damage tick occurs"),
            ("cure_used", "Cure is applied"),
            ("heal_applied", "Delayed heal is applied"),
        ],
        measured=[
            ("hp_progression", "HP progression over tick, cure and heal matches ClassicUO."),
        ],
        visual=[
            (
                "bar_switches_at_cure_not_heal",
                "Bar appearance switches at cure time, independently of the heal.",
            )
        ],
        dependencies=[
            *_P0,
            "status-flags",
            "poison-buff-lifetime",
        ],
        extensions=[
            "Observe poison flags and buff lifetime (Extend).",
            "Add intermediate visual checkpoints at tick, cure and heal boundaries.",
        ],
    ),
    _scenario(
        "09",
        phase="adventurer",
        rollout="first-six",
        first_six_order=4,
        title="Rubber-band at the bridge",
        situation=(
            "On a narrow crossing the shard rejects one movement request during a "
            "turn while the player holds right mouse to move, then stops."
        ),
        decisive_check=(
            "The scripted rejection occurs. Position, facing and subsequent walk "
            "requests recover without a second camera jump."
        ),
        variants=[
            _variant(
                "movement-correction",
                "Hold right mouse to move across the bridge, turn into the scripted "
                "rejection, change direction on correction and stop.",
            )
        ],
        selector="09-rubber-band-bridge",
        setup_conditions=[
            "Player is staged on a narrow bridge crossing with clear terrain on both sides.",
            "Server rejects exactly one movement request during a turn and records that trigger.",
        ],
        actors=[
            ("player", "player"),
            ("bridge", "terrain.bridge"),
        ],
        triggers=[
            ("movement_requested", "Player holds right mouse to request continuous movement"),
            ("scripted_rejection", "Server rejects one movement request during a turn"),
            ("direction_changed", "Player changes direction in response to the correction"),
            ("movement_stopped", "Player stops moving"),
        ],
        measured=[
            ("walk_order", "Walk request order and rejected request match ClassicUO."),
            ("facing_recovery", "Facing recovers after the scripted rejection."),
            ("final_tile", "Final tile matches the reference."),
            ("recovery_walk_requests", "Subsequent walk requests resume without looping."),
        ],
        visual=[
            (
                "single_camera_follow_no_second_snap",
                "Camera follows the corrected player without a second snap.",
            ),
            ("no_walk_in_place", "Player does not continue walking in place after stopping."),
        ],
        dependencies=[
            *_P0,
            "server-rejection-trigger",
            "camera-follow-checkpoints",
        ],
        extensions=[
            "Record the scripted movement rejection as an observable trigger.",
            "Add camera-position checkpoints around the correction to detect a second snap.",
        ],
    ),
    _scenario(
        "10",
        phase="adventurer",
        rollout="P1",
        title="Loot before the corpse disappears",
        situation=(
            "A nearly expired corpse contains two items; loot the first, pick up the "
            "second just before decay and attempt a drop."
        ),
        decisive_check=(
            "Held state and action order match. Track deletion, final item ownership "
            "and closed container; no orphaned loot window remains."
        ),
        variants=[
            _variant(
                "corpse-decay-loot",
                "Loot the first item, pick up the second immediately before corpse "
                "decay and attempt a drop.",
            )
        ],
        selector="10-corpse-decay-loot",
        setup_conditions=[
            "A corpse containing two items is staged near decay expiration.",
            "Player is adjacent with the corpse container open.",
        ],
        actors=[
            ("player", "player"),
            ("corpse", "container.corpse"),
            ("item-a", "item.loot"),
            ("item-b", "item.loot"),
        ],
        triggers=[
            ("first_item_looted", "First corpse item is looted"),
            ("corpse_near_decay", "Corpse enters the final decay window"),
            ("second_item_picked_up", "Second item is picked up just before decay"),
            ("corpse_deleted", "Corpse is deleted by decay"),
            ("drop_attempted", "Player attempts to drop the held second item"),
        ],
        measured=[
            ("held_state_and_action_order", "Held-item state and ordered actions match ClassicUO."),
            ("item_ownership_after_decay", "Final ownership/parent of each item matches."),
            ("container_closed", "The corpse container closes when deleted."),
        ],
        visual=[
            ("no_orphaned_loot_window", "No orphaned loot window remains after decay."),
        ],
        dependencies=[
            *_P0,
            "object-deletion",
            "item-ownership",
            "click-ownership",
        ],
        extensions=[
            "Track corpse deletion, final item ownership and closed container (Extend).",
            "Observe container/window close state when the corpse serial disappears.",
        ],
    ),
    _scenario(
        "11",
        phase="adventurer",
        rollout="P1",
        title="The house that eats clicks",
        situation=(
            "A chest sits under a roof and an exterior sign lies along the same "
            "sight line; use the chest inside, leave and use the sign outside."
        ),
        decisive_check=(
            "Compare serials for both uses. Roof visibility, clipping and click "
            "ownership change together."
        ),
        variants=[
            _variant(
                "roof-click-ownership",
                "Enter the house, use the chest under the roof, leave and use the "
                "exterior sign from outside.",
            )
        ],
        selector="11-house-eats-clicks",
        setup_conditions=[
            "Chest is under a roof and an exterior sign is aligned on the same sight line.",
            "Player starts outside with clear approach to door, chest and sign.",
        ],
        actors=[
            ("player", "player"),
            ("chest", "container.chest"),
            ("sign", "item.sign"),
            ("roof", "terrain.roof"),
        ],
        triggers=[
            ("entered_house", "Player enters the house"),
            ("chest_used", "Player uses the chest under the roof"),
            ("left_house", "Player leaves the house"),
            ("sign_used", "Player uses the exterior sign from outside"),
        ],
        measured=[
            ("chest_use_serial", "Chest use targets the chest serial."),
            ("sign_use_serial", "Sign use targets the sign serial."),
        ],
        visual=[
            (
                "roof_clipping_and_click_ownership",
                "Roof visibility, clipping and click ownership change together.",
            )
        ],
        dependencies=[
            *_P0,
            "click-ownership",
            "roof-clipping-state",
        ],
        extensions=[
            "Observe roof visibility/clipping state alongside click ownership.",
            "Add checkpoints at house entry/exit for roof rendering changes.",
        ],
    ),
    _scenario(
        "12",
        phase="adventurer",
        rollout="P1",
        title="Craft with the last ingot",
        situation=(
            "A crafting tool and exactly enough resources for one guaranteed success: "
            "craft once, choose repeat and close the resulting failure message."
        ),
        decisive_check=(
            "Gump updates in place and the failure is visible. Compare gump button "
            "replies, tool uses and resource deltas."
        ),
        variants=[
            _variant(
                "craft-repeat-failure",
                "Craft one guaranteed item, select the repeat action and close the "
                "resulting failure message.",
            )
        ],
        selector="12-craft-last-ingot",
        setup_conditions=[
            "Player has a crafting tool and exactly enough resources for one guaranteed success.",
            "Crafting gump is open with the repeat option visible.",
        ],
        actors=[
            ("player", "player"),
            ("tool", "item.crafting_tool"),
            ("ingot", "item.resource"),
            ("gump", "ui.crafting_gump"),
        ],
        triggers=[
            ("craft_button_pressed", "Player submits the craft action"),
            ("craft_succeeded", "First craft succeeds and consumes resources"),
            ("repeat_button_pressed", "Player selects the repeat action"),
            ("failure_message_shown", "Failure message is displayed for the repeat"),
            ("message_closed", "Player closes the resulting message"),
        ],
        measured=[
            ("gump_button_replies", "Gump button reply sequence matches ClassicUO."),
            ("tool_uses", "Crafting tool use count matches."),
            ("resource_deltas", "Resource deltas match after success and failed repeat."),
        ],
        visual=[
            (
                "gump_updates_in_place_failure_visible",
                "Gump updates in place and the failure is visible.",
            )
        ],
        dependencies=[
            *_P0,
            "vendor-and-crafting-replies",
            "gump-button-replies",
            "resource-deltas",
        ],
        extensions=[
            "Compare gump button replies, tool uses and resource deltas (Extend).",
            "Observe crafting gump content/state across the repeat action.",
        ],
    ),
    _scenario(
        "13",
        phase="veteran",
        rollout="first-six",
        first_six_order=5,
        title="Die with a spell on the cursor",
        situation=(
            "A spell target cursor is armed and a scripted attacker deals lethal "
            "damage beside a healer; try the pending target, accept resurrection "
            "and reopen the paperdoll."
        ),
        decisive_check=(
            "Death clears stale targeting. Resurrection restores the expected body, "
            "health and paperdoll."
        ),
        variants=[
            _variant(
                "lethal-then-resurrect",
                "Arm a target cursor, take lethal scripted damage, try the pending "
                "target, accept resurrection and reopen the paperdoll.",
            )
        ],
        selector="13-die-with-cursor",
        setup_conditions=[
            "Player has a spell target cursor armed with normal permissions.",
            "Scripted attacker can deal lethal damage beside a healer who offers resurrection.",
        ],
        actors=[
            ("player", "player"),
            ("attacker", "helper"),
            ("healer", "helper"),
            ("paperdoll", "ui.paperdoll"),
        ],
        triggers=[
            ("cursor_armed", "Spell target cursor is armed"),
            ("lethal_damage", "Scripted attacker deals lethal damage"),
            ("death_state_entered", "Player enters ghost/death state"),
            ("pending_target_attempted", "Player tries the pending spell target"),
            ("resurrection_offered", "Healer offers resurrection"),
            ("resurrection_accepted", "Player accepts resurrection"),
            ("paperdoll_reopened", "Player reopens the paperdoll"),
        ],
        measured=[
            ("hp_after_death", "Player HP reaches zero on death."),
            ("cursor_state_cleared", "Death clears the spell target cursor."),
            ("no_stale_target_reply", "No stale target reply is sent after death."),
            ("health_restored", "Resurrection restores the expected health."),
            ("body_graphic_restored", "Resurrection restores the expected body graphic."),
            ("death_flag", "Death flag mirrors ClassicUO on death and resurrection."),
            ("resurrection_gump_reply", "Resurrection gump reply matches ClassicUO."),
        ],
        visual=[
            ("ghost_palette_death_view", "Ghost palette and death view match."),
            ("restored_paperdoll", "Restored paperdoll matches after resurrection."),
        ],
        dependencies=[
            *_P0,
            "scripted-attacker-healer",
            "death-flag-and-resurrection-gump",
            "status-flags",
        ],
        extensions=[
            "Observe the death flag and resurrection gump reply (Extend).",
            "Add visual checkpoints at death transition and paperdoll reopen.",
        ],
    ),
    _scenario(
        "14",
        phase="veteran",
        rollout="P2",
        title="Recall across facets",
        situation=(
            "A charged runebook with a valid cross-facet destination and distinctive "
            "scenery at both ends is used with backpack and a mobile bar open."
        ),
        decisive_check=(
            "Map, position and destination serial match. Old terrain and mobiles "
            "disappear and window survival matches ClassicUO."
        ),
        variants=[
            _variant(
                "cross-facet-recall",
                "Recall with backpack and mobile bar open, then use an object at "
                "the destination facet.",
            )
        ],
        selector="14-recall-across-facets",
        setup_conditions=[
            "Charged runebook has a valid cross-facet destination with distinctive scenery at both ends.",
            "Player has backpack and a mobile health bar open before recall.",
        ],
        actors=[
            ("player", "player"),
            ("runebook", "item.runebook"),
            ("backpack", "container.backpack"),
            ("mobile-bar", "ui.health_bar"),
            ("destination-object", "item.object"),
        ],
        triggers=[
            ("recall_cast", "Player casts recall from the runebook"),
            ("destination_selected", "Cross-facet destination is selected"),
            ("facet_transition", "Client receives the facet/map transition"),
            ("destination_object_used", "Player uses an object at the destination"),
        ],
        measured=[
            ("map_and_position", "Map and position match after recall."),
            ("destination_serial", "Destination object/entity serial matches."),
            ("destination_use_serial", "Use action at the destination targets the expected serial."),
        ],
        visual=[
            ("old_terrain_mobiles_disappear", "Old terrain and mobiles disappear."),
            ("open_windows_survival_match", "Surviving windows match ClassicUO."),
        ],
        dependencies=[
            *_P0,
            "facet-transitions",
            "window-survival-observations",
        ],
        extensions=[
            "Observe facet transitions and which open gumps/bars/windows survive.",
        ],
    ),
    _scenario(
        "15",
        phase="veteran",
        rollout="P2",
        title="Pet or look-alike?",
        situation=(
            "A bonded pet beside an identical wild creature is wounded by a helper; "
            "open the pet's bar, issue a context-menu command and bandage the pet "
            "while both creatures move."
        ),
        decisive_check=(
            "Target identities and bar count match; no swapped nameplates or bars. "
            "Pet ownership, context menu replies and remote health match."
        ),
        variants=[
            _variant(
                "pet-and-lookalike",
                "Open the pet bar, issue a context command and bandage the pet "
                "while both look-alikes move.",
            )
        ],
        selector="15-pet-lookalike",
        setup_conditions=[
            "Bonded pet and an identical wild creature stand together; helper wounds the pet.",
            "Player has a bandage and can open the pet's health bar and context menu.",
        ],
        actors=[
            ("player", "player"),
            ("pet", "mobile.pet.bonded"),
            ("wild", "mobile.creature.wild"),
            ("helper", "helper"),
            ("bar-pet", "ui.health_bar"),
            ("bandage", "item.bandage"),
        ],
        triggers=[
            ("pet_bar_opened", "Pet health bar opened"),
            ("pet_wounded", "Helper wounds the bonded pet"),
            ("context_command_issued", "Pet context-menu command issued"),
            ("bandage_used_on_pet", "Bandage used on the pet"),
            ("mobiles_moved", "Both look-alike creatures move"),
        ],
        measured=[
            ("target_identities", "Target serials map to pet/wild roles without swaps."),
            ("bar_count", "Health bar count and pet bar identity match."),
            ("pet_ownership", "Pet ownership matches ClassicUO."),
            ("context_menu_replies", "Pet context menu replies match."),
            ("remote_health", "Remote pet health matches throughout."),
        ],
        visual=[
            ("no_swapped_nameplates_or_bars", "No swapped nameplates or bars appear."),
        ],
        dependencies=[
            *_P0,
            "scripted-second-actor",
            "relative-positions",
            "pet-ownership-context-menu",
            "remote-health",
        ],
        extensions=[
            "Observe pet ownership, context menu replies and remote health (Extend).",
            "Track nameplate/bar ownership while both creatures move.",
        ],
    ),
    _scenario(
        "16",
        phase="veteran",
        rollout="P2",
        title="Field spell on a staircase",
        situation=(
            "A raised landing has a spell field across its edge; aim at the upper "
            "tile, move alongside it, dispel a segment and try crossing."
        ),
        decisive_check=(
            "Target coordinates, graphic, Z and movement match. Field depth "
            "against stairs and actors and removal of the correct segment match."
        ),
        variants=[
            _variant(
                "staircase-field",
                "Aim the field at the upper tile, move alongside, dispel one "
                "segment and attempt to cross.",
            )
        ],
        selector="16-field-staircase",
        setup_conditions=[
            "Raised landing has a spell field across its edge on a staircase.",
            "Upper aim tile, adjacent movement tile and segment to dispel are known.",
        ],
        actors=[
            ("player", "player"),
            ("field", "effect.spell_field"),
            ("landing", "terrain.stairs"),
        ],
        triggers=[
            ("field_cast_upper_tile", "Field spell is aimed at the upper tile"),
            ("field_segment_dispelled", "Player dispels one field segment"),
            ("crossing_attempted", "Player attempts to cross the field edge"),
        ],
        measured=[
            ("target_coordinates", "Field target coordinates match."),
            ("field_graphic", "Field visual/graphic ID matches."),
            ("field_z", "Field Z placement matches relative to stairs."),
            ("movement", "Movement across the edge matches ClassicUO."),
        ],
        visual=[
            ("field_depth_and_segment_removal", "Field depth and correct segment removal match."),
        ],
        dependencies=[
            *_P0,
            "relative-positions",
            "z-and-field-observations",
        ],
        extensions=[
            "Observe field segment coordinates, graphic and Z; compare relative depth to stairs and actors.",
        ],
    ),
    _scenario(
        "17",
        phase="veteran",
        rollout="P2",
        title="Boat in motion",
        situation=(
            "A player on a boat beside a pier with cargo on deck stands still while "
            "a helper steers and turns it, then walks one tile and uses the cargo."
        ),
        decisive_check=(
            "Position and use serial match. Cargo, hull and player move together "
            "without sliding or duplicate sprites; compare deck-relative offsets."
        ),
        variants=[
            _variant(
                "boat-turn-cargo",
                "Stand through the turn, walk one tile on the deck and use the cargo.",
            )
        ],
        selector="17-boat-in-motion",
        setup_conditions=[
            "Player is on a boat beside a pier with cargo on deck.",
            "Helper is staged to steer and turn the boat during the recording.",
        ],
        actors=[
            ("player", "player"),
            ("boat", "mobile.boat"),
            ("cargo", "item.cargo"),
            ("helper", "helper"),
            ("pier", "terrain.pier"),
        ],
        triggers=[
            ("boat_started_moving", "Helper starts moving the boat"),
            ("boat_turned", "Helper turns the boat"),
            ("player_walked_on_deck", "Player walks one tile on the deck"),
            ("cargo_used", "Player uses the deck cargo"),
        ],
        measured=[
            ("position", "Player position matches through the turn and step."),
            ("use_serial", "Cargo use targets the expected item serial."),
            ("deck_relative_offsets", "Cargo/hull/player deck-relative offsets match."),
        ],
        visual=[
            ("cargo_hull_player_move_together", "Cargo, hull and player move together without slides or duplicates."),
        ],
        dependencies=[
            *_P0,
            "scripted-second-actor",
            "relative-positions",
            "deck-relative-offsets",
        ],
        extensions=[
            "Compare deck-relative offsets for cargo, hull and player (Extend).",
            "Add visual checkpoints during the turn and one-tile walk.",
        ],
    ),
    _scenario(
        "18",
        phase="veteran",
        rollout="P2",
        title="The last-second trade",
        situation=(
            "A second local actor offers an item and changes the offer after the "
            "player accepts; observe the acceptance state, then approve the final offer."
        ),
        decisive_check=(
            "Acceptance resets when the reference resets it. Trade revisions, "
            "acceptance flags and final ownership match."
        ),
        variants=[
            _variant(
                "offer-reset",
                "Accept the first offer, observe the reset when the offer changes "
                "and approve the final offer.",
            )
        ],
        selector="18-last-second-trade",
        setup_conditions=[
            "Second local actor offers an item and can revise the offer after player acceptance.",
            "Only the recorded player's client is captured.",
        ],
        actors=[
            ("player", "player"),
            ("trader", "helper"),
            ("offered-item", "item.trade"),
            ("trade-window", "ui.trade_gump"),
        ],
        triggers=[
            ("trade_opened", "Trade window opened between player and trader"),
            ("first_offer_made", "Trader puts the initial offer"),
            ("player_accepted", "Player accepts the initial offer"),
            ("offer_changed", "Trader changes the offer"),
            ("final_offer_accepted", "Player approves the final offer"),
            ("trade_completed", "Trade completes"),
        ],
        measured=[
            ("trade_revisions", "Trade revision numbers match ClassicUO."),
            ("acceptance_flags", "Acceptance flags reset and re-accept in order."),
            ("final_ownership", "Final item ownership matches."),
        ],
        visual=[
            ("acceptance_reset_matches_reference", "Acceptance checkbox/state resets when ClassicUO resets it."),
        ],
        dependencies=[
            *_P0,
            "scripted-second-actor",
            "trade-revisions",
        ],
        extensions=[
            "Compare trade revisions, acceptance flags and final ownership (Extend).",
            "Add a visual checkpoint at the offer change/reset.",
        ],
    ),
    _scenario(
        "19",
        phase="endgame",
        rollout="P3",
        title="A champion wave breaks",
        situation=(
            "A Vermin Horde spawn is staged one kill before a wave transition with "
            "one old enemy alive and visible; finish the trigger enemy and select "
            "a new arrival through the crowd."
        ),
        decisive_check=(
            "Compare the target serial. Count creates, deletes and persistent "
            "entities by serial; check for disappearing survivors, corpse layering "
            "and stuck animations."
        ),
        variants=[
            _variant(
                "wave-transition",
                "Kill the triggering enemy and select a new arrival through the "
                "crowd while one old enemy remains alive.",
            )
        ],
        selector="19-champion-wave",
        setup_conditions=[
            "Vermin Horde champion spawn is staged one kill before a wave transition.",
            "One old enemy remains alive and visible; a new wave arrival spawns through the crowd.",
        ],
        actors=[
            ("player", "player"),
            ("old-enemy", "mobile.champion_spawn"),
            ("trigger-enemy", "mobile.champion_spawn"),
            ("new-arrival", "mobile.champion_spawn"),
        ],
        triggers=[
            ("wave_trigger_killed", "Triggering enemy is killed"),
            ("wave_transition_fired", "Champion spawn advances to the next wave"),
            ("old_enemy_alive_observed", "Surviving old enemy remains visible"),
            ("new_arrival_selected", "Player selects a new arrival through the crowd"),
        ],
        measured=[
            ("target_serial", "Selected target serial matches ClassicUO."),
            ("entity_lifecycle_counts", "Creates, deletes and persistent entities by serial match."),
        ],
        visual=[
            (
                "survivor_corpse_layering_animations",
                "No disappearing survivors, corpse layering errors or stuck animations.",
            )
        ],
        dependencies=[
            *_P0,
            "encounter-staging",
            "crowd-identity",
            "synchronized-helpers",
            "phase-change-triggers",
        ],
        extensions=[
            "Count creates, deletes and persistent entities by serial (Extend).",
            "Track crowd role-to-serial mappings and wave transition trigger.",
        ],
    ),
    _scenario(
        "20",
        phase="endgame",
        rollout="P3",
        title="Barracoon's disguise",
        situation=(
            "Trigger Barracoon's polymorph on the player while ratmen are present; "
            "record his own self-transformation as a separate branch."
        ),
        decisive_check=(
            "Player graphic matches in the first variant and selected serial in "
            "both. Remote body and hue track; old equipment layers vanish when appropriate."
        ),
        variants=[
            _variant(
                "player-polymorph",
                "Barracoon polymorphs the player while ratmen are present; keep a "
                "bar open and reselect the transformed player.",
                triggers=[
                    "player_polymorph_triggered",
                    "bar_kept_open",
                    "transformed_player_reselected",
                ],
                measured=["player_graphic", "selected_serial"],
                visual=["old_equipment_layers_vanish"],
            ),
            _variant(
                "self-transform",
                "Record Barracoon's own self-transformation and reselect his "
                "transformed mobile with a bar open.",
                triggers=[
                    "barracoon_self_transform",
                    "bar_kept_open",
                    "transformed_barracoon_reselected",
                ],
                measured=["selected_serial", "remote_body_hue"],
                visual=["old_equipment_layers_vanish"],
            ),
        ],
        selector="20-barracoon-disguise",
        setup_conditions=[
            "Barracoon is staged with ratmen present and can polymorph the player.",
            "A health bar is open on the affected mobile before the transformation.",
        ],
        actors=[
            ("player", "player"),
            ("barracoon", "mobile.barracoon"),
            ("ratman-a", "mobile.ratman"),
            ("ratman-b", "mobile.ratman"),
            ("bar-target", "ui.health_bar"),
        ],
        triggers=[
            ("player_polymorph_triggered", "Barracoon polymorphs the player"),
            ("barracoon_self_transform", "Barracoon transforms his own body"),
            ("bar_kept_open", "Health bar remains open through the transformation"),
            ("transformed_player_reselected", "Transformed player mobile is reselected"),
            ("transformed_barracoon_reselected", "Transformed Barracoon mobile is reselected"),
        ],
        measured=[
            ("player_graphic", "Player body graphic matches after polymorph."),
            ("selected_serial", "Selected serial remains the same mobile before/after transform."),
            ("remote_body_hue", "Remote Barracoon body and hue match."),
        ],
        visual=[
            (
                "old_equipment_layers_vanish",
                "Old equipment layers vanish when the reference removes them.",
            )
        ],
        dependencies=[
            *_P0,
            "encounter-staging",
            "crowd-identity",
            "phase-change-triggers",
            "remote-body-hue",
        ],
        extensions=[
            "Track remote body and hue across both transformation branches (Extend).",
            "Observe equipment layers and bar serial identity through the transform.",
        ],
    ),
    _scenario(
        "21",
        phase="endgame",
        rollout="first-six",
        first_six_order=6,
        title="A treasure chest rises through the ground",
        situation=(
            "A decoded map at a known dig site lets the player dig with a clear "
            "view, keep the cursor over the site and try the chest after it "
            "surfaces among guardians."
        ),
        decisive_check=(
            "One chest retains its identity through successive Z changes. The "
            "surfaced chest receives the intended click among guardians."
        ),
        variants=[
            _variant(
                "rising-chest",
                "Start digging, keep the cursor over the dig site and click the "
                "surfaced chest among its guardians.",
            )
        ],
        selector="21-rising-treasure-chest",
        setup_conditions=[
            "Player has a decoded treasure map at a known open dig site with a clear view.",
            "Guardians are staged to appear as the chest rises; normal player permissions.",
        ],
        actors=[
            ("player", "player"),
            ("chest", "container.treasure_chest"),
            ("guardian-a", "mobile.guardian"),
            ("guardian-b", "mobile.guardian"),
            ("map", "item.treasure_map"),
        ],
        triggers=[
            ("digging_started", "Player starts digging at the map site"),
            ("chest_rising_started", "Treasure chest begins rising from the ground"),
            ("chest_surfaced", "Chest reaches the surface"),
            ("guardians_spawned", "Guardians appear around the rising chest"),
            ("chest_use_clicked", "Player clicks the surfaced chest"),
        ],
        measured=[
            ("final_use_serial", "Final use serial targets the surfaced chest."),
            ("target_coordinates", "Target tile/coordinates match the dig site."),
            (
                "chest_z_identity_samples",
                "Chest serial/Z samples across the rise show one identity through successive Z changes.",
            ),
        ],
        visual=[
            (
                "one_rising_chest_dirt_layering_no_duplicate",
                "One rising chest, correct dirt layering and no underground duplicate.",
            )
        ],
        dependencies=[
            *_P0,
            "encounter-staging",
            "object-identity",
            "phase-change-triggers",
            "z-sampling",
        ],
        extensions=[
            "Sample chest Z, identity and hit recipient throughout the rise (Extend).",
            "Add visual checkpoints before/during/after the rise with the cursor over the site.",
        ],
    ),
    _scenario(
        "22",
        phase="endgame",
        rollout="P3",
        title="Doom locks behind you",
        situation=(
            "A Gauntlet room at its activation boundary with linked doors visible: "
            "cross the boundary, try the locked door, have a helper finish the "
            "room and retry."
        ),
        decisive_check=(
            "Door use and final movement match. Linked door graphics and hues, "
            "trap lifecycle and room state match; check both doors and click regions."
        ),
        variants=[
            _variant(
                "locked-door-retry",
                "Cross the activation boundary, try the locked linked door, have a "
                "helper finish the room and retry the door.",
            )
        ],
        selector="22-doom-locked-door",
        setup_conditions=[
            "Gauntlet room is staged at its activation boundary with linked doors visible.",
            "Helper can finish the room after the locked-door attempt.",
        ],
        actors=[
            ("player", "player"),
            ("helper", "helper"),
            ("door-a", "item.door_linked"),
            ("door-b", "item.door_linked"),
            ("gauntlet-room", "encounter.gauntlet"),
        ],
        triggers=[
            ("activation_boundary_crossed", "Player crosses the room activation boundary"),
            ("locked_door_used", "Player tries the locked linked door"),
            ("room_finished_by_helper", "Helper finishes the room"),
            ("door_retry_used", "Player retries the door after room completion"),
        ],
        measured=[
            ("door_use", "Door use serial and action match."),
            ("final_movement", "Final movement after unlocking matches."),
            ("linked_door_graphics_hues", "Linked door graphics and hues match."),
            ("trap_lifecycle", "Trap lifecycle events match."),
            ("room_state", "Gauntlet room state transitions match."),
        ],
        visual=[
            ("both_doors_and_click_regions", "Both doors and their click regions match."),
        ],
        dependencies=[
            *_P0,
            "encounter-staging",
            "synchronized-helpers",
            "phase-change-triggers",
            "click-ownership",
        ],
        extensions=[
            "Record linked door graphics and hues, trap lifecycle and room state (Extend).",
            "Add visual checkpoints with both doors and their click regions visible.",
        ],
    ),
    _scenario(
        "23",
        phase="endgame",
        rollout="P3",
        title="The Doom lever puzzle",
        situation=(
            "The recording character stands on the designated pad while local "
            "helpers occupy the remaining pads; record the correct sequence and "
            "the wrong sequence separately."
        ),
        decisive_check=(
            "Compare teleport destination or damage for each branch. Bolt, camera "
            "recentering and cleanup match; puzzle controls and helper occupancy tracked."
        ),
        variants=[
            _variant(
                "correct-sequence",
                "Complete the correct lever sequence with helpers on their pads and "
                "observe the teleport.",
                triggers=[
                    "correct_sequence_completed",
                    "teleport_applied",
                ],
                measured=[
                    "teleport_destination",
                    "puzzle_controls",
                    "helper_occupancy",
                ],
                visual=["bolt_camera_recentering_cleanup"],
            ),
            _variant(
                "wrong-sequence",
                "Complete a wrong lever sequence and observe damage and cleanup.",
                triggers=[
                    "wrong_sequence_completed",
                    "damage_applied",
                ],
                measured=[
                    "damage_outcome",
                    "puzzle_controls",
                    "helper_occupancy",
                ],
                visual=["bolt_camera_recentering_cleanup"],
            ),
        ],
        selector="23-doom-lever-puzzle",
        setup_conditions=[
            "Recording player is positioned on the designated pad; helpers occupy remaining participant pads.",
            "Lever puzzle reset state is known and helpers can complete both correct and wrong sequences.",
        ],
        actors=[
            ("player", "player"),
            ("helper-a", "helper"),
            ("helper-b", "helper"),
            ("helper-c", "helper"),
            ("pad", "terrain.lever_puzzle_pad"),
            ("lever", "item.lever"),
        ],
        triggers=[
            ("correct_sequence_completed", "All levers are set in the correct sequence"),
            ("wrong_sequence_completed", "Levers are set in an incorrect sequence"),
            ("teleport_applied", "Correct sequence teleports the recording player"),
            ("damage_applied", "Wrong sequence applies damage"),
        ],
        measured=[
            ("teleport_destination", "Teleport destination matches ClassicUO."),
            ("damage_outcome", "Wrong-sequence damage outcome matches ClassicUO."),
            ("puzzle_controls", "Puzzle lever/control states match."),
            ("helper_occupancy", "Helper pad occupancy serials match."),
        ],
        visual=[
            ("bolt_camera_recentering_cleanup", "Bolt, camera recentering and puzzle cleanup match."),
        ],
        dependencies=[
            *_P0,
            "encounter-staging",
            "synchronized-helpers",
            "puzzle-control-observations",
        ],
        extensions=[
            "Track puzzle controls and helper occupancy during capture (Extend).",
            "Add visual checkpoints at bolt/teleport and camera recentering.",
        ],
    ),
    _scenario(
        "24",
        phase="endgame",
        rollout="P3",
        title="The Harrower refuses to die",
        situation=(
            "The first Harrower form is staged at low health with a bar open; a "
            "helper delivers the phase-changing hit, then the player retargets the "
            "new body, selects a tentacle and remains in drain range."
        ),
        decisive_check=(
            "Verify that the same boss changes form, refills its bar and spawns "
            "tentacles. Record a separate clip for the drain if the sequence is "
            "too long for one reliable capture."
        ),
        variants=[
            _variant(
                "phase-transform",
                "Deliver the phase-changing hit with a bar open, then retarget the "
                "new body and observe the spawned tentacles.",
                triggers=[
                    "phase_changing_hit",
                    "boss_transformed",
                    "bar_refilled",
                    "tentacles_spawned",
                ],
                measured=[
                    "boss_serial_unchanged",
                    "boss_body_780",
                    "boss_hue_0x497",
                    "boss_hp_refilled",
                    "tentacle_count_identity",
                    "bar_count",
                ],
                visual=["no_false_corpse_stale_bar_two_bosses"],
            ),
            _variant(
                "tentacle-drain",
                "Select a tentacle and remain in drain range to observe player HP "
                "and bar behavior during the drain.",
                triggers=[
                    "tentacle_selected",
                    "drain_tick",
                    "player_hp_reduced",
                ],
                measured=[
                    "tentacle_target_identity",
                    "player_hp",
                    "bar_count",
                ],
                visual=["no_false_corpse_stale_bar_two_bosses"],
            ),
        ],
        selector="24-harrower-refuses-to-die",
        setup_conditions=[
            "Harrower first form is at low health with a health bar open.",
            "Helper can deliver the phase-changing hit; tentacles spawn and the boss stays in drain range.",
        ],
        actors=[
            ("player", "player"),
            ("harrower", "mobile.boss.harrower"),
            ("tentacle-a", "mobile.harrower_tentacle"),
            ("tentacle-b", "mobile.harrower_tentacle"),
            ("helper", "helper"),
            ("bar-boss", "ui.health_bar"),
        ],
        triggers=[
            ("phase_changing_hit", "Helper delivers the phase-changing hit"),
            ("boss_transformed", "Harrower changes to the second form"),
            ("bar_refilled", "Boss health bar refills"),
            ("tentacles_spawned", "Tentacles spawn around the boss"),
            ("tentacle_selected", "Player selects a tentacle"),
            ("drain_tick", "Tentacle drain tick occurs"),
            ("player_hp_reduced", "Player HP decreases during drain"),
        ],
        measured=[
            ("boss_serial_unchanged", "The same boss serial persists through the transformation."),
            ("boss_body_780", "Boss body graphic becomes 780."),
            ("boss_hue_0x497", "Boss hue becomes 0x497."),
            ("boss_hp_refilled", "Boss HP refills after the phase change."),
            ("tentacle_count_identity", "Spawned tentacle count and serial identities match."),
            ("bar_count", "Health bar count remains correct through transformation and drain."),
            ("tentacle_target_identity", "Selected tentacle serial matches ClassicUO."),
            ("player_hp", "Player HP during drain matches ClassicUO."),
        ],
        visual=[
            (
                "no_false_corpse_stale_bar_two_bosses",
                "No false corpse, stale empty bar or duplicate boss appears.",
            )
        ],
        dependencies=[
            *_P0,
            "encounter-staging",
            "crowd-identity",
            "synchronized-helpers",
            "phase-change-triggers",
            "remote-health-identity",
        ],
        extensions=[
            "Verify the same boss serial changes to body 780, hue 0x497, refills HP "
            "and gains tentacles (Extend).",
            "Add phase-change visual checkpoints and a separate drain clip if needed.",
        ],
    ),
]

SCENARIOS_BY_ID = {scenario["id"]: scenario for scenario in SCENARIOS}


def catalog_document():
    """Return the complete machine-readable scenario catalog."""
    return {
        "schema": SCHEMA,
        "conventions": {
            "scenario_ids": "01 through 24, zero-padded, counted once",
            "phases": list(PHASES),
            "rollouts": list(ROLLOUTS),
            "first_six_order": list(FIRST_SIX),
            "classifications": list(CLASSIFICATIONS),
            "variants": "lowercase kebab-case branch names; alternate outcomes are separate branches",
            "roles": "player, helper/attacker/healer, -a/-b suffixes, kebab-case item/ui/terrain roles",
            "checks": "snake_case check and trigger IDs; see module docstring for capture artifact contract",
        },
        "first_six": [
            {
                "order": SCENARIOS_BY_ID[id_]["first_six_order"],
                "id": id_,
                "title": SCENARIOS_BY_ID[id_]["title"],
                "decisive_check": SCENARIOS_BY_ID[id_]["decisive_check"],
            }
            for id_ in sorted(FIRST_SIX, key=lambda value: SCENARIOS_BY_ID[value]["first_six_order"])
        ],
        "scenarios": SCENARIOS,
    }


def required_branch_spec(scenario, variant):
    """Resolve triggers/checks required for one catalog variant branch."""
    trigger_ids = [item["id"] for item in scenario["expected_triggers"]]
    measured_ids = [item["id"] for item in scenario["measured_checks"]]
    visual_ids = [item["id"] for item in scenario["visual_checks"]]
    return {
        "triggers": list(variant.get("required_triggers", trigger_ids)),
        "measured": list(variant.get("measured_checks", measured_ids)),
        "visual": list(variant.get("visual_checks", visual_ids)),
    }


# ---------------------------------------------------------------------------
# Capture analysis


class ArtifactError(Exception):
    def __init__(self, code, detail):
        super().__init__(detail)
        self.code = code
        self.detail = detail


def _digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _read_json_object(path, code):
    try:
        value = json.loads(path.read_text())
    except Exception as error:  # noqa: BLE001 - malformed private artifact
        raise ArtifactError(code, f"{path.name}: invalid JSON ({error})") from error
    if not isinstance(value, dict):
        raise ArtifactError(code, f"{path.name}: expected a JSON object")
    return value


def _parse_jsonl(path, code):
    rows = []
    try:
        lines = path.read_text().splitlines()
    except OSError as error:
        raise ArtifactError(code, f"{path.name}: unreadable ({error})") from error
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except Exception as error:  # noqa: BLE001
            raise ArtifactError(code, f"{path.name}:{number}: invalid JSON ({error})") from error
        if not isinstance(row, dict):
            raise ArtifactError(code, f"{path.name}:{number}: expected an object")
        rows.append(row)
    return rows


def _parse_capture_frames(path):
    rows = _parse_jsonl(path, "malformed_capture_frames")
    if not rows:
        raise ArtifactError("malformed_capture_frames", "capture/frames.jsonl is empty")
    for index, row in enumerate(rows):
        if row.get("index") != index:
            raise ArtifactError(
                "malformed_capture_frames",
                f"capture frames out of order at row {index}",
            )
        if not isinstance(row.get("events"), list) or not isinstance(row.get("active"), bool):
            raise ArtifactError(
                "malformed_capture_frames",
                f"capture frame {index} lacks events/active",
            )
    return rows


def _parse_blood_run(folder):
    report_path = folder / "report.json"
    frames_path = folder / "frames.jsonl"
    if not report_path.is_file() or not frames_path.is_file():
        raise ArtifactError(
            "malformed_blood_artifact",
            f"{folder.name}: missing report.json or frames.jsonl",
        )
    report = _read_json_object(report_path, "malformed_blood_report")
    status = report.get("status")
    if status not in ("match", "mismatch"):
        raise ArtifactError(
            "malformed_blood_report",
            f"{folder.name}: status must be match or mismatch",
        )
    differences = report.get("differences")
    if not isinstance(differences, list):
        raise ArtifactError(
            "malformed_blood_report",
            f"{folder.name}: differences must be a list",
        )
    failed = bool(differences) or report.get("visual_status") == "flagged"
    if (status == "mismatch") != failed:
        raise ArtifactError(
            "malformed_blood_report",
            f"{folder.name}: status disagrees with differences",
        )
    frames = _parse_jsonl(frames_path, "malformed_blood_frames")
    if not frames:
        raise ArtifactError("malformed_blood_frames", f"{folder.name}: frames.jsonl is empty")
    for index, row in enumerate(frames):
        if row.get("index") != index:
            raise ArtifactError(
                "malformed_blood_frames",
                f"{folder.name}: frames out of order at row {index}",
            )
        if (
            not isinstance(row.get("active"), bool)
            or not isinstance(row.get("state"), dict)
            or not isinstance(row.get("actions"), list)
        ):
            raise ArtifactError(
                "malformed_blood_frames",
                f"{folder.name}: frame {index} lacks active/state/actions",
            )
    checkpoints = report.get("checkpoints")
    if checkpoints is not None:
        if not isinstance(checkpoints, int) or isinstance(checkpoints, bool) or checkpoints != len(frames):
            raise ArtifactError(
                "malformed_blood_report",
                f"{folder.name}: checkpoints does not match frames.jsonl",
            )
    signature = json.dumps(
        {
            "status": status,
            "differences": differences,
            "visual_failures": {
                name: group["failed"]
                for name, group in (report.get("visual_analysis") or {}).get("groups", {}).items()
                if group["severity"] in ("major", "critical")
            },
            "frames": frames,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return {
        "name": folder.name,
        "status": status,
        "differences": differences,
        "checkpoints": len(frames),
        "signature": hashlib.sha256(signature.encode()).hexdigest(),
    }


def _status_of(entry):
    if isinstance(entry, str):
        return entry.strip().lower()
    if isinstance(entry, dict):
        value = entry.get("status")
        if isinstance(value, str):
            return value.strip().lower()
    return None


def _parse_checks_file(path):
    doc = _read_json_object(path, "malformed_checks")
    raw = doc.get("checks", doc)
    if not isinstance(raw, dict):
        raise ArtifactError("malformed_checks", "checks.json must map check IDs to statuses")
    checks = {}
    for key, value in raw.items():
        status = _status_of(value)
        if not isinstance(key, str) or status is None:
            raise ArtifactError(
                "malformed_checks",
                f"checks.json entry {key!r} lacks a status",
            )
        evidence = value.get("evidence") if isinstance(value, dict) else None
        checks[key] = {"status": status, "evidence": evidence}
    return checks


def _parse_case_file(path):
    doc = _read_json_object(path, "malformed_case")
    if "triggers_fired" in doc and not isinstance(doc["triggers_fired"], list):
        raise ArtifactError("malformed_case", "case.json triggers_fired must be a list")
    if "missing_actors" in doc and not isinstance(doc["missing_actors"], list):
        raise ArtifactError("malformed_case", "case.json missing_actors must be a list")
    if "setup_verified" in doc and not isinstance(doc["setup_verified"], bool):
        raise ArtifactError("malformed_case", "case.json setup_verified must be a boolean")
    if "setup_revision" in doc:
        revision = doc["setup_revision"]
        if not isinstance(revision, int) or isinstance(revision, bool):
            raise ArtifactError("malformed_case", "case.json setup_revision must be an integer")
    return doc


def _normalize_scenario_id(value):
    if isinstance(value, int) and not isinstance(value, bool):
        value = f"{value:02d}"
    if not isinstance(value, str):
        return None
    value = value.strip()
    if value.isdigit() and 1 <= len(value) <= 2:
        return value.zfill(2)
    return value if value in SCENARIOS_BY_ID else None


def _bind_capture(folder, manifest_doc, case_doc, case_error):
    """Return (scenario, variant) or raise ArtifactError/None for unbound."""
    scenario_id = None
    variant_name = None

    def take(doc):
        nonlocal scenario_id, variant_name
        if not isinstance(doc, dict):
            return
        if scenario_id is None:
            for key in ("scenario_id", "scenario"):
                if key in doc:
                    candidate = _normalize_scenario_id(doc[key])
                    if candidate:
                        scenario_id = candidate
                        break
        if variant_name is None and isinstance(doc.get("variant"), str):
            variant_name = doc["variant"].strip()

    take(case_doc)
    take(manifest_doc)
    suffix = None
    import re

    match = re.match(r"^(\d{1,2})(?:[-_](.+))?$", folder.name)
    if match:
        candidate = _normalize_scenario_id(match.group(1))
        if candidate:
            if scenario_id is None:
                scenario_id = candidate
            suffix = match.group(2)

    if scenario_id is None:
        return None
    scenario = SCENARIOS_BY_ID.get(scenario_id)
    if scenario is None:
        return None
    names = [variant["name"] for variant in scenario["variants"]]
    if variant_name is None and suffix:
        for name in names:
            if suffix == name or suffix.startswith(name + "-") or suffix.startswith(name + "_"):
                variant_name = name
                break
    if variant_name is None and len(names) == 1:
        variant_name = names[0]
    if variant_name not in names:
        raise ArtifactError(
            "unbound_capture",
            f"{folder.name}: variant {variant_name!r} is not in scenario {scenario_id}",
        )
    variant = next(item for item in scenario["variants"] if item["name"] == variant_name)
    return scenario, variant


def _is_smoke(folder):
    return folder.name.lower().startswith("smoke")


def _analyze_bound_capture(folder, scenario, variant, case_doc, case_error, manifest_doc, manifest_error):
    issues = []

    def issue(code, detail, severity="blocked"):
        issues.append({"code": code, "detail": detail, "severity": severity})

    if case_error:
        issue(case_error.code, case_error.detail)
    if manifest_error:
        issue(manifest_error.code, manifest_error.detail)

    manifest_bytes = None
    manifest_path = folder / "manifest.json"
    if manifest_path.is_file() and manifest_error is None:
        try:
            manifest_bytes = manifest_path.read_bytes()
        except OSError as error:
            issue("malformed_manifest", f"manifest.json unreadable ({error})")

    # --- Case/setup/trigger metadata (from case.json and manifest fallback) ---
    meta = {}
    if isinstance(manifest_doc, dict):
        meta.update(
            {
                key: manifest_doc[key]
                for key in (
                    "scenario_id",
                    "scenario",
                    "variant",
                    "setup_revision",
                    "setup_verified",
                    "triggers_fired",
                    "missing_actors",
                    "actors_verified",
                )
                if key in manifest_doc
            }
        )
    if isinstance(case_doc, dict):
        meta.update(
            {
                key: case_doc[key]
                for key in (
                    "setup_revision",
                    "setup_verified",
                    "triggers_fired",
                    "missing_actors",
                    "actors_verified",
                )
                if key in case_doc
            }
        )

    setup_revision = meta.get("setup_revision")
    revision_ok = True
    if setup_revision is not None and setup_revision != scenario["setup"]["revision"]:
        revision_ok = False
        issue(
            "setup_revision_mismatch",
            f"setup_revision {setup_revision!r} != catalog revision {scenario['setup']['revision']}",
        )
    setup_verified_raw = meta.get("setup_verified")
    if setup_verified_raw is False:
        setup_verified = False
        issue("setup_not_verified", "setup_verified is false")
    elif setup_verified_raw is True:
        setup_verified = True
    else:
        setup_verified = None
        issue("setup_verification_missing", "no setup_verified=true evidence", "partial")
    missing_actors = meta.get("missing_actors") or []
    if missing_actors or meta.get("actors_verified") is False:
        setup_verified = False
        issue(
            "missing_actor",
            f"missing actors: {', '.join(map(str, missing_actors)) or 'actors_verified=false'}",
        )

    spec = required_branch_spec(scenario, variant)
    triggers_fired = meta.get("triggers_fired")
    if triggers_fired is None:
        triggers_verified = None
        missing_triggers = list(spec["triggers"])
        issue("triggers_not_verified", "no triggers_fired evidence", "partial")
    else:
        if not all(isinstance(item, str) for item in triggers_fired):
            issue("malformed_case", "triggers_fired must contain strings")
            triggers_fired = []
        fired = set(triggers_fired)
        missing_triggers = [trigger for trigger in spec["triggers"] if trigger not in fired]
        if missing_triggers:
            triggers_verified = False
            issue(
                "missing_triggers",
                f"expected triggers not observed: {', '.join(missing_triggers)}",
            )
        else:
            triggers_verified = True

    # --- Manifest + capture integrity ---
    capture_files_ok = False
    capture_dir = folder / "capture"
    if manifest_doc is not None and manifest_error is None:
        if manifest_doc.get("format") != "modernuo-local-v1":
            issue("malformed_manifest", "manifest format is not modernuo-local-v1")
        files = manifest_doc.get("files")
        if not isinstance(files, dict) or not files:
            issue("malformed_manifest", "manifest files inventory is missing or empty")
        else:
            ok = True
            for name, expected in files.items():
                if (
                    not isinstance(name, str)
                    or not name
                    or "/" in name
                    or "\\" in name
                    or name in (".", "..")
                ):
                    issue("malformed_manifest", f"invalid manifest file name {name!r}")
                    ok = False
                    break
                if not isinstance(expected, str):
                    issue("malformed_manifest", f"invalid digest for {name}")
                    ok = False
                    break
                target = capture_dir / name
                if not target.is_file():
                    issue("capture_file_missing", f"capture/{name} is missing")
                    ok = False
                    continue
                try:
                    actual = _digest(target)
                except OSError as error:
                    issue("capture_file_unreadable", f"capture/{name}: {error}")
                    ok = False
                    continue
                if actual != expected:
                    issue("capture_file_mismatch", f"capture/{name} digest does not match manifest")
                    ok = False
            if ok and "frames.jsonl" in files:
                try:
                    _parse_capture_frames(capture_dir / "frames.jsonl")
                    capture_files_ok = True
                except ArtifactError as error:
                    issue(error.code, error.detail)
            elif ok:
                issue("malformed_manifest", "manifest files does not include frames.jsonl")

    # --- Validation marker + reference report ---
    validated = False
    validated_path = folder / "validated.json"
    reference_report = None
    if not validated_path.is_file():
        issue("missing_validated_marker", "validated.json is missing")
    else:
        try:
            marker = _read_json_object(validated_path, "malformed_validated")
        except ArtifactError as error:
            issue(error.code, error.detail)
            marker = None
        if marker is not None:
            marker_manifest = marker.get("manifest")
            report_name = marker.get("report")
            if not isinstance(marker_manifest, str) or not isinstance(report_name, str) or not report_name:
                issue("malformed_validated", "validated.json needs manifest and report names")
            elif manifest_bytes is None:
                issue("missing_validated_marker", "cannot bind validated.json without a valid manifest")
            elif marker_manifest != hashlib.sha256(manifest_bytes).hexdigest():
                issue("stale_manifest", "validated.json manifest digest does not match manifest.json")
            elif "/" in report_name or "\\" in report_name or report_name in (".", ".."):
                issue("malformed_validated", "validated.json report must be a sibling directory name")
            else:
                ref_dir = folder / report_name
                ref_report_path = ref_dir / "report.json"
                if not ref_dir.is_dir() or not ref_report_path.is_file():
                    issue("missing_reference_report", f"reference report {report_name}/report.json is missing")
                else:
                    try:
                        reference_report = _read_json_object(
                            ref_report_path, "malformed_reference_report"
                        )
                    except ArtifactError as error:
                        issue(error.code, error.detail)
                    if reference_report is not None:
                        if reference_report.get("status") != "match":
                            issue(
                                "reference_report_not_match",
                                f"reference report status is {reference_report.get('status')!r}",
                            )
                        else:
                            checkpoints = reference_report.get("checkpoints")
                            if checkpoints is not None and capture_files_ok:
                                try:
                                    capture_rows = _parse_capture_frames(capture_dir / "frames.jsonl")
                                except ArtifactError:
                                    capture_rows = []
                                if checkpoints != len(capture_rows):
                                    issue(
                                        "stale_reference_report",
                                        "reference report checkpoints do not match capture frames",
                                    )
                                else:
                                    validated = True
                            elif checkpoints is not None and not capture_files_ok:
                                pass
                            else:
                                validated = True

    # --- Blood runs ---
    blood_dirs = sorted(
        child
        for child in folder.iterdir()
        if child.is_dir() and child.name.startswith("blood-")
    ) if folder.is_dir() else []
    runs = []
    for blood_dir in blood_dirs:
        try:
            runs.append(_parse_blood_run(blood_dir))
        except ArtifactError as error:
            issue(error.code, error.detail)
    blood_runs = len(runs)
    repeatable = None
    result = None
    if not runs:
        issue("no_blood_runs", "no blood-* offline runs found", "partial")
    elif len(runs) < 2:
        repeatable = False
        issue(
            "single_run_not_repeatable",
            "only one BloodUO run; two fresh runs required",
            "partial",
        )
    else:
        signatures = {run["signature"] for run in runs}
        if len(signatures) != 1:
            repeatable = False
            issue(
                "unstable_blood_runs",
                "BloodUO runs do not have matching results/status",
                "partial",
            )
        else:
            repeatable = True
            result = runs[0]["status"]

    # --- Observation checklist ---
    checks_path = folder / "checks.json"
    checks = {}
    checks_error = None
    if checks_path.is_file():
        try:
            checks = _parse_checks_file(checks_path)
        except ArtifactError as error:
            checks_error = error
            issue(error.code, error.detail)
    measured_required = spec["measured"]
    measured_evaluated = []
    measured_unavailable = []
    measured_failed = []
    measured_passed = []
    for check_id in measured_required:
        status = checks.get(check_id, {}).get("status")
        if status in MEASURED_EVALUATED:
            measured_evaluated.append(check_id)
            if status in MEASURED_OK:
                measured_passed.append(check_id)
            else:
                measured_failed.append(check_id)
        else:
            measured_unavailable.append(check_id)
            reason = "missing" if status is None else status
            issue(
                "decisive_check_unavailable",
                f"{check_id} ({reason})",
                "partial",
            )
    visual_required = spec["visual"]
    visual_reviewed = []
    visual_outstanding = []
    for check_id in visual_required:
        status = checks.get(check_id, {}).get("status")
        if status in VISUAL_RESOLVED:
            visual_reviewed.append(check_id)
        else:
            visual_outstanding.append(
                {
                    "check": check_id,
                    "status": status or "missing",
                }
            )
            issue(
                "outstanding_visual_review",
                f"{check_id} ({status or 'missing'})",
                "partial",
            )
    unknown_statuses = sorted(
        {
            entry["status"]
            for entry in checks.values()
            if entry["status"] not in MEASURED_EVALUATED
            and entry["status"] not in VISUAL_RESOLVED
        }
    )

    # --- Classification ---
    classification_path = folder / "classification.json"
    classification = None
    classification_summary = None
    classification_error = None
    if classification_path.is_file():
        try:
            classification_doc = _read_json_object(
                classification_path, "malformed_classification"
            )
        except ArtifactError as error:
            classification_error = error
            issue(error.code, error.detail)
        else:
            value = classification_doc.get("classification")
            classification_summary = (
                classification_doc.get("summary")
                or classification_doc.get("finding")
                or classification_doc.get("description")
            )
            if value not in CLASSIFICATIONS:
                classification_error = ArtifactError(
                    "unclassified_finding",
                    f"invalid classification {value!r}",
                )
                issue(classification_error.code, classification_error.detail, "partial")
            else:
                classification = value

    needs_classification = bool(
        repeatable and (result == "mismatch" or measured_failed)
    )
    if needs_classification and classification is None:
        if classification_error is None:
            issue(
                "unclassified_finding",
                "repeatable finding has no classification.json",
                "partial",
            )
        elif classification_error.code != "unclassified_finding":
            issue(
                "unclassified_finding",
                "repeatable finding cannot be classified",
                "partial",
            )

    blocked = any(entry["severity"] == "blocked" for entry in issues)
    partial = any(entry["severity"] == "partial" for entry in issues)
    covered = not blocked and not partial

    if blocked:
        status = "blocked"
    elif covered:
        status = "covered_difference" if (result == "mismatch" or measured_failed) else "covered_match"
    else:
        status = "partial"

    unclassified = bool(needs_classification and classification is None) or any(
        entry["code"] in ("unclassified_finding", "malformed_classification")
        for entry in issues
    )
    validated_recording = bool(validated)
    repeatable_match = bool(
        not blocked and repeatable and result == "match" and not needs_classification
    )
    reproducible_difference = bool(
        not blocked and repeatable and result == "mismatch" and classification in CLASSIFICATIONS
    )

    issues = sorted(
        issues, key=lambda entry: (entry["severity"] != "blocked", entry["code"], entry["detail"])
    )
    return {
        "capture": folder.name,
        "scenario_id": scenario["id"],
        "variant": variant["name"],
        "status": status,
        "covered": covered,
        "blocked": blocked,
        "partial": partial and not blocked,
        "validated_recording": validated_recording,
        "repeatable": repeatable,
        "repeatable_match": repeatable_match,
        "reproducible_difference": reproducible_difference,
        "result": result,
        "blood_runs": blood_runs,
        "classification": classification,
        "classification_summary": classification_summary,
        "unclassified": unclassified,
        "setup": {
            "selector": scenario["setup"]["selector"],
            "catalog_revision": scenario["setup"]["revision"],
            "recorded_revision": setup_revision,
            "revision_ok": revision_ok,
            "verified": setup_verified,
            "missing_actors": list(missing_actors) if isinstance(missing_actors, list) else [str(missing_actors)],
            "status": (
                "failed"
                if setup_verified is False or not revision_ok or missing_actors
                else "verified"
                if setup_verified is True
                else "missing"
            ),
        },
        "triggers": {
            "verified": triggers_verified,
            "expected": list(spec["triggers"]),
            "fired": list(triggers_fired) if isinstance(triggers_fired, list) else None,
            "missing": missing_triggers,
            "status": (
                "missing"
                if triggers_verified is None
                else "verified"
                if triggers_verified
                else "incomplete"
            ),
        },
        "checks": {
            "measured_required": list(measured_required),
            "measured_evaluated": measured_evaluated,
            "measured_passed": measured_passed,
            "measured_failed": measured_failed,
            "measured_unavailable": measured_unavailable,
            "visual_required": list(visual_required),
            "visual_reviewed": visual_reviewed,
            "visual_outstanding": visual_outstanding,
            "unknown_statuses": unknown_statuses,
        },
        "outstanding_visual_reviews": [
            {
                "scenario_id": scenario["id"],
                "variant": variant["name"],
                "check": entry["check"],
                "status": entry["status"],
            }
            for entry in visual_outstanding
        ],
        "issues": issues,
        "reasons": [f"{entry['code']}: {entry['detail']}" for entry in issues],
    }


def _empty_branch(scenario, variant):
    spec = required_branch_spec(scenario, variant)
    return {
        "capture": None,
        "capture_count": 0,
        "scenario_id": scenario["id"],
        "variant": variant["name"],
        "description": variant["description"],
        "status": "not_started",
        "covered": False,
        "blocked": False,
        "partial": False,
        "validated_recording": False,
        "repeatable": None,
        "repeatable_match": False,
        "reproducible_difference": False,
        "result": None,
        "blood_runs": 0,
        "classification": None,
        "classification_summary": None,
        "unclassified": False,
        "setup": {
            "selector": scenario["setup"]["selector"],
            "catalog_revision": scenario["setup"]["revision"],
            "recorded_revision": None,
            "revision_ok": True,
            "verified": None,
            "missing_actors": [],
            "status": "missing",
        },
        "triggers": {
            "verified": None,
            "expected": list(spec["triggers"]),
            "fired": None,
            "missing": list(spec["triggers"]),
            "status": "missing",
        },
        "checks": {
            "measured_required": list(spec["measured"]),
            "measured_evaluated": [],
            "measured_passed": [],
            "measured_failed": [],
            "measured_unavailable": list(spec["measured"]),
            "visual_required": list(spec["visual"]),
            "visual_reviewed": [],
            "visual_outstanding": [],
            "unknown_statuses": [],
        },
        "outstanding_visual_reviews": [],
        "issues": [],
        "reasons": ["no_capture: no local capture bound to this branch"],
    }


_CAPTURE_RANK = {
    "covered_match": 4,
    "covered_difference": 4,
    "partial": 3,
    "blocked": 2,
    "not_started": 1,
}


def _select_capture(records):
    return max(
        records,
        key=lambda record: (
            _CAPTURE_RANK.get(record["status"], 0),
            1 if record["validated_recording"] else 0,
            1 if not record["unclassified"] else 0,
            record["capture"],
        ),
    )


def _discover_captures(roots):
    """Yield capture directories from roots, read-only and deterministic."""
    seen = set()
    directories = []
    for root in roots:
        root = Path(root).expanduser()
        if not root.exists():
            raise ValueError(f"Capture root does not exist: {root}")
        if not root.is_dir():
            raise ValueError(f"Capture root is not a directory: {root}")
        if (root / "manifest.json").is_file() or (root / "validated.json").is_file():
            candidates = [root]
        else:
            candidates = sorted(
                child
                for child in root.iterdir()
                if child.is_dir()
                and (
                    (child / "manifest.json").is_file()
                    or (child / "validated.json").is_file()
                    or (child / "capture").is_dir()
                )
            )
        for candidate in candidates:
            resolved = candidate.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            directories.append(candidate)
    return directories


def _phase_totals(records, phase=None, rollout=None):
    selected = [
        record
        for record in records
        if (phase is None or record["phase"] == phase)
        and (rollout is None or record["rollout"] == rollout)
    ]
    branches = [branch for scenario in selected for branch in scenario["branches"]]
    return {
        "scenarios": len(selected),
        "scenarios_fully_covered": sum(1 for item in selected if item["covered"]),
        "scenarios_with_validated_recording": sum(
            1 for item in selected if item["validated"]
        ),
        "validated_recordings": sum(
            1 for branch in branches if branch["validated_recording"]
        ),
        "repeatable_matches": sum(1 for branch in branches if branch["repeatable_match"]),
        "reproducible_differences": sum(
            1 for branch in branches if branch["reproducible_difference"]
        ),
        "blocked_cases": sum(1 for branch in branches if branch["blocked"]),
        "partial_cases": sum(1 for branch in branches if branch["status"] == "partial"),
        "not_started_cases": sum(
            1 for branch in branches if branch["status"] == "not_started"
        ),
        "outstanding_visual_reviews": sum(
            len(branch["outstanding_visual_reviews"]) for branch in branches
        ),
        "unclassified_findings": sum(1 for branch in branches if branch["unclassified"]),
    }


def build_coverage_report(roots=None, catalog=None):
    """Aggregate local capture artifacts into a coverage/release report.

    Reading is strictly read-only.  ``roots`` may be one path or a list of
    paths; ``None`` uses ``.local-differential/captures``.
    """
    if catalog is None:
        catalog = catalog_document()
    scenarios = catalog["scenarios"]
    by_id = {scenario["id"]: scenario for scenario in scenarios}
    if roots is None:
        roots = [DEFAULT_CAPTURES]
    elif isinstance(roots, (str, Path)):
        roots = [roots]
    roots = [Path(root).expanduser() for root in roots]

    # Track records per (scenario_id, variant)
    captures_by_branch = {}
    ignored = []
    smoke_ignored = 0

    for folder in _discover_captures(roots):
        if _is_smoke(folder):
            smoke_ignored += 1
            ignored.append({"capture": folder.name, "reason": "smoke_not_gameplay"})
            continue

        manifest_doc = None
        manifest_error = None
        manifest_path = folder / "manifest.json"
        if manifest_path.is_file():
            try:
                manifest_doc = _read_json_object(manifest_path, "malformed_manifest")
            except ArtifactError as error:
                manifest_error = error
        else:
            manifest_error = ArtifactError("malformed_manifest", "manifest.json is missing")

        case_doc = None
        case_error = None
        case_path = folder / "case.json"
        if case_path.is_file():
            try:
                case_doc = _parse_case_file(case_path)
            except ArtifactError as error:
                case_error = error

        try:
            bound = _bind_capture(folder, manifest_doc, case_doc, case_error)
        except ArtifactError as error:
            ignored.append({"capture": folder.name, "reason": error.code, "detail": error.detail})
            continue
        if bound is None:
            ignored.append({"capture": folder.name, "reason": "unbound"})
            continue
        scenario, variant = bound
        record = _analyze_bound_capture(
            folder,
            scenario,
            variant,
            case_doc,
            case_error,
            manifest_doc,
            manifest_error,
        )
        captures_by_branch.setdefault((scenario["id"], variant["name"]), []).append(record)

    scenario_records = []
    for scenario in scenarios:
        branches = []
        for variant in scenario["variants"]:
            key = (scenario["id"], variant["name"])
            records = captures_by_branch.get(key, [])
            if records:
                selected = _select_capture(records)
                branch = dict(selected)
                branch["capture_count"] = len(records)
                branch["description"] = variant["description"]
                branch["capture_records"] = [
                    {
                        "capture": record["capture"],
                        "status": record["status"],
                        "covered": record["covered"],
                    }
                    for record in sorted(records, key=lambda item: item["capture"])
                ]
            else:
                branch = _empty_branch(scenario, variant)
                branch["capture_count"] = 0
                branch["capture_records"] = []
            branches.append(branch)
        covered = bool(branches) and all(branch["covered"] for branch in branches)
        validated = bool(branches) and all(
            branch["validated_recording"] for branch in branches
        )
        any_blocked = any(branch["blocked"] for branch in branches)
        if covered:
            scenario_status = "covered"
        elif any_blocked:
            scenario_status = "blocked"
        elif all(branch["status"] == "not_started" for branch in branches):
            scenario_status = "not_started"
        else:
            scenario_status = "partial"
        scenario_record = {
            "id": scenario["id"],
            "phase": scenario["phase"],
            "rollout": scenario["rollout"],
            "first_six_order": scenario["first_six_order"],
            "title": scenario["title"],
            "situation": scenario["situation"],
            "decisive_check": scenario["decisive_check"],
            "setup": scenario["setup"],
            "actors": scenario["actors"],
            "expected_triggers": scenario["expected_triggers"],
            "measured_checks": scenario["measured_checks"],
            "visual_checks": scenario["visual_checks"],
            "dependencies": scenario["dependencies"],
            "extensions": scenario["extensions"],
            "status": scenario_status,
            "covered": covered,
            "validated": validated,
            "blocked": any_blocked,
            "branches": branches,
            "validated_recordings": sum(
                1 for branch in branches if branch["validated_recording"]
            ),
            "repeatable_matches": sum(
                1 for branch in branches if branch["repeatable_match"]
            ),
            "reproducible_differences": sum(
                1 for branch in branches if branch["reproducible_difference"]
            ),
            "blocked_cases": sum(1 for branch in branches if branch["blocked"]),
            "outstanding_visual_reviews": sum(
                len(branch["outstanding_visual_reviews"]) for branch in branches
            ),
            "unclassified_findings": sum(
                1 for branch in branches if branch["unclassified"]
            ),
        }
        scenario_records.append(scenario_record)

    findings = []
    unclassified_findings = []
    blocked_cases = []
    outstanding_reviews = []
    for scenario in scenario_records:
        for branch in scenario["branches"]:
            if branch["reproducible_difference"]:
                findings.append(
                    {
                        "scenario_id": scenario["id"],
                        "variant": branch["variant"],
                        "capture": branch["capture"],
                        "classification": branch["classification"],
                        "summary": branch["classification_summary"],
                        "result": branch["result"],
                        "first_difference": (
                            branch.get("first_difference")
                            if branch.get("first_difference") is not None
                            else None
                        ),
                    }
                )
            if branch["unclassified"]:
                unclassified_findings.append(
                    {
                        "scenario_id": scenario["id"],
                        "variant": branch["variant"],
                        "capture": branch["capture"],
                        "result": branch["result"],
                        "reasons": [
                            reason
                            for reason in branch["reasons"]
                            if "classif" in reason
                        ]
                        or list(branch["reasons"]),
                    }
                )
            if branch["blocked"]:
                blocked_cases.append(
                    {
                        "scenario_id": scenario["id"],
                        "variant": branch["variant"],
                        "capture": branch["capture"],
                        "reasons": list(branch["reasons"]),
                    }
                )
            for review in branch["outstanding_visual_reviews"]:
                outstanding_reviews.append(review)

    proposals = [
        {
            "scenario_id": scenario["id"],
            "phase": scenario["phase"],
            "rollout": scenario["rollout"],
            "title": scenario["title"],
            "status": scenario["status"],
            "setup": scenario["setup"],
            "variants": [branch["variant"] for branch in scenario["branches"]],
            "dependencies": scenario["dependencies"],
            "extensions": scenario["extensions"],
        }
        for scenario in scenario_records
    ]

    # Add the earliest difference from selected captures when available.
    for finding in findings:
        scenario = next(s for s in scenario_records if s["id"] == finding["scenario_id"])
        branch = next(
            b for b in scenario["branches"] if b["variant"] == finding["variant"]
        )
        if branch["result"] == "mismatch" and branch["capture"]:
            # Re-read the first blood report's first difference for display.
            finding["first_difference"] = _first_difference_for_capture(roots, branch["capture"])

    totals = _phase_totals(scenario_records)
    totals.update(
        {
            "catalog_scenarios": len(scenarios),
            "smoke_captures_ignored": smoke_ignored,
            "unbound_captures_ignored": len(ignored) - smoke_ignored,
            "findings": len(findings),
            "classifications": {
                name: sum(1 for item in findings if item["classification"] == name)
                for name in CLASSIFICATIONS
            },
        }
    )
    return {
        "schema": REPORT_SCHEMA,
        "catalog_schema": catalog["schema"],
        "roots": [str(root) for root in roots],
        "totals": totals,
        "per_phase": {
            phase: _phase_totals(scenario_records, phase=phase) for phase in PHASES
        },
        "per_rollout": {
            rollout: _phase_totals(scenario_records, rollout=rollout)
            for rollout in ROLLOUTS
        },
        "first_six": [
            {
                "order": SCENARIOS_BY_ID[id_]["first_six_order"],
                "id": id_,
                "title": SCENARIOS_BY_ID[id_]["title"],
                "status": next(
                    item["status"] for item in scenario_records if item["id"] == id_
                ),
                "covered": next(
                    item["covered"] for item in scenario_records if item["id"] == id_
                ),
            }
            for id_ in sorted(
                FIRST_SIX, key=lambda value: SCENARIOS_BY_ID[value]["first_six_order"]
            )
        ],
        "scenarios": scenario_records,
        "findings": findings,
        "unclassified_findings": unclassified_findings,
        "blocked": blocked_cases,
        "outstanding_visual_reviews": outstanding_reviews,
        "proposals": proposals,
        "ignored_captures": ignored,
    }


def _first_difference_for_capture(roots, capture_name):
    for root in roots:
        root = Path(root).expanduser()
        candidates = [root] if root.name == capture_name else [root / capture_name]
        for candidate in candidates:
            if not candidate.is_dir():
                continue
            blood_dirs = sorted(
                child
                for child in candidate.iterdir()
                if child.is_dir() and child.name.startswith("blood-")
            )
            for blood_dir in blood_dirs:
                report_path = blood_dir / "report.json"
                if not report_path.is_file():
                    continue
                try:
                    report = json.loads(report_path.read_text())
                except Exception:  # noqa: BLE001
                    continue
                differences = report.get("differences")
                if isinstance(differences, list) and differences:
                    return differences[0]
    return None


# ---------------------------------------------------------------------------
# Report renderers


def render_markdown(report):
    """Render a human-readable Markdown coverage report."""
    totals = report["totals"]
    lines = [
        "# Differential coverage report",
        "",
        f"Schema: `{report['schema']}` · capture roots: "
        + ", ".join(f"`{root}`" for root in report["roots"]),
        "",
        "## Totals",
        "",
        "| Metric | Count |",
        "| --- | ---: |",
        f"| Catalog scenarios (counted once) | {totals['scenarios']} |",
        f"| Scenarios fully covered | {totals['scenarios_fully_covered']} |",
        f"| Scenarios with all branches validated | {totals['scenarios_with_validated_recording']} |",
        f"| Validated recordings (required branches) | {totals['validated_recordings']} |",
        f"| Repeatable BloodUO matches | {totals['repeatable_matches']} |",
        f"| Reproducible BloodUO differences (classified) | {totals['reproducible_differences']} |",
        f"| Blocked cases | {totals['blocked_cases']} |",
        f"| Partial cases | {totals['partial_cases']} |",
        f"| Not started cases | {totals['not_started_cases']} |",
        f"| Outstanding visual reviews | {totals['outstanding_visual_reviews']} |",
        f"| Unclassified findings | {totals['unclassified_findings']} |",
        f"| Smoke captures ignored | {totals['smoke_captures_ignored']} |",
        f"| Unbound captures ignored | {totals['unbound_captures_ignored']} |",
        "",
        "## Per-phase breakdown",
        "",
        "| Phase | Scenarios | Fully covered | Validated recordings | Repeatable matches | "
        "Reproducible differences | Blocked | Partial | Outstanding visual reviews |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for phase in PHASES:
        entry = report["per_phase"][phase]
        lines.append(
            f"| {phase} | {entry['scenarios']} | {entry['scenarios_fully_covered']} | "
            f"{entry['validated_recordings']} | {entry['repeatable_matches']} | "
            f"{entry['reproducible_differences']} | {entry['blocked_cases']} | "
            f"{entry['partial_cases']} | {entry['outstanding_visual_reviews']} |"
        )
    lines += [
        "",
        "## Rollout breakdown",
        "",
        "| Rollout | Scenarios | Fully covered | Validated recordings | Repeatable matches | "
        "Reproducible differences | Blocked | Partial | Outstanding visual reviews |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for rollout in ROLLOUTS:
        entry = report["per_rollout"][rollout]
        lines.append(
            f"| {rollout} | {entry['scenarios']} | {entry['scenarios_fully_covered']} | "
            f"{entry['validated_recordings']} | {entry['repeatable_matches']} | "
            f"{entry['reproducible_differences']} | {entry['blocked_cases']} | "
            f"{entry['partial_cases']} | {entry['outstanding_visual_reviews']} |"
        )
    lines += [
        "",
        "## First-six order",
        "",
        "| Order | ID | Situation | Status | Covered |",
        "| ---: | --- | --- | --- | --- |",
    ]
    for item in report["first_six"]:
        lines.append(
            f"| {item['order']} | {item['id']} | {item['title']} | {item['status']} | "
            f"{'yes' if item['covered'] else 'no'} |"
        )
    lines += [
        "",
        "## Scenario coverage",
        "",
        "| ID | Phase | Rollout | Situation | Status | Branches | Validated | Matches | "
        "Differences | Blocked | Reviews |",
        "| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for scenario in report["scenarios"]:
        lines.append(
            f"| {scenario['id']} | {scenario['phase']} | {scenario['rollout']} | "
            f"{scenario['title']} | {scenario['status']} | "
            f"{len(scenario['branches'])} | {scenario['validated_recordings']} | "
            f"{scenario['repeatable_matches']} | {scenario['reproducible_differences']} | "
            f"{scenario['blocked_cases']} | {scenario['outstanding_visual_reviews']} |"
        )
    lines += ["", "## Branch detail", ""]
    for scenario in report["scenarios"]:
        active = [
            branch
            for branch in scenario["branches"]
            if branch["status"] != "not_started" or branch["capture_count"]
        ]
        if not active:
            continue
        lines.append(f"### {scenario['id']} · {scenario['title']}")
        lines.append("")
        lines.append(f"Decisive check: {scenario['decisive_check']}")
        lines.append("")
        for branch in scenario["branches"]:
            lines.append(
                f"- `{branch['variant']}` — **{branch['status']}** "
                f"(capture: `{branch['capture']}`, runs: {branch['blood_runs']}, "
                f"setup: {branch['setup']['status']}, triggers: {branch['triggers']['status']}, "
                f"measured: {len(branch['checks']['measured_evaluated'])}/"
                f"{len(branch['checks']['measured_required'])}, "
                f"visual outstanding: {len(branch['outstanding_visual_reviews'])}, "
                f"classification: {branch['classification']})"
            )
            for reason in branch["reasons"]:
                lines.append(f"  - {reason}")
        lines.append("")
    lines += ["## Findings", ""]
    if report["findings"]:
        lines += [
            "| Scenario | Variant | Capture | Classification | Summary | First difference |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for finding in report["findings"]:
            first = finding.get("first_difference")
            first_text = (
                json.dumps(first, sort_keys=True) if first is not None else ""
            ).replace("|", "\\|")
            lines.append(
                f"| {finding['scenario_id']} | {finding['variant']} | "
                f"{finding['capture']} | {finding['classification']} | "
                f"{(finding.get('summary') or '').replace('|', '/')} | {first_text} |"
            )
    else:
        lines.append("No classified reproducible differences.")
    lines += ["", "### Unclassified findings", ""]
    if report["unclassified_findings"]:
        for item in report["unclassified_findings"]:
            lines.append(
                f"- {item['scenario_id']}/{item['variant']} (`{item['capture']}`, "
                f"result: {item['result']}): " + "; ".join(item["reasons"])
            )
    else:
        lines.append("None.")
    lines += ["", "### Blocked cases", ""]
    if report["blocked"]:
        for item in report["blocked"]:
            lines.append(
                f"- {item['scenario_id']}/{item['variant']} (`{item['capture']}`): "
                + "; ".join(item["reasons"])
            )
    else:
        lines.append("None.")
    lines += ["", "## Outstanding visual reviews", ""]
    if report["outstanding_visual_reviews"]:
        for item in report["outstanding_visual_reviews"]:
            lines.append(
                f"- {item['scenario_id']}/{item['variant']} · `{item['check']}` "
                f"({item['status']})"
            )
    else:
        lines.append("None.")
    lines += ["", "## Proposals and gaps", ""]
    for item in report["proposals"]:
        lines.append(
            f"- **{item['scenario_id']} {item['title']}** ({item['rollout']}, "
            f"{item['status']}) · setup `{item['setup']['selector']}` rev "
            f"{item['setup']['revision']} · variants: {', '.join(item['variants'])}"
        )
        lines.append(f"  - dependencies: {', '.join(item['dependencies'])}")
        for extension in item["extensions"]:
            lines.append(f"  - extension gap: {extension}")
    if report["ignored_captures"]:
        lines += ["", "## Ignored captures", ""]
        for item in report["ignored_captures"]:
            detail = f" — {item['detail']}" if item.get("detail") else ""
            lines.append(f"- `{item['capture']}`: {item['reason']}{detail}")
    lines.append("")
    return "\n".join(lines)


def render_html(report):
    """Render a standalone HTML coverage report."""
    totals = report["totals"]

    def esc(value):
        return html.escape(str(value))

    parts = [
        "<!doctype html>",
        '<meta charset="utf-8">',
        "<title>Differential coverage report</title>",
        "<style>body{font:15px system-ui;margin:3vw;line-height:1.4}"
        "table{border-collapse:collapse;margin:1rem 0;width:100%}"
        "th,td{border:1px solid #ccc;padding:.35rem .5rem;text-align:left;vertical-align:top}"
        "th{background:#f4f4f4}code{font-size:.9em}h2{margin-top:2rem}"
        ".ok{color:#146c2e}.bad{color:#a40000}</style>",
        "<h1>Differential coverage report</h1>",
        f"<p>Schema <code>{esc(report['schema'])}</code> · capture roots: "
        + ", ".join(f"<code>{esc(root)}</code>" for root in report["roots"])
        + "</p>",
        "<h2>Totals</h2>",
        "<table><tr><th>Metric</th><th>Count</th></tr>",
    ]
    for label, key in [
        ("Catalog scenarios (counted once)", "scenarios"),
        ("Scenarios fully covered", "scenarios_fully_covered"),
        ("Scenarios with all branches validated", "scenarios_with_validated_recording"),
        ("Validated recordings (required branches)", "validated_recordings"),
        ("Repeatable BloodUO matches", "repeatable_matches"),
        ("Reproducible BloodUO differences (classified)", "reproducible_differences"),
        ("Blocked cases", "blocked_cases"),
        ("Partial cases", "partial_cases"),
        ("Not started cases", "not_started_cases"),
        ("Outstanding visual reviews", "outstanding_visual_reviews"),
        ("Unclassified findings", "unclassified_findings"),
        ("Smoke captures ignored", "smoke_captures_ignored"),
        ("Unbound captures ignored", "unbound_captures_ignored"),
    ]:
        parts.append(f"<tr><td>{esc(label)}</td><td>{esc(totals[key])}</td></tr>")
    parts.append("</table>")

    parts.append("<h2>Per-phase breakdown</h2>")
    parts.append(
        "<table><tr><th>Phase</th><th>Scenarios</th><th>Fully covered</th>"
        "<th>Validated recordings</th><th>Repeatable matches</th>"
        "<th>Reproducible differences</th><th>Blocked</th><th>Partial</th>"
        "<th>Outstanding visual reviews</th></tr>"
    )
    for phase in PHASES:
        entry = report["per_phase"][phase]
        parts.append(
            "<tr>"
            f"<td>{esc(phase)}</td><td>{entry['scenarios']}</td>"
            f"<td>{entry['scenarios_fully_covered']}</td>"
            f"<td>{entry['validated_recordings']}</td>"
            f"<td>{entry['repeatable_matches']}</td>"
            f"<td>{entry['reproducible_differences']}</td>"
            f"<td>{entry['blocked_cases']}</td><td>{entry['partial_cases']}</td>"
            f"<td>{entry['outstanding_visual_reviews']}</td>"
            "</tr>"
        )
    parts.append("</table>")

    parts.append("<h2>First-six order</h2>")
    parts.append(
        "<table><tr><th>Order</th><th>ID</th><th>Situation</th>"
        "<th>Status</th><th>Covered</th></tr>"
    )
    for item in report["first_six"]:
        parts.append(
            "<tr>"
            f"<td>{item['order']}</td><td>{esc(item['id'])}</td>"
            f"<td>{esc(item['title'])}</td><td>{esc(item['status'])}</td>"
            f"<td>{'yes' if item['covered'] else 'no'}</td>"
            "</tr>"
        )
    parts.append("</table>")

    parts.append("<h2>Scenario coverage</h2>")
    parts.append(
        "<table><tr><th>ID</th><th>Phase</th><th>Rollout</th><th>Situation</th>"
        "<th>Status</th><th>Branches</th><th>Validated</th><th>Matches</th>"
        "<th>Differences</th><th>Blocked</th><th>Reviews</th></tr>"
    )
    for scenario in report["scenarios"]:
        parts.append(
            "<tr>"
            f"<td>{esc(scenario['id'])}</td><td>{esc(scenario['phase'])}</td>"
            f"<td>{esc(scenario['rollout'])}</td><td>{esc(scenario['title'])}</td>"
            f"<td>{esc(scenario['status'])}</td>"
            f"<td>{len(scenario['branches'])}</td>"
            f"<td>{scenario['validated_recordings']}</td>"
            f"<td>{scenario['repeatable_matches']}</td>"
            f"<td>{scenario['reproducible_differences']}</td>"
            f"<td>{scenario['blocked_cases']}</td>"
            f"<td>{scenario['outstanding_visual_reviews']}</td>"
            "</tr>"
        )
    parts.append("</table>")

    parts.append("<h2>Branch detail</h2>")
    for scenario in report["scenarios"]:
        active = [
            branch
            for branch in scenario["branches"]
            if branch["status"] != "not_started" or branch["capture_count"]
        ]
        if not active:
            continue
        parts.append(
            f"<h3>{esc(scenario['id'])} · {esc(scenario['title'])}</h3>"
            f"<p><strong>Decisive check:</strong> {esc(scenario['decisive_check'])}</p>"
            "<ul>"
        )
        for branch in scenario["branches"]:
            reasons = "".join(f"<li>{esc(reason)}</li>" for reason in branch["reasons"])
            parts.append(
                f"<li><code>{esc(branch['variant'])}</code> — "
                f"<strong>{esc(branch['status'])}</strong> "
                f"(capture: {esc(branch['capture'])}, runs: {branch['blood_runs']}, "
                f"setup: {esc(branch['setup']['status'])}, "
                f"triggers: {esc(branch['triggers']['status'])}, "
                f"measured: {len(branch['checks']['measured_evaluated'])}/"
                f"{len(branch['checks']['measured_required'])}, "
                f"visual outstanding: {len(branch['outstanding_visual_reviews'])}, "
                f"classification: {esc(branch['classification'])})"
                + (f"<ul>{reasons}</ul>" if reasons else "")
                + "</li>"
            )
        parts.append("</ul>")

    def render_items(title, items, render):
        parts.append(f"<h2>{esc(title)}</h2>")
        if not items:
            parts.append("<p>None.</p>")
            return
        parts.append("<ul>")
        for item in items:
            parts.append(f"<li>{render(item)}</li>")
        parts.append("</ul>")

    render_items(
        "Findings",
        report["findings"],
        lambda item: (
            f"{esc(item['scenario_id'])}/{esc(item['variant'])} "
            f"({esc(item['capture'])}) — <strong>{esc(item['classification'])}</strong>"
            + (f": {esc(item['summary'])}" if item.get("summary") else "")
            + (
                f" · first difference: <code>{esc(json.dumps(item['first_difference'], sort_keys=True))}</code>"
                if item.get("first_difference") is not None
                else ""
            )
        ),
    )
    render_items(
        "Unclassified findings",
        report["unclassified_findings"],
        lambda item: (
            f"{esc(item['scenario_id'])}/{esc(item['variant'])} "
            f"({esc(item['capture'])}, result: {esc(item['result'])}): "
            + esc("; ".join(item["reasons"]))
        ),
    )
    render_items(
        "Blocked cases",
        report["blocked"],
        lambda item: (
            f"{esc(item['scenario_id'])}/{esc(item['variant'])} "
            f"({esc(item['capture'])}): " + esc("; ".join(item["reasons"]))
        ),
    )
    render_items(
        "Outstanding visual reviews",
        report["outstanding_visual_reviews"],
        lambda item: (
            f"{esc(item['scenario_id'])}/{esc(item['variant'])} · "
            f"<code>{esc(item['check'])}</code> ({esc(item['status'])})"
        ),
    )
    parts.append("<h2>Proposals and gaps</h2><ul>")
    for item in report["proposals"]:
        parts.append(
            f"<li><strong>{esc(item['scenario_id'])} {esc(item['title'])}</strong> "
            f"({esc(item['rollout'])}, {esc(item['status'])}) · setup "
            f"<code>{esc(item['setup']['selector'])}</code> rev "
            f"{item['setup']['revision']} · variants: {esc(', '.join(item['variants']))}"
            f"<br>dependencies: {esc(', '.join(item['dependencies']))}"
            + "".join(f"<br>extension gap: {esc(extension)}" for extension in item["extensions"])
            + "</li>"
        )
    parts.append("</ul>")
    render_items(
        "Ignored captures",
        report["ignored_captures"],
        lambda item: (
            f"<code>{esc(item['capture'])}</code>: {esc(item['reason'])}"
            + (f" — {esc(item['detail'])}" if item.get("detail") else "")
        ),
    )
    return "\n".join(parts) + "\n"


def write_reports(report, *, json_path=None, markdown_path=None, html_path=None):
    """Write any requested report outputs to explicit paths."""
    written = {}
    if json_path is not None:
        path = Path(json_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        )
        written["json"] = str(path)
    if markdown_path is not None:
        path = Path(markdown_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render_markdown(report))
        written["markdown"] = str(path)
    if html_path is not None:
        path = Path(html_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render_html(report))
        written["html"] = str(path)
    return written


# ---------------------------------------------------------------------------
# CLI


def build_parser():
    parser = argparse.ArgumentParser(
        prog="catalog.py",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command", required=True)

    catalog_cmd = sub.add_parser(
        "catalog", help="print the scenario catalog as JSON"
    )
    catalog_cmd.add_argument(
        "--json", dest="json_path", metavar="PATH", help="write catalog JSON to PATH"
    )

    report_cmd = sub.add_parser(
        "report",
        help="aggregate local captures into JSON/Markdown/HTML coverage reports",
    )
    report_cmd.add_argument(
        "--captures",
        nargs="+",
        metavar="DIR",
        help=(
            "capture root directories (read-only); default "
            ".local-differential/captures"
        ),
    )
    report_cmd.add_argument(
        "--json", dest="json_path", metavar="PATH", help="write machine-readable JSON report"
    )
    report_cmd.add_argument(
        "--markdown", dest="markdown_path", metavar="PATH", help="write Markdown report"
    )
    report_cmd.add_argument(
        "--html", dest="html_path", metavar="PATH", help="write HTML report"
    )
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "catalog":
        document = catalog_document()
        text = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
        if args.json_path:
            path = Path(args.json_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        else:
            sys.stdout.write(text)
        return 0

    if args.command == "report":
        roots = args.captures or [DEFAULT_CAPTURES]
        try:
            report = build_coverage_report(roots)
        except ValueError as error:
            print(f"Blocked — {error}", file=sys.stderr)
            return 2
        if args.json_path or args.markdown_path or args.html_path:
            write_reports(
                report,
                json_path=args.json_path,
                markdown_path=args.markdown_path,
                html_path=args.html_path,
            )
        else:
            sys.stdout.write(
                json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
            )
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
