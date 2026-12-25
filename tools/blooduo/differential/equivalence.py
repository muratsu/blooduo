"""Equivalence preconditions checked before comparing two clients.

Distinguishes fixture/setup/timing mismatches from gameplay so a missing
reference, stale fixture or failed setup can never be reported as parity.
"""

from __future__ import annotations

from typing import Any

REQUIRED_METADATA = (
    "assets",
    "protocol",
    "viewport",
    "scale",
    "zoom",
    "animation_phase",
    "initial_scene",
    "initial_pick",
    "source_revision",
    "fixture_digest",
    "setup",
)

EQUIVALENCE_FIELDS = (
    "assets",
    "protocol",
    "viewport",
    "scale",
    "zoom",
    "animation_phase",
    "initial_scene",
    "initial_pick",
)

TIMING_FIELDS = {"animation_phase"}


def _expected_initial_pick(bundle: dict) -> str | None:
    for check in bundle.get("checks") or []:
        if check.get("checkpoint") == "start" and check.get("op") == "pick":
            return check.get("expected")
    return None


def verify_equivalence(
    left_meta: dict | None,
    right_meta: dict | None,
    bundle: dict,
    *,
    reference_revision: str | None = None,
    left_client: str = "blood",
    right_client: str = "classicuo",
) -> dict:
    issues: list[dict] = []
    manifest = bundle.get("manifest") or {}
    case_id = bundle.get("case_id")
    digest = bundle.get("fixture_digest")
    expected_pick = _expected_initial_pick(bundle)

    def issue(code: str, field: str, *, issue_class: str, left=None, right=None, detail=None, blocks="parity"):
        row = {
            "code": code,
            "field": field,
            "class": issue_class,
            "left": left,
            "right": right,
            "blocks": blocks,
        }
        if detail:
            row["detail"] = detail
        issues.append(row)

    if not isinstance(left_meta, dict) or not left_meta:
        issue("MISSING_METADATA", "metadata", issue_class="setup", left=None, right="present", detail=f"{left_client} metadata missing")
    if not isinstance(right_meta, dict) or not right_meta:
        issue("MISSING_REFERENCE_METADATA", "metadata", issue_class="setup", left="present", right=None, detail=f"{right_client} reference metadata missing")
    if not left_meta or not right_meta:
        return {
            "version": 1,
            "case_id": case_id,
            "equivalent": False,
            "verified": False,
            "issues": issues,
            "blocked_checks": ["*"],
            "reason": issues[0]["code"],
        }

    for field in REQUIRED_METADATA:
        if field not in left_meta:
            issue("MISSING_METADATA", field, issue_class="setup", left=None, right=right_meta.get(field), detail=f"{left_client} missing {field}")
        if field not in right_meta:
            issue("MISSING_REFERENCE_METADATA", field, issue_class="setup", left=left_meta.get(field), right=None, detail=f"{right_client} missing {field}")

    # Setup status: failed setup never parity.
    for side, meta in ((left_client, left_meta), (right_client, right_meta)):
        setup = meta.get("setup")
        if setup is not None and setup != "ok":
            issue("SETUP_FAILED", "setup", issue_class="setup", left=left_meta.get("setup"), right=right_meta.get("setup"), detail=f"{side} setup status {setup!r}")

    # Fixture digest must match the canonical bundle both sides and a saved reference.
    for side, meta in ((left_client, left_meta), (right_client, right_meta)):
        got = meta.get("fixture_digest")
        if got != digest:
            issue(
                "STALE_FIXTURE",
                "fixture_digest",
                issue_class="fixture",
                left=left_meta.get("fixture_digest"),
                right=right_meta.get("fixture_digest"),
                detail=f"{side} digest {got!r} != bundle {digest!r}",
            )

    # Reference source revision must match what the reviewer recorded.
    ref_rev = reference_revision or right_meta.get("expected_source_revision")
    if ref_rev is not None and right_meta.get("source_revision") != ref_rev:
        issue(
            "STALE_REFERENCE",
            "source_revision",
            issue_class="reference",
            left=left_meta.get("source_revision"),
            right=right_meta.get("source_revision"),
            detail=f"reference revision {right_meta.get('source_revision')!r} != expected {ref_rev!r}",
        )
    if not right_meta.get("source_revision"):
        issue("MISSING_REFERENCE_REVISION", "source_revision", issue_class="reference", right=right_meta.get("source_revision"))
    if not left_meta.get("source_revision"):
        issue("MISSING_CLIENT_REVISION", "source_revision", issue_class="setup", left=left_meta.get("source_revision"))

    # Shared metadata equivalence.
    for field in EQUIVALENCE_FIELDS:
        lv, rv = left_meta.get(field), right_meta.get(field)
        if lv is None or rv is None:
            continue  # missing already reported above
        if lv != rv:
            issue_class = "timing" if field in TIMING_FIELDS else "fixture"
            issue(
                "TIMING_MISMATCH" if field in TIMING_FIELDS else "METADATA_MISMATCH",
                field,
                issue_class=issue_class,
                left=lv,
                right=rv,
                blocks="timing" if field in TIMING_FIELDS else "parity",
            )

    # Viewport/scale/zoom must also match the bundle manifest.
    for side, meta in ((left_client, left_meta), (right_client, right_meta)):
        viewport = meta.get("viewport")
        if isinstance(viewport, dict):
            if viewport.get("width") != manifest.get("width") or viewport.get("height") != manifest.get("height"):
                issue(
                    "VIEWPORT_MISMATCH",
                    "viewport",
                    issue_class="fixture",
                    left=viewport,
                    right={"width": manifest.get("width"), "height": manifest.get("height")},
                    detail=f"{side} viewport does not match manifest",
                )
        if meta.get("scale") is not None and meta.get("scale") != manifest.get("backing_scale"):
            issue("SCALE_MISMATCH", "scale", issue_class="fixture", left=meta.get("scale"), right=manifest.get("backing_scale"), detail=f"{side} scale != manifest")
        if meta.get("zoom") is not None and meta.get("zoom") != manifest.get("zoom"):
            issue("ZOOM_MISMATCH", "zoom", issue_class="fixture", left=meta.get("zoom"), right=manifest.get("zoom"), detail=f"{side} zoom != manifest")

    # Initial pick must match the bundle start precondition and each other.
    for side, meta in ((left_client, left_meta), (right_client, right_meta)):
        pick = meta.get("initial_pick")
        if expected_pick is not None and pick != expected_pick:
            issue(
                "INITIAL_PICK_MISMATCH",
                "initial_pick",
                issue_class="fixture",
                left=pick,
                right=expected_pick,
                detail=f"{side} initial pick does not match start precondition",
            )
    if left_meta.get("initial_scene") != right_meta.get("initial_scene") and "initial_scene" in left_meta and "initial_scene" in right_meta:
        issue("INITIAL_SCENE_MISMATCH", "initial_scene", issue_class="fixture", left=left_meta.get("initial_scene"), right=right_meta.get("initial_scene"))

    blocking = [row for row in issues if row.get("blocks") != "timing"]
    timing_issues = [row for row in issues if row.get("blocks") == "timing"]
    equivalent = not issues
    blocked_checks = ["*"] if blocking else []
    if not blocking and timing_issues:
        blocked_checks = ["timing-sensitive"]
    return {
        "version": 1,
        "case_id": case_id,
        "equivalent": equivalent,
        "verified": equivalent,
        "issues": issues,
        "blocked_checks": blocked_checks,
        "reason": issues[0]["code"] if issues else None,
    }
