"""Comparable observation schema, roles, required-field validation and actions.

Private differential rows (`frames.jsonl`) have historically carried a small
flat `state` object (schema 1).  Schema 2 keeps those legacy keys so old
comparison logic and old captures remain readable, and adds canonical nested
observations for mobiles, items, gumps, targeting and held items.  Serial
references are mapped to stable roles (player, pet, boss, sheep-a, ...) from
bootstrap/case metadata; unknown serials use a deterministic `serial-xxxxxxxx`
alias in both clients.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Iterable

OBSERVATION_VERSION = 2
LEGACY_VERSION = 1
OBSERVATION_FORMAT = "comparable-observations-v2"
LEGACY_FORMAT = "legacy-v1"

TRIGGER_NAMES = (
    "explicit",
    "health_update",
    "body_changed",
    "object_disappeared",
    "item_parent_changed",
)

LEGACY_STATE_FIELDS = (
    "serial",
    "x",
    "y",
    "z",
    "graphic",
    "direction",
    "hits",
    "max_hits",
    "map",
    "targeting",
    "health_bars",
    "held",
)

# Explicit requirements for a schema-2 capture.  Nested `field[]` paths mean
# every element of that list must contain the field.  Empty lists satisfy the
# nested requirement, but `state.items` itself must be present.
DEFAULT_REQUIRED_FIELDS = (
    *(f"state.{key}" for key in LEGACY_STATE_FIELDS),
    "state.player",
    "state.player.serial",
    "state.player.graphic",
    "state.player.hue",
    "state.player.hits",
    "state.player.max_hits",
    "state.player.x",
    "state.player.y",
    "state.player.z",
    "state.player.direction",
    "state.player.dead",
    "state.view",
    "state.view.width",
    "state.view.height",
    "state.view.pointer_x",
    "state.view.pointer_y",
    "state.mobiles",
    "state.mobiles[].role",
    "state.mobiles[].serial",
    "state.mobiles[].graphic",
    "state.mobiles[].hue",
    "state.mobiles[].hits",
    "state.mobiles[].max_hits",
    "state.mobiles[].dead",
    "state.mobiles[].x",
    "state.mobiles[].y",
    "state.mobiles[].z",
    "state.mobiles[].direction",
    "state.items",
    "state.items[].role",
    "state.items[].serial",
    "state.items[].graphic",
    "state.items[].hue",
    "state.items[].amount",
    "state.items[].parent",
    "state.items[].layer",
    "state.items[].x",
    "state.items[].y",
    "state.items[].z",
    "state.gumps",
    "state.gumps[].gump_type",
    "state.gumps[].serial",
    "state.gumps[].x",
    "state.gumps[].y",
    "state.gumps[].w",
    "state.gumps[].h",
    "state.target",
    "state.target.active",
    "state.target.cursor",
    "state.target.selected",
    "state.target.last_target",
    "state.held",
    "state.held_item",
    "actions",
)

_SERIAL_RE = re.compile(r"^(?:0x)?[0-9a-fA-F]+$")


def parse_serial(value: Any) -> int | None:
    if value is None:
        return None
    if type(value) is int:
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.lower().startswith("0x"):
            return int(text, 16)
        if _SERIAL_RE.fullmatch(text) and any(c in "abcdefABCDEF" for c in text):
            return int(text, 16)
        return int(text, 0)
    raise ValueError(f"invalid serial: {value!r}")


def normalize_roles(raw: Any) -> dict[str, int]:
    """Accept role->serial mappings from manifest/case/bootstrap metadata."""
    if not isinstance(raw, dict):
        return {}
    source = raw
    for key in ("roles", "aliases"):
        if isinstance(source.get(key), dict):
            source = source[key]
            break
    if "aliases" in raw and isinstance(raw.get("aliases"), dict) and source is raw:
        source = raw["aliases"]
    roles: dict[str, int] = {}
    for name, value in source.items():
        if not isinstance(name, str) or not name:
            continue
        try:
            serial = parse_serial(value)
        except (TypeError, ValueError):
            continue
        if serial is not None and serial != 0:
            roles[name] = serial
    return dict(sorted(roles.items()))


class RoleResolver:
    """Map raw serials to stable roles using setup/bootstrap metadata."""

    def __init__(self, roles: dict[str, int] | None = None, player_serial: int | None = None):
        self.roles = dict(roles or {})
        self.player_serial = player_serial
        self.by_serial: dict[int, str] = {}
        self.by_masked: dict[int, str] = {}
        for role, serial in self.roles.items():
            self._bind(role, serial)
        if player_serial:
            self._bind("player", player_serial)

    def _bind(self, role: str, serial: int):
        self.by_serial[serial] = role
        self.by_masked[serial & 0x7FFFFFFF] = role

    def alias(self, serial: Any, *, empty_none: bool = True) -> str | None:
        if serial is None:
            return None
        try:
            value = int(serial)
        except (TypeError, ValueError):
            return None
        if value == 0:
            return None
        if empty_none and value in (0xFFFFFFFF, 0xFFFF):
            return None
        if value in self.by_serial:
            return self.by_serial[value]
        masked = value & 0x7FFFFFFF
        if masked in self.by_masked:
            return self.by_masked[masked]
        return f"serial-{value:08x}"


def _present(value: Any, parts: list[str]) -> bool:
    if not parts:
        return True
    head = parts[0]
    rest = parts[1:]
    if head.endswith("[]"):
        key = head[:-2]
        if not isinstance(value, dict) or key not in value:
            return False
        items = value[key]
        if not isinstance(items, list):
            return False
        return all(isinstance(item, dict) and _present(item, rest) for item in items)
    if not isinstance(value, dict) or head not in value:
        return False
    return _present(value[head], rest)


def path_parts(path: str) -> list[str]:
    return [part for part in path.split(".") if part]


def has_field(row: dict, path: str) -> bool:
    if path == "state":
        return isinstance(row.get("state"), dict)
    if path.startswith("state."):
        return isinstance(row.get("state"), dict) and _present(row["state"], path_parts(path[6:]))
    return _present(row, path_parts(path))


def get_field(row: dict, path: str, default: Any = None) -> Any:
    value: Any = row
    if path.startswith("state."):
        value = row.get("state")
        path = path[5:]
    if path == "state":
        return row.get("state")
    for part in path_parts(path):
        if part.endswith("[]"):
            return [item.get(part[:-2]) for item in value or [] if isinstance(item, dict)]
        if not isinstance(value, dict) or part not in value:
            return default
        value = value[part]
    return value


def field_name(path: str) -> str:
    return path[6:] if path.startswith("state.") else path


def requirements_for_checkpoint(checks: Iterable[dict] | None, index: int) -> list[str]:
    out: list[str] = []
    for check in checks or []:
        if not isinstance(check, dict):
            continue
        applies = check.get("all") is True
        if not applies:
            targets = check.get("checkpoints")
            if targets is None and "checkpoint" in check:
                targets = [check["checkpoint"]]
            if targets is None:
                # A check with no explicit checkpoint applies to the whole scenario.
                applies = True
            else:
                applies = index in targets or str(index) in [str(t) for t in targets]
        if applies:
            for field in check.get("required_fields") or []:
                if isinstance(field, str) and field not in out:
                    out.append(field)
    return out


def observation_format(rows: list[dict]) -> str:
    if any(
        not isinstance(row.get("state"), dict)
        for row in rows
    ):
        return "invalid"
    if any(
        row.get("observation_version") == 2
        or row.get("state", {}).get("schema") == 2
        for row in rows
    ):
        return OBSERVATION_FORMAT
    return LEGACY_FORMAT


def check_manifest_observation_compatibility(meta: dict, rows: list[dict]) -> str:
    obs = meta.get("observations") if isinstance(meta.get("observations"), dict) else {}
    version = obs.get("version")
    fmt = observation_format(rows)
    if version is not None and version not in (1, 2):
        raise ValueError(f"Unsupported observation version: {version}")
    if version == 2 and fmt != OBSERVATION_FORMAT:
        raise ValueError("Capture lacks comparable observation schema version 2")
    if version == 1 and fmt != LEGACY_FORMAT:
        raise ValueError("Captured observation schema does not match manifest version 1")
    return fmt


def canonical_action(row: dict, alias: Callable[[Any], str | None], normalize_legacy: Callable[[dict], dict]) -> dict:
    """Normalize a Blood outgoing trace row, including gump replies."""
    if row.get("kind") != "outgoing":
        raise ValueError("Expected an outgoing trace row")
    op = row.get("op")
    if op == "gump_reply":
        local = int(row.get("v1", 0) or 0)
        server = int(row.get("v2", 0) or 0)
        identity = server if server not in (0, 0xFFFFFFFF) else local
        return {
            "action": "gump_reply",
            "gump": alias(identity),
            "button": int(row.get("v3", 0) or 0),
        }
    if op == "gump_reply_recorded":
        return {
            "action": "gump_reply",
            "gump": alias(row.get("gump")),
            "button": int(row.get("button", 0) or 0),
        }
    return normalize_legacy(row)


def _clean_entity_fields(entry: dict, keys: Iterable[str]) -> dict:
    out: dict[str, Any] = {}
    for key in keys:
        if key in entry and entry[key] is not None:
            out[key] = entry[key]
    return out


def canonical_mobile(entry: dict, resolver: RoleResolver) -> dict:
    serial = int(entry.get("serial", 0) or 0)
    out = {
        "role": resolver.alias(serial),
        "serial": serial,
    }
    mapping = {
        "graphic": entry.get("graphic", 0),
        "hue": entry.get("hue", 0),
        "hits": entry.get("hits", 0),
        "max_hits": entry.get("max_hits", 0),
        "dead": bool(entry.get("dead", False)),
        "x": int(entry.get("x", 0) or 0),
        "y": int(entry.get("y", 0) or 0),
        "z": int(entry.get("z", 0) or 0),
        "direction": int(entry.get("direction", 0) or 0) & 7,
    }
    # Preserve absent fields as absent so missing required observations block.
    out.update(_clean_entity_fields(entry, ("graphic", "hue", "hits", "max_hits", "dead", "x", "y", "z", "direction")))
    return out


def canonical_item(entry: dict, resolver: RoleResolver) -> dict:
    serial = int(entry.get("serial", 0) or 0)
    container = entry.get("container")
    if container is None:
        container = entry.get("parent")
    parent = resolver.alias(container)
    out = {
        "role": resolver.alias(serial),
        "serial": serial,
        "parent": parent,
    }
    allowed = ("graphic", "hue", "amount", "layer", "x", "y", "z")
    out.update(_clean_entity_fields(entry, allowed))
    return out


def canonical_gump(entry: dict, resolver: RoleResolver) -> dict:
    serial = int(entry.get("serial", 0) or 0)
    local = int(entry.get("local", 0) or 0)
    identity = serial if serial not in (0, 0xFFFFFFFF) else local
    out = {
        "gump_type": str(entry.get("gump_type") or "None"),
        "serial": resolver.alias(identity),
    }
    out.update(_clean_entity_fields(entry, ("x", "y", "w", "h")))
    return out


def canonical_held(entry: dict | None, resolver: RoleResolver) -> dict | None:
    if not isinstance(entry, dict):
        return None
    serial = entry.get("serial", entry.get("alias"))
    out = {
        "role": resolver.alias(serial),
        "serial": int(serial or 0) if str(serial or "").isdigit() or isinstance(serial, int) else serial,
        "container": resolver.alias(entry.get("container")),
    }
    out.update(_clean_entity_fields(entry, ("graphic", "hue", "amount", "layer", "x", "y", "z")))
    return out


def _blood_node_gumps(obs: dict, resolver: RoleResolver) -> list[dict]:
    gumps = []
    for node in obs.get("nodes") or []:
        if not node.get("visible", False):
            continue
        if node.get("role") != "window" or node.get("kind", "Gump") != "Gump":
            continue
        gump_type = node.get("gump_type") or "None"
        if node.get("key") == "topbar":
            continue
        if gump_type in ("", "None") and not node.get("server") and not node.get("serial"):
            continue
        if gump_type == "Debug":
            continue
        gumps.append(
            canonical_gump(
                {
                    "gump_type": gump_type,
                    "serial": node.get("serial", 0),
                    "local": node.get("local", 0),
                    "x": node.get("x", 0),
                    "y": node.get("y", 0),
                    "w": node.get("w", 0),
                    "h": node.get("h", 0),
                },
                resolver,
            )
        )
    return sorted(gumps, key=_gump_sort_key)


def _mobile_sort_key(entry: dict):
    return (entry.get("role") or "", entry.get("serial") or 0)


def _item_sort_key(entry: dict):
    return (entry.get("role") or "", entry.get("serial") or 0)


def _gump_sort_key(entry: dict):
    return (
        entry.get("serial") or "",
        entry.get("gump_type") or "",
        entry.get("x") or 0,
        entry.get("y") or 0,
        entry.get("w") or 0,
        entry.get("h") or 0,
    )


def state_from_blood(obs: dict, resolver: RoleResolver, *, width: int = 640, height: int = 480) -> dict:
    """Build schema-2 state from one Blood `observe` response."""
    player = obs.get("player") or {}
    player_serial = int(player.get("serial", 0) or 0)
    if player_serial:
        resolver._bind("player", player_serial)
    mobiles: list[dict] = []
    items: list[dict] = []
    for entity in obs.get("entities") or []:
        if entity.get("destroyed"):
            continue
        serial = int(entity.get("serial", 0) or 0)
        if not serial:
            continue
        if entity.get("mobile"):
            source = {
                "serial": serial,
                "graphic": entity.get("graphic"),
                "hue": entity.get("hue"),
                "hits": entity.get("hits"),
                "max_hits": entity.get("max_hits"),
                "dead": entity.get("dead", False),
                "x": entity.get("x"),
                "y": entity.get("y"),
                "z": entity.get("z"),
                "direction": entity.get("direction"),
            }
            mobiles.append(
                {
                    "role": resolver.alias(serial),
                    "serial": serial,
                    **{
                        key: value
                        for key, value in source.items()
                        if key != "serial" and key != "hits" and key != "max_hits"
                        and key != "direction" and value is not None
                    },
                }
            )
            if "hits" in entity:
                mobiles[-1]["hits"] = entity["hits"]
            if "max_hits" in entity:
                mobiles[-1]["max_hits"] = entity["max_hits"]
            if "direction" in entity:
                mobiles[-1]["direction"] = int(entity["direction"]) & 7
        else:
            source = {
                "serial": serial,
                "graphic": entity.get("graphic"),
                "hue": entity.get("hue"),
                "amount": entity.get("amount"),
                "container": entity.get("container"),
                "layer": entity.get("layer"),
                "x": entity.get("x"),
                "y": entity.get("y"),
                "z": entity.get("z"),
            }
            items.append(canonical_item(source, resolver))
    # The player mobile is authoritative; merge player stats when entity data
    # is absent or older debug observations omit fields.
    player_entry = None
    for mobile in mobiles:
        if mobile.get("serial") == player_serial:
            player_entry = mobile
            break
    canonical_player = {
        "role": "player",
        "serial": player_serial,
        "graphic": player.get("graphic"),
        "hue": player.get("hue"),
        "hits": player.get("hits"),
        "max_hits": player.get("max_hits"),
        "dead": bool(player.get("dead", False)),
        "x": player.get("x"),
        "y": player.get("y"),
        "z": player.get("z"),
        "direction": player.get("direction"),
    }
    canonical_player = {k: v for k, v in canonical_player.items() if v is not None or k == "role"}
    if player_entry is None:
        mobiles.append(canonical_player)
    else:
        player_entry.clear()
        player_entry.update(canonical_player)
    mobiles.sort(key=_mobile_sort_key)
    items.sort(key=_item_sort_key)
    gumps = _blood_node_gumps(obs, resolver)
    held_raw = obs.get("held_item")
    held = canonical_held(held_raw, resolver) if isinstance(held_raw, dict) else None
    selected = obs.get("selected_target")
    last_target = obs.get("last_target")
    targeting = bool(obs.get("targeting", False))
    cursor = obs.get("target_cursor")
    state = {
        "schema": OBSERVATION_VERSION,
        "serial": player_serial,
        "x": player.get("x"),
        "y": player.get("y"),
        "z": player.get("z"),
        "graphic": player.get("graphic"),
        "direction": player.get("direction"),
        "hits": player.get("hits"),
        "max_hits": player.get("max_hits"),
        "map": obs.get("map"),
        "targeting": targeting,
        "health_bars": sum(1 for g in gumps if g.get("gump_type") == "HealthBar"),
        "held": bool(held),
        "view": {
            "width": int(obs.get("width", width) or width),
            "height": int(obs.get("height", height) or height),
            "pointer_x": _clamp_int(obs.get("pointer_x", 0), 0, max(0, int(obs.get("width", width) or width) - 1)),
            "pointer_y": _clamp_int(obs.get("pointer_y", 0), 0, max(0, int(obs.get("height", height) or height) - 1)),
        },
        "player": canonical_player,
        "mobiles": mobiles,
        "items": items,
        "gumps": gumps,
        "held_item": held,
        "target": {
            "active": targeting,
            "cursor": int(cursor) if cursor is not None else None,
            "selected": resolver.alias(selected),
            "last_target": resolver.alias(last_target),
        },
    }
    return state


def _clamp_int(value: Any, low: int, high: int) -> int:
    try:
        number = int(value or 0)
    except (TypeError, ValueError):
        number = 0
    return max(low, min(high, number))


def validate_row_fields(row: dict, required_fields: Iterable[str]) -> list[str]:
    missing = []
    for path in required_fields or []:
        if not has_field(row, path):
            missing.append(field_name(path))
    return missing
