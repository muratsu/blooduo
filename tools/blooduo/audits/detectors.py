"""Pure visual/interaction detectors used by the gameplay audits.

All tolerances are explicit here.  Stable offline comparisons default to exact
(threshold=0, allow_pixels=0); procedural checks derive their expected geometry
from live UI nodes captured in the same checkpoint frame.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw

# Health bars: classic GumpPicWithWidth graphic 0x0806 has a 3px transparent
# margin on both ends of its 109x8 texture.  This was measured from the local
# asset in a full/half/zero sweep and is documented in the audit README.
HEALTH_TRACK_GRAPHIC = 0x0806
HEALTH_FILL_INSET = 3
HEALTH_BLUE_MIN_R = 20
HEALTH_BLUE_MIN_G = 10
HEALTH_BLUE_MIN_B = 50

# Gold 0x0EED held-item preview: actual art is 4x3 px near the pointer; the
# valid/invalid badge occupies pointer+(12,10)..+(24,22).  Exclude the badge
# with a 1px margin and require at least 4 non-badge preview pixels near pointer.
ITEM_BADGE_OFFSET = (12, 10)
ITEM_BADGE_SIZE = (13, 13)
ITEM_BADGE_MARGIN = 1
ITEM_PREVIEW_ROI_RADIUS = 24
ITEM_PREVIEW_MIN_PIXELS = 4
ITEM_PREVIEW_MAX_CENTER_DISTANCE = 12.0

# Chat input row background is (0,0,0,128); glyphs are colored opaque pixels
# and the caret is a bright 1x12 column.  These criteria are documented in the
# README with the observed pixel counts (glyphs=296, caret=12).
CHAT_MIN_GLYPHS = 20
CHAT_MIN_CARET_PIXELS = 4


class DetectorError(Exception):
    def __init__(self, code: str, **details):
        super().__init__(code)
        self.data = {"code": code, **details}


@dataclass
class Outcome:
    status: str
    expected: Any = None
    actual: Any = None
    evidence: list[str] = field(default_factory=list)
    detail: str | None = None
    reason: str | None = None

    def as_result(self, **base) -> dict:
        row = {
            **base,
            "status": self.status,
            "expected": self.expected,
            "actual": self.actual,
        }
        if self.detail:
            row["detail"] = self.detail
        if self.reason:
            row["reason"] = self.reason
        if self.evidence:
            row["evidence"] = list(dict.fromkeys([*base.get("evidence", []), *self.evidence]))
        return row


def load_rgba(path: str | Path) -> Image.Image:
    with Image.open(path) as image:
        return image.convert("RGBA")


def rect_box(rect) -> tuple[int, int, int, int]:
    if not isinstance(rect, (list, tuple)) or len(rect) != 4:
        raise DetectorError("INVALID_RECT", rect=rect)
    x, y, w, h = rect
    if any(type(v) is not int for v in rect) or w <= 0 or h <= 0:
        raise DetectorError("INVALID_RECT", rect=rect)
    return x, y, x + w, y + h


def crop_rect(image: Image.Image, rect) -> Image.Image:
    x, y, right, bottom = rect_box(rect)
    return image.crop((max(0, x), max(0, y), min(image.width, right), min(image.height, bottom)))


def contains_rect(outer, inner, margin: int = 0) -> bool:
    ox, oy, ow, oh = outer
    ix, iy, iw, ih = inner
    return (
        ix >= ox + margin
        and iy >= oy + margin
        and ix + iw <= ox + ow - margin
        and iy + ih <= oy + oh - margin
    )


def intersects(a, b) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return ax < bx + bw and ax + aw > bx and ay < by + bh and ay + ah > by


# ── Health bar fill ─────────────────────────────────────────────────────────


def blue_fill_pixel(pixel) -> bool:
    r, g, b, a = pixel
    return (
        a > 0
        and b >= r + HEALTH_BLUE_MIN_R
        and b >= g + HEALTH_BLUE_MIN_G
        and b >= HEALTH_BLUE_MIN_B
    )


def expected_health_fill_columns(
    max_hits: int, hits: int, track_width: int, interior_width: int
) -> tuple[int, int]:
    """Mirror health_bar_calculate_percents (Blood health_bar_gump.blood:252)."""
    if max_hits <= 0 or track_width <= 0:
        return 0, 0
    percent = hits * 100 // max_hits
    clamped = min(100, percent)
    if clamped > 1:
        percent_px = track_width * clamped // 100
    else:
        percent_px = clamped
    visible = int(round(interior_width * percent_px / track_width))
    return percent_px, visible


def measure_health_fill(
    image: Image.Image, track_rect, inset: int = HEALTH_FILL_INSET
) -> dict:
    x, y, w, h = track_rect
    if inset * 2 >= w:
        raise DetectorError("INVALID_INSET", inset=inset, rect=list(track_rect))
    if x < 0 or y < 0 or x + w > image.width or y + h > image.height:
        raise DetectorError("TRACK_OUT_OF_BOUNDS", rect=list(track_rect), size=list(image.size))
    interior_start = x + inset
    interior_end = x + w - inset
    fill_cols: list[int] = []
    outside_cols: list[int] = []
    fill_pixels = 0
    for cx in range(x, x + w):
        column_has = False
        for cy in range(y, y + h):
            if blue_fill_pixel(image.getpixel((cx, cy))):
                column_has = True
                fill_pixels += 1
        if column_has:
            if interior_start <= cx < interior_end:
                fill_cols.append(cx)
            else:
                outside_cols.append(cx)
    interior_width = interior_end - interior_start
    contiguous = bool(fill_cols) and fill_cols == list(range(fill_cols[0], fill_cols[-1] + 1))
    if not fill_cols:
        contiguous = True
    starts_at_left = (not fill_cols) or fill_cols[0] == interior_start
    clipped = not outside_cols and (not fill_cols or fill_cols[-1] < interior_end)
    return {
        "track_rect": list(track_rect),
        "interior_rect": [interior_start, y, interior_width, h],
        "inset": inset,
        "columns": len(fill_cols),
        "first_column": fill_cols[0] if fill_cols else None,
        "last_column": fill_cols[-1] if fill_cols else None,
        "contiguous": contiguous,
        "starts_at_left": starts_at_left,
        "clipped": clipped,
        "outside_columns": outside_cols,
        "fill_pixels": fill_pixels,
    }


def detect_health_fill(
    image: Image.Image,
    track_rect,
    max_hits: int,
    hits: int,
    tolerance: int = 0,
    inset: int = HEALTH_FILL_INSET,
) -> Outcome:
    x, y, w, h = track_rect
    measured = measure_health_fill(image, track_rect, inset)
    interior_width = measured["interior_rect"][2]
    percent_px, expected_cols = expected_health_fill_columns(
        max_hits, hits, w, interior_width
    )
    expected = {
        "hits": hits,
        "max_hits": max_hits,
        "track_rect": list(track_rect),
        "interior_rect": measured["interior_rect"],
        "inset": inset,
        "percent_px": percent_px,
        "fill_columns": expected_cols,
        "direction": "left-to-right",
        "clipped_to_track": True,
        "tolerance_columns": tolerance,
    }
    actual = {
        "columns": measured["columns"],
        "first_column": measured["first_column"],
        "last_column": measured["last_column"],
        "contiguous": measured["contiguous"],
        "starts_at_left": measured["starts_at_left"],
        "clipped": measured["clipped"],
        "outside_columns": measured["outside_columns"],
        "fill_pixels": measured["fill_pixels"],
    }
    problems = []
    if abs(measured["columns"] - expected_cols) > tolerance:
        problems.append("fill_length")
    if not measured["contiguous"]:
        problems.append("not_contiguous")
    if expected_cols > 0 and not measured["starts_at_left"]:
        problems.append("wrong_direction")
    if not measured["clipped"]:
        problems.append("not_clipped")
    if expected_cols == 0 and (measured["columns"] != 0 or measured["fill_pixels"] != 0):
        problems.append("old_fill_remains")
    status = "pass" if not problems else "fail"
    return Outcome(
        status=status,
        expected=expected,
        actual={**actual, "problems": problems},
        detail=None if not problems else ",".join(problems),
    )


def health_evidence_images(
    actual_image: Image.Image, track_rect, max_hits: int, hits: int, inset: int = HEALTH_FILL_INSET
) -> dict[str, Image.Image]:
    """Procedural expected/actual/diff crops for a health fill check."""
    x, y, w, h = track_rect
    pad = 4
    box = (max(0, x - pad), max(0, y - pad), min(actual_image.width, x + w + pad), min(actual_image.height, y + h + pad))
    actual = actual_image.crop(box).convert("RGBA")
    expected = Image.new("RGBA", actual.size, (24, 24, 24, 255))
    draw = ImageDraw.Draw(expected)
    ox, oy = box[0], box[1]
    track_local = (x - ox, y - oy, w, h)
    draw.rectangle(
        (track_local[0], track_local[1], track_local[0] + w - 1, track_local[1] + h - 1),
        outline=(220, 220, 220, 255),
    )
    interior_width = w - 2 * inset
    _, expected_cols = expected_health_fill_columns(max_hits, hits, w, interior_width)
    if expected_cols > 0:
        draw.rectangle(
            (
                x + inset - ox,
                y - oy,
                x + inset + expected_cols - 1 - ox,
                y + h - 1 - oy,
            ),
            fill=(49, 98, 156, 255),
        )
    diff = Image.new("RGBA", actual.size, (0, 0, 0, 255))
    ddraw = ImageDraw.Draw(diff)
    filled = set()
    for cx in range(x, x + w):
        for cy in range(y, y + h):
            if blue_fill_pixel(actual_image.getpixel((cx, cy))):
                filled.add(cx)
                break
    expected_set = set(range(x + inset, x + inset + expected_cols))
    for cx in range(x, x + w):
        col_actual = cx in filled
        col_expected = cx in expected_set
        if col_actual == col_expected:
            continue
        for cy in range(y, y + h):
            ddraw.point((cx - ox, cy - oy), fill=(255, 48, 48, 255))
    return {"expected": expected, "actual": actual, "diff": diff}


# ── Held item preview ───────────────────────────────────────────────────────


def badge_rect(pointer) -> list[int]:
    px, py = pointer
    ox, oy = ITEM_BADGE_OFFSET
    bw, bh = ITEM_BADGE_SIZE
    m = ITEM_BADGE_MARGIN
    return [px + ox - m, py + oy - m, bw + 2 * m, bh + 2 * m]


def measure_held_item(
    ui_image: Image.Image,
    pointer,
    roi_radius: int = ITEM_PREVIEW_ROI_RADIUS,
    exclude_badge: bool = True,
) -> dict:
    px, py = pointer
    left = max(0, px - roi_radius)
    top = max(0, py - roi_radius)
    right = min(ui_image.width, px + roi_radius + 1)
    bottom = min(ui_image.height, py + roi_radius + 1)
    bx, by, bw, bh = badge_rect(pointer)
    badge = (bx, by, bx + bw, by + bh)
    pixels = []
    badge_pixels = 0
    for cy in range(top, bottom):
        for cx in range(left, right):
            a = ui_image.getpixel((cx, cy))[3]
            if a <= 0:
                continue
            in_badge = badge[0] <= cx < badge[2] and badge[1] <= cy < badge[3]
            if in_badge:
                badge_pixels += 1
                if exclude_badge:
                    continue
            pixels.append((cx, cy))
    bbox = None
    centroid = None
    distance = None
    if pixels:
        xs = [p[0] for p in pixels]
        ys = [p[1] for p in pixels]
        bbox = [min(xs), min(ys), max(xs), max(ys)]
        centroid = [round(sum(xs) / len(xs), 2), round(sum(ys) / len(ys), 2)]
        distance = round(((centroid[0] - px) ** 2 + (centroid[1] - py) ** 2) ** 0.5, 2)
    return {
        "pointer": list(pointer),
        "roi": [left, top, right - left, bottom - top],
        "badge_excluded_rect": badge,
        "exclude_badge": exclude_badge,
        "pixels": len(pixels),
        "badge_pixels": badge_pixels,
        "bbox": bbox,
        "centroid": centroid,
        "centroid_distance": distance,
    }


def detect_item_preview(
    ui_image: Image.Image,
    pointer,
    min_pixels: int = ITEM_PREVIEW_MIN_PIXELS,
    max_centroid_distance: float = ITEM_PREVIEW_MAX_CENTER_DISTANCE,
) -> Outcome:
    measured = measure_held_item(ui_image, pointer, exclude_badge=True)
    expected = {
        "pointer": list(pointer),
        "exclude_badge_rect": badge_rect(pointer),
        "min_item_pixels": min_pixels,
        "max_centroid_distance": max_centroid_distance,
        "roi_radius": ITEM_PREVIEW_ROI_RADIUS,
    }
    actual = {**measured}
    problems = []
    if measured["pixels"] < min_pixels:
        problems.append("item_graphic_missing")
    if measured["centroid_distance"] is None or measured["centroid_distance"] > max_centroid_distance:
        problems.append("item_not_at_pointer")
    status = "pass" if not problems else "fail"
    return Outcome(
        status=status,
        expected=expected,
        actual={**actual, "problems": problems},
        detail=None if not problems else ",".join(problems),
    )


# ── Chat input ──────────────────────────────────────────────────────────────


def _chat_background(pixel) -> bool:
    r, g, b, a = pixel
    if a == 0:
        return True
    return a <= 160 and r <= 8 and g <= 8 and b <= 8


def _chat_caret(pixel) -> bool:
    r, g, b, a = pixel
    return a > 0 and r > 230 and g > 230 and b > 230


def measure_chat_region(ui_image: Image.Image, textbox_rect) -> dict:
    x, y, w, h = textbox_rect
    x0, y0, x1, y1 = max(0, x), max(0, y), min(ui_image.width, x + w), min(ui_image.height, y + h)
    non_bg = []
    glyphs = []
    caret = []
    alpha_pixels = 0
    for cy in range(y0, y1):
        for cx in range(x0, x1):
            pixel = ui_image.getpixel((cx, cy))
            if pixel[3] > 0:
                alpha_pixels += 1
            if _chat_background(pixel):
                continue
            non_bg.append((cx, cy))
            if _chat_caret(pixel):
                caret.append((cx, cy))
            else:
                glyphs.append((cx, cy))

    def bbox(points):
        if not points:
            return None
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        return [min(xs), min(ys), max(xs), max(ys)]

    return {
        "textbox_rect": list(textbox_rect),
        "alpha_pixels": alpha_pixels,
        "non_background_pixels": len(non_bg),
        "glyph_pixels": len(glyphs),
        "caret_pixels": len(caret),
        "glyph_bbox": bbox(glyphs),
        "caret_bbox": bbox(caret),
        "content_bbox": bbox(non_bg),
        "inside_input": all(x <= p[0] < x + w and y <= p[1] < y + h for p in non_bg),
    }


def detect_chat_glyphs(
    typed_ui: Image.Image,
    focused_ui: Image.Image,
    textbox_rect,
    min_glyphs: int = CHAT_MIN_GLYPHS,
    min_caret: int = CHAT_MIN_CARET_PIXELS,
) -> Outcome:
    typed = measure_chat_region(typed_ui, textbox_rect)
    focused = measure_chat_region(focused_ui, textbox_rect)
    x, y, w, h = textbox_rect
    box = (x, y, x + w, y + h)
    diff = ImageChops.difference(crop_rect(typed_ui, textbox_rect), crop_rect(focused_ui, textbox_rect))
    changed = 0
    diff_bbox = None
    for cy in range(diff.height):
        for cx in range(diff.width):
            if diff.getpixel((cx, cy)) != (0, 0, 0, 0):
                changed += 1
    if changed:
        bbox = diff.getbbox()
        diff_bbox = [bbox[0] + x, bbox[1] + y, bbox[2] + x, bbox[3] + y]
    expected = {
        "textbox_rect": list(textbox_rect),
        "visible_glyph_pixels": f">={min_glyphs}",
        "caret_pixels": f">={min_caret}",
        "content_inside_input": True,
        "baseline_glyphs_before_typing": 0,
    }
    actual = {
        "typed": typed,
        "focused": focused,
        "changed_pixels_vs_focused": changed,
        "changed_bbox": diff_bbox,
    }
    problems = []
    if typed["glyph_pixels"] < min_glyphs:
        problems.append("glyphs_not_visible")
    if focused["glyph_pixels"] != 0:
        problems.append("baseline_had_glyphs")
    if not typed["inside_input"] or not focused["inside_input"]:
        problems.append("content_outside_input")
    if typed["caret_pixels"] < min_caret or focused["caret_pixels"] < min_caret:
        problems.append("caret_missing")
    if changed < min_glyphs:
        problems.append("glyph_change_missing")
    if diff_bbox is not None and not contains_rect(list(textbox_rect), [diff_bbox[0], diff_bbox[1], diff_bbox[2] - diff_bbox[0] + 1, diff_bbox[3] - diff_bbox[1] + 1]):
        problems.append("glyphs_outside_input")
    status = "pass" if not problems else "fail"
    return Outcome(
        status=status,
        expected=expected,
        actual={**actual, "problems": problems},
        detail=None if not problems else ",".join(problems),
    )


def detect_chat_caret(ui_image: Image.Image, textbox_rect, min_caret: int = CHAT_MIN_CARET_PIXELS) -> Outcome:
    measured = measure_chat_region(ui_image, textbox_rect)
    expected = {"textbox_rect": list(textbox_rect), "caret_pixels": f">={min_caret}", "inside_input": True}
    problems = []
    if measured["caret_pixels"] < min_caret:
        problems.append("caret_missing")
    if not measured["inside_input"]:
        problems.append("caret_outside_input")
    status = "pass" if not problems else "fail"
    return Outcome(
        status=status,
        expected=expected,
        actual={**measured, "problems": problems},
        detail=None if not problems else ",".join(problems),
    )


def detect_chat_cleared(ui_image: Image.Image, textbox_rect) -> Outcome:
    measured = measure_chat_region(ui_image, textbox_rect)
    expected = {"textbox_rect": list(textbox_rect), "alpha_pixels": 0, "non_background_pixels": 0}
    problems = []
    if measured["alpha_pixels"] != 0 or measured["non_background_pixels"] != 0:
        problems.append("focus_feedback_remains")
    if measured["glyph_pixels"] != 0 or measured["caret_pixels"] != 0:
        problems.append("glyph_or_caret_remains")
    status = "pass" if not problems else "fail"
    return Outcome(
        status=status,
        expected=expected,
        actual={**measured, "problems": problems},
        detail=None if not problems else ",".join(problems),
    )


# ── Target feedback ─────────────────────────────────────────────────────────


# Presentation crosshair arms (cursor_ui.blood ses_draw_target) for d in
# [-16, 10]: 7x2 horizontal bars and 2x7 vertical bars around the pointer.
CROSSHAIR_ARMS = (
    (-16, -1, 7, 2),
    (10, -1, 7, 2),
    (-1, -16, 2, 7),
    (-1, 10, 2, 7),
)


def measure_target_crosshair(ui_image: Image.Image, pointer) -> dict:
    px, py = pointer
    radius = 20
    left, top = max(0, px - radius), max(0, py - radius)
    right, bottom = min(ui_image.width, px + radius + 1), min(ui_image.height, py + radius + 1)
    nonzero = 0
    for cy in range(top, bottom):
        for cx in range(left, right):
            if ui_image.getpixel((cx, cy))[3] > 0:
                nonzero += 1
    arms = []
    for dx, dy, w, h in CROSSHAIR_ARMS:
        arm_pixels = 0
        for cy in range(py + dy, py + dy + h):
            for cx in range(px + dx, px + dx + w):
                if 0 <= cx < ui_image.width and 0 <= cy < ui_image.height:
                    if ui_image.getpixel((cx, cy))[3] > 0:
                        arm_pixels += 1
        arms.append(arm_pixels)
    return {
        "pointer": [px, py],
        "roi": [left, top, right - left, bottom - top],
        "nonzero_alpha_pixels": nonzero,
        "arm_pixels": arms,
        "arms_present": sum(1 for value in arms if value > 0),
    }


def detect_target_crosshair(ui_image: Image.Image, pointer, expected_present: bool = True) -> Outcome:
    measured = measure_target_crosshair(ui_image, pointer)
    expected = {
        "pointer": list(pointer),
        "crosshair_present": expected_present,
        "arms": len(CROSSHAIR_ARMS),
    }
    if expected_present:
        problems = []
        if measured["arms_present"] < 3:
            problems.append("crosshair_arms_missing")
        if measured["nonzero_alpha_pixels"] == 0:
            problems.append("no_feedback_pixels")
    else:
        problems = []
        if measured["nonzero_alpha_pixels"] != 0:
            problems.append("feedback_remains")
        if measured["arms_present"] != 0:
            problems.append("crosshair_remains")
    status = "pass" if not problems else "fail"
    return Outcome(
        status=status,
        expected=expected,
        actual={**measured, "problems": problems},
        detail=None if not problems else ",".join(problems),
    )


# ── Independent probe expectations ──────────────────────────────────────────


def check_probe_expectations(probes: list[dict], expectations: list[dict]) -> Outcome:
    """Compare observed hit recipients with independently specified fixtures.

    Each expectation keys a point by (x, y) and may assert:
      ui_none, ui_key_prefix, world_serial (int, 0 for ground), ui_alpha (min/max),
      world_not_serial.
    """
    by_point = {(p["x"], p["y"]): p for p in probes}
    mismatches = []
    actual_rows = []
    for exp in expectations:
        point = (exp["x"], exp["y"])
        probe = by_point.get(point)
        if probe is None:
            mismatches.append({"point": list(point), "problem": "probe_missing"})
            continue
        problems = []
        if exp.get("ui_none") and probe.get("ui_key"):
            problems.append("expected_no_ui")
        if "ui_key_prefix" in exp:
            key = probe.get("ui_key") or ""
            if not key.startswith(exp["ui_key_prefix"]):
                problems.append("wrong_ui_recipient")
        if "world_serial" in exp and probe.get("world_serial") != exp["world_serial"]:
            problems.append("wrong_world_recipient")
        if "world_not_serial" in exp:
            forbidden = exp["world_not_serial"]
            if isinstance(forbidden, list):
                if probe.get("world_serial") in forbidden:
                    problems.append("forbidden_world_recipient")
            elif probe.get("world_serial") == forbidden:
                problems.append("forbidden_world_recipient")
        if "ui_alpha_min" in exp and probe.get("ui_alpha", 0) < exp["ui_alpha_min"]:
            problems.append("ui_pixel_not_opaque")
        if "ui_alpha_max" in exp and probe.get("ui_alpha", 0) > exp["ui_alpha_max"]:
            problems.append("ui_pixel_not_transparent")
        actual_rows.append({**probe, "expected": exp, "problems": problems})
        if problems:
            mismatches.append({"point": list(point), "problems": problems})
    status = "pass" if not mismatches else "fail"
    return Outcome(
        status=status,
        expected={"expectations": expectations},
        actual={"probes": actual_rows, "mismatches": mismatches},
        detail=None if not mismatches else f"{len(mismatches)} probe mismatch(es)",
    )


def shift_probe_map(probes: list[dict], dx: int, dy: int = 0) -> list[dict]:
    """Seed helper: simulate a hit region shifted by (dx, dy)."""
    shifted = []
    for probe in probes:
        moved = dict(probe)
        moved["x"] = probe["x"] + dx
        moved["y"] = probe["y"] + dy
        shifted.append(moved)
    return shifted


# ── Exact baseline compare / masks / noise ──────────────────────────────────


def validate_masks(masks, size, subject_rect=None):
    if not isinstance(masks, (list, tuple)) or len(masks) > 256:
        raise DetectorError("INVALID_MASK")
    if not masks:
        return
    width, height = size
    covered = Image.new("1", size)
    draw = ImageDraw.Draw(covered)
    for rect in masks:
        if (
            not isinstance(rect, (list, tuple))
            or len(rect) != 4
            or any(type(v) is not int for v in rect)
            or min(rect[2:]) <= 0
            or rect[0] < 0
            or rect[1] < 0
            or rect[0] + rect[2] > width
            or rect[1] + rect[3] > height
        ):
            raise DetectorError("INVALID_MASK", rect=list(rect) if isinstance(rect, (list, tuple)) else rect)
        if subject_rect is not None and intersects(rect, subject_rect):
            raise DetectorError("MASK_COVERS_SUBJECT", mask=list(rect), subject=list(subject_rect))
        draw.rectangle((rect[0], rect[1], rect[0] + rect[2] - 1, rect[1] + rect[3] - 1), fill=1)
    if covered.getextrema() == (1, 1):
        raise DetectorError("EMPTY_COMPARISON")


def compare_exact(
    actual_image: Image.Image,
    baseline_path: str | Path | None,
    *,
    subject_rect=None,
    masks=(),
    threshold: int = 0,
    allow_pixels: int = 0,
    diff_path: str | Path | None = None,
) -> Outcome:
    if type(threshold) is not int or not 0 <= threshold <= 255:
        raise DetectorError("INVALID_THRESHOLD")
    if type(allow_pixels) is not int or allow_pixels < 0:
        raise DetectorError("INVALID_PIXEL_BUDGET")
    validate_masks(masks, actual_image.size, subject_rect)
    if baseline_path is None or not Path(baseline_path).is_file():
        return Outcome(
            status="blocked",
            expected={"baseline": str(baseline_path) if baseline_path else None},
            actual=None,
            reason="missing_baseline",
        )
    baseline = load_rgba(baseline_path)
    if baseline.size != actual_image.size:
        return Outcome(
            status="fail",
            expected={"size": list(baseline.size)},
            actual={"size": list(actual_image.size)},
            detail="dimension_mismatch",
        )
    diff = ImageChops.difference(baseline, actual_image)
    channels = diff.split()
    max_diff = ImageChops.lighter(
        ImageChops.lighter(channels[0], channels[1]),
        ImageChops.lighter(channels[2], channels[3]),
    )
    if masks:
        ignored = Image.new("1", actual_image.size)
        draw = ImageDraw.Draw(ignored)
        for x, y, w, h in masks:
            draw.rectangle((x, y, x + w - 1, y + h - 1), fill=1)
        max_diff.paste(0, mask=ignored)
    if threshold:
        max_diff = max_diff.point(lambda value: value if value > threshold else 0)
    histogram = max_diff.histogram()
    changed = actual_image.width * actual_image.height - histogram[0]
    bounds = max_diff.getbbox()
    maximum = max_diff.getextrema()[1]
    if diff_path is not None:
        Path(diff_path).parent.mkdir(parents=True, exist_ok=True)
        max_diff.save(diff_path)
    passed = changed <= allow_pixels
    return Outcome(
        status="pass" if passed else "fail",
        expected={
            "baseline": str(baseline_path),
            "threshold": threshold,
            "allow_pixels": allow_pixels,
            "masks": [list(m) for m in masks],
            "subject_rect": list(subject_rect) if subject_rect else None,
            "exact": threshold == 0 and allow_pixels == 0 and not masks,
        },
        actual={
            "changed": changed,
            "bounds": list(bounds) if bounds else None,
            "maximum": maximum,
            "size": list(actual_image.size),
        },
        detail=None if passed else f"{changed} changed pixel(s) > allowance {allow_pixels}",
    )


def measure_noise(images: list[Image.Image], threshold: int = 0) -> dict:
    """Compare repeated captures for determinism/noise measurement."""
    if not images:
        return {"repeats": 0}
    base = images[0].convert("RGBA")
    rows = []
    worst = 0
    for index, image in enumerate(images[1:], 1):
        if image.size != base.size:
            rows.append({"repeat": index, "dimension_mismatch": [list(base.size), list(image.size)]})
            worst = max(worst, base.width * base.height)
            continue
        diff = ImageChops.difference(base, image.convert("RGBA")).split()
        max_diff = ImageChops.lighter(
            ImageChops.lighter(diff[0], diff[1]),
            ImageChops.lighter(diff[2], diff[3]),
        )
        if threshold:
            max_diff = max_diff.point(lambda value: value if value > threshold else 0)
        changed = base.width * base.height - max_diff.histogram()[0]
        worst = max(worst, changed)
        rows.append({"repeat": index, "changed": changed, "bounds": list(max_diff.getbbox()) if max_diff.getbbox() else None})
    return {"repeats": len(images), "threshold": threshold, "max_changed": worst, "rows": rows}
