"""Offline visual triage for the lab's 640 by 480 composite screenshots."""

import json

# Fractions of all pixels in a region, after excluding self-replay changes.
REVIEW = 0.02
FAIL = 0.15
CRITICAL = 0.30
MAX_NOISE = 0.30


def regions(entry, state):
    yield "frame", (0, 0, 640, 480)
    yield "toolbar", (0, 0, 640, 28)
    yield "scene", (0, 28, 640, 320)
    yield "messages", (0, 348, 320, 132)
    if entry.get("crop"):
        yield "pointer", entry["crop"]
    for gump in state.get("gumps", []):
        if gump.get("serial") == "backpack":
            yield "backpack", [gump[k] for k in ("x", "y", "w", "h")]
            break


def score(delta, noise, entry, state):
    from PIL import ImageChops

    if delta.size != (640, 480) or noise.size != delta.size:
        raise ValueError("Expected two 640 by 480 difference images")
    mask = noise.point(lambda p: 255 if p else 0)
    stable = ImageChops.subtract(delta, mask)
    scores = {}
    for name, (x, y, w, h) in regions(entry, state):
        box = max(x, 0), max(y, 0), min(x + w, 640), min(y + h, 480)
        area = (box[2] - box[0]) * (box[3] - box[1])
        if box[2] <= box[0] or box[3] <= box[1]:
            continue
        changed, noisy, extra = [
            area - image.crop(box).histogram()[0] for image in (delta, mask, stable)
        ]
        fraction = extra / area
        if fraction >= CRITICAL:
            severity = "critical"
        elif fraction >= FAIL:
            severity = "major"
        elif fraction >= REVIEW or noisy / area >= MAX_NOISE:
            severity = "review"
        else:
            severity = "low"
        scores[name] = {
            "box": box,
            "pixels": area,
            "changed": changed,
            "noise": noisy,
            "extra": extra,
            "fraction": fraction,
            "severity": severity,
        }
    return scores


def summarize(images):
    groups = {}
    for entry in images:
        for name, result in entry.get("regions", {}).items():
            if result["severity"] == "low":
                continue
            group = groups.setdefault(name, {"indices": [], "failed": [], "peak": -1})
            index = entry["index"]
            group["indices"].append(index)
            if result["fraction"] >= FAIL:
                group["failed"].append(index)
            if result["fraction"] > group["peak"]:
                group.update(
                    peak=result["fraction"], worst=index, severity=result["severity"]
                )
    for group in groups.values():
        group["recurring"] = len(set(group["indices"])) >= 3
    return groups


def analyze(doc, rows, output, baseline):
    from PIL import Image

    pending = set(doc["review_required"])
    for entry in doc["images"]:
        if entry["status"] != "compared":
            continue
        index = entry["index"]
        try:
            with (
                Image.open(output / entry["diff_image"]) as delta,
                Image.open(baseline / entry["diff_image"]) as noise,
            ):
                entry["regions"] = score(
                    delta.convert("L"), noise.convert("L"), entry, rows[index]["state"]
                )
        except (OSError, ValueError, TypeError, KeyError) as exc:
            doc["issues"].append(
                {
                    "index": index,
                    "reason": "invalid_visual_baseline",
                    "detail": str(exc),
                }
            )
            continue
        if any(r["severity"] != "low" for r in entry["regions"].values()):
            pending.add(index)
            entry["review_required"] = True
    groups = summarize(doc["images"])
    doc["review_required"] = sorted(pending)
    if doc["issues"] or doc["visual_status"] == "blocked":
        doc["visual_status"] = "blocked"
    elif any(g["peak"] >= FAIL for g in groups.values()):
        doc["visual_status"] = "flagged"
    elif pending and doc["visual_status"] == "certified":
        doc["visual_status"] = "review_required"
    if doc["visual_status"] != "certified":
        doc["certified"] = doc["visual_parity_certified"] = False
    return {
        "baseline": baseline.name,
        "groups": groups,
        "review": REVIEW,
        "fail": FAIL,
        "critical": CRITICAL,
        "noisy": MAX_NOISE,
    }


