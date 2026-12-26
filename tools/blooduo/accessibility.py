"""Context-sensitive identities for native controls and server layouts."""

from collections import defaultdict


# Asset IDs are only meaningful inside their own window.
ART = {
    ("login.window", "GumpPic", 0x2329): ("login.backdrop", "Login background"),
    ("login.window", "GumpPic", 0x15A0): ("login.flag", "Login flag"),
    ("login.window", "ResizePic", 0x13BE): ("login.panel", "Login panel"),
    ("servers.window", "GumpPic", 0x0589): ("servers.world", "World illustration"),
    ("servers.window", "ResizePic", 0x0DAC): (
        "servers.frame",
        "Server list background",
    ),
    ("characters.window", "ResizePic", 0x0A28): (
        "characters.frame",
        "Character list background",
    ),
}
PARTS = {
    ("Combobox", "ResizePic"): ("background", "background"),
    ("Combobox", "GumpPic"): ("arrow", "dropdown arrow"),
    ("ClickableColorBox", "GumpPic"): ("background", "background"),
}


def identify(node, key, name, source):
    if node["key"] and node["key"] != key:
        node.setdefault("legacy_key", node["key"])
    node["key"] = key
    if not node["name"] or node.get("name_fallback"):
        node["name"] = name
        node["name_source"] = source
        node.pop("name_fallback", None)


def identify_windows(nodes):
    for node in nodes.values():
        parent = nodes.get(node["parent"])
        if not parent:
            continue
        key = parent["key"]
        art = ART.get((key, node["kind"], node["graphic"]))
        if art:
            identify(node, *art, "asset")
        elif node["kind"] == "ResizePic" and node["graphic"] == 0x0BB8:
            if key == "login.window":
                for i in parent["children"]:
                    field = nodes[i]
                    if (
                        field["key"] in ("login.username", "login.password")
                        and abs(field["local_y"] - node["local_y"]) <= 3
                    ):
                        identify(
                            node,
                            field["key"] + ".frame",
                            field["name"] + " background",
                            "field",
                        )
                        break
            elif key.startswith("character.") and parent["role"] == "row":
                identify(node, key + ".frame", "Character row background", "asset")
        if parent["gump_type"] == "PaperDoll":
            if node["kind"] == "Base" and node["tooltip"].endswith(" slot"):
                layer = node["tooltip"].removesuffix(" slot").lower()
                identify(node, "paperdoll.slot." + layer, node["tooltip"], "tooltip")
            if node["kind"] == "GumpPic" and node["graphic"] == 0x07D2:
                # The party button reuses the profile artwork, 14 pixels to its right.
                profile = not any(
                    nodes[i]["graphic"] == 0x07D2
                    and nodes[i]["local_x"] < node["local_x"]
                    for i in parent["children"]
                )
                if profile:
                    identify(node, "paperdoll.profile", "Character profile", "asset")
                else:
                    identify(node, "paperdoll.party", "Party manifest", "asset")
            if node["kind"] == "GumpPic" and node["graphic"] == 0x2B34:
                identify(
                    node,
                    "paperdoll.combat_book",
                    "Combat abilities book",
                    "asset",
                )
            if node["kind"] == "GumpPic" and node["graphic"] == 0x2B28:
                identify(
                    node,
                    "paperdoll.racial_book",
                    "Racial abilities book",
                    "asset",
                )
        if (
            parent["kind"] == "Base"
            and nodes.get(parent["parent"], {}).get("gump_type") == "PaperDoll"
            and node["kind"] == "GumpPic"
            and node["order"] == 0
            and node["graphic"] in (12, 13, 14, 15, 0x029A, 0x0299, 0xC835)
        ):
            identify(node, "paperdoll.body", "Character body", "asset")
        if parent["gump_type"] == "Container" and node["kind"] == "HitBox":
            identify(node, key + ".minimize", "Minimize container", "window")
        if (
            parent["role"] == "window"
            and parent["serial"]
            and node["kind"] == "ResizePic"
            and node.get("name_fallback")
        ):
            identify(node, node["key"], "Window background", "asset")


def identify_parts(nodes):
    for node in nodes.values():
        parent = nodes.get(node["parent"])
        if not parent:
            continue
        part = PARTS.get((parent["kind"], node["kind"]))
        if part:
            suffix, caption = part
            title = parent["tooltip"] or parent["name"]
            if title and not parent.get("name_fallback"):
                key = parent["key"] + "." + suffix if parent["key"] else node["key"]
                identify(node, key, f"{title} {caption}", "parent")


def row_center(node):
    # Twice the local center keeps half-pixel positions exact.
    return 2 * node["local_y"] + node["local_h"]


def associate_labels(nodes):
    # A caption and its control must be adjacent on one row of one page.
    # Never use editable text as a caption or guess between competing labels.
    labels = defaultdict(list)
    controls = []
    for n in nodes.values():
        if not n["server"] or not n["visible"]:
            continue
        if (
            n["role"] == "label"
            and not n["editable"]
            and n["name"].strip()
            and not n.get("name_fallback")
        ):
            labels[n["parent"], n["page"], row_center(n)].append(n)
        elif n["role"] in ("button", "checkbox", "radio", "textbox") and n.get(
            "name_fallback"
        ):
            controls.append(n)
    claims = defaultdict(list)
    for n in controls:
        # Check only the nearby rows, even in long scrolling lists.
        center = row_center(n)
        matches = []
        for y in range(center - 12, center + 13):
            for label in labels.get((n["parent"], n["page"], y), ()):
                gap = max(
                    label["local_x"] - n["local_x"] - n["local_w"],
                    n["local_x"] - label["local_x"] - label["local_w"],
                )
                if 0 <= gap <= 24:
                    matches.append(label)
        for label in matches:
            claims[label["id"]].append(n if len(matches) == 1 else None)
    for label_id, targets in claims.items():
        if len(targets) == 1 and targets[0] is not None:
            target = targets[0]
            identify(target, target["key"], nodes[label_id]["name"].strip(), "label")
            target["label_id"] = label_id


def scope_repeated_keys(nodes):
    # Include inactive pages so page changes never renumber the visible controls.
    groups = defaultdict(list)
    for node in nodes.values():
        key = node["key"]
        if key.startswith("gump.") and node["role"] != "window":
            groups[key].append(node)
    for key, group in groups.items():
        if len(group) == 1:
            continue
        occurrences = defaultdict(int)
        for n in group:
            stem = f"{key}.page.{n['page']}.at.{n['local_x']}.{n['local_y']}"
            occurrences[stem] += 1
            n["base_key"] = key
            n["key"] = stem if occurrences[stem] == 1 else f"{stem}.{occurrences[stem]}"


def enrich_names(nodes):
    identify_windows(nodes)
    associate_labels(nodes)
    identify_parts(nodes)
    scope_repeated_keys(nodes)