def render(analysis, images):
    if not analysis:
        return ""
    parts = [
        "<h2>Visual differences by region</h2>",
        (
            "<p>Each percentage counts changed pixels outside ClassicUO self-replay noise. "
            "Review at 2%, fail at 15%, critical at 30%. High noise (30% or more) also needs review. "
            "Regions overlap and include any visible overlays.</p>"
        ),
        '<p><a href="visual-review.md">Codex review guide</a></p>',
    ]
    for name, group in analysis["groups"].items():
        count = len(group["indices"])
        parts.append(
            f"<div><strong>{name} · {group['severity']}</strong> · {len(group['failed'])} failed out of {count} requiring review · "
            f'<a href="#score-{group["worst"]}">peak {group["peak"]:.1%} at {group["worst"]}</a></div>'
        )
    names = list(dict.fromkeys(n for e in images for n in e.get("regions", {})))
    parts.append(
        '<table cellpadding="5"><tr><th>Checkpoint</th>'
        + "".join(f"<th>{n}</th>" for n in names)
        + "</tr>"
    )
    for entry in images:
        index = entry["index"]
        parts.append(
            f'<tr id="score-{index}"><td><a href="#frame-{index}">{index}</a> · '
            f'<a href="../{analysis["baseline"]}/{index}.png">self-replay</a></td>'
        )
        for name in names:
            r = entry.get("regions", {}).get(name)
            if not r:
                parts.append("<td>—</td>")
                continue
            color = {
                "critical": "#ff9999",
                "major": "#ffc4ab",
                "review": "#fff1ab",
                "low": "transparent",
            }[r["severity"]]
            parts.append(
                f'<td style="background:{color}" title="{r["changed"]} raw, {r["noise"]} noisy, '
                f'{r["extra"]} extra of {r["pixels"]}">{r["fraction"]:.1%} {r["severity"]}</td>'
            )
        parts.append("</tr>")
    return "".join(parts) + "</table>"


def guide(output, doc):
    analysis = doc["visual_analysis"]
    indices = {g["worst"] for g in analysis["groups"].values()}
    lines = [
        "# Visual review for Codex",
        "",
        (
            "Open each linked trio in order. Compare ClassicUO, its offline replay and BloodUO. "
            "Check foliage, layering, duplicate or missing objects, text, tooltip, UI and cursor. "
            "Use adjacent frames to check timing. Report visible evidence with checkpoint, location, "
            "impact and confidence. Separate recurring issues from transient differences and group duplicates. "
            "Keep possible causes separate from observations. Do not upload files or change the verdict."
        ),
        "",
    ]
    for e in doc["visual_review"]:
        i = e["index"]
        if i in indices or e.get("phase") == "during" or i in doc["review_required"]:
            if not e.get("regions"):
                continue
            priority = "peak" if i in indices else e.get("phase", "review")
            lines.append(
                f"- {i} ({priority}) [capture]({e['expected_image']}) "
                f"[self](../{analysis['baseline']}/{i}.png) [Blood]({e['actual_image']})"
            )
    (output / "visual-review.md").write_text("\n".join(lines) + "\n")


def recurring(root):
    """Group repeated regional signals, without assuming a shared root cause."""
    groups = {}
    for path in sorted(root.glob("*/blood-*/report.json")):
        doc = json.loads(path.read_text())
        if doc.get("blocked"):
            continue
        for name, group in doc.get("visual_analysis", {}).get("groups", {}).items():
            groups.setdefault(name, []).append(
                {
                    "report": str(path.with_suffix(".html").relative_to(root)),
                    "worst": group["worst"],
                    "peak": group["peak"],
                    "count": len(group["indices"]),
                }
            )
    return {k: v for k, v in groups.items() if len(v) > 1 or v[0]["count"] >= 3}
