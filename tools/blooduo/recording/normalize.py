"""Allowlisted normalization and alias handling for recording bundles.

Raw debug observations contain names, gump text, journal text, source paths and
volatile handles. Only the fields in this module are copied into a bundle.
Coordinates, inventory and local serial aliases remain private bundle data.
"""

from __future__ import annotations

import json
import re
from typing import Any

try:
    from .schema import RecordingError, INPUT_OPS
except ImportError:  # standalone import from tools/blooduo/recording
    from schema import RecordingError, INPUT_OPS

PLAYER_FIELDS = (
    "x",
    "y",
    "z",
    "direction",
    "hits",
    "max_hits",
    "hits_percentage",
    "mana",
    "max_mana",
    "stamina",
    "max_stamina",
    "dead",
    "war_mode",
    "notoriety",
    "graphic",
    "hue",
    "weight",
    "gold",
    "strength",
    "dexterity",
    "intelligence",
)
ENTITY_FIELDS = (
    "x",
    "y",
    "z",
    "graphic",
    "hue",
    "mobile",
    "dead",
    "amount",
    "distance",
    "layer",
    "flags",
    "war_mode",
)
UI_FIELDS = (
    "role",
    "kind",
    "gump_type",
    "key",
    "x",
    "y",
    "w",
    "h",
    "visible",
    "enabled",
    "actionable",
    "checked",
    "focused",
    "hovered",
    "selected",
    "page",
    "active",
    "target_page",
    "current",
    "movable",
    "modal",
    "server",
    "serial_alias",
)
NUMBER_RE = re.compile(r"\d+")


def _parse_serial(value) -> int:
    if type(value) is int:
        return value
    if isinstance(value, str):
        return int(value, 0)
    raise RecordingError("INVALID_FIELD", field="aliases")


class AliasTable:
    def __init__(self):
        self.by_alias: dict[str, int] = {}
        self.by_serial: dict[int, str] = {}

    @classmethod
    def from_observation(cls, obs: dict) -> "AliasTable":
        table = cls()
        player = obs.get("player") or {}
        if player.get("serial"):
            table.bind("player", int(player["serial"]))
        serials = set()
        for ent in obs.get("entities") or []:
            serial = ent.get("serial")
            if serial:
                serials.add(int(serial))
        for node in obs.get("nodes") or []:
            serial = node.get("serial")
            if serial:
                serials.add(int(serial))
        for serial in sorted(serials):
            if serial not in table.by_serial:
                table.bind(f"entity-{len(table.by_alias)}", serial)
        return table

    @classmethod
    def from_bootstrap(cls, boot: dict) -> "AliasTable":
        table = cls()
        for name, value in boot.get("aliases", {}).items():
            serial = _parse_serial(value)
            table.bind(name, serial)
        return table

    def bind(self, alias: str, serial: int):
        self.by_alias[alias] = serial
        self.by_serial[serial] = alias

    def alias_for(self, serial: int, *, create: bool = True) -> str | None:
        if serial is None:
            return None
        serial = int(serial)
        if serial == 0:
            return None
        if serial in self.by_serial:
            return self.by_serial[serial]
        if not create:
            raise RecordingError("UNRESOLVED_ENTITY", serial=str(serial))
        alias = f"entity-{len(self.by_alias)}"
        self.bind(alias, serial)
        return alias

    def serial_for(self, alias: str) -> int:
        if alias not in self.by_alias:
            raise RecordingError("UNRESOLVED_ENTITY", entity=alias)
        return self.by_alias[alias]

    def mapping(self) -> dict[str, int]:
        return dict(sorted(self.by_alias.items()))

    def sanitize_key(self, key: str) -> str:
        if not isinstance(key, str):
            return ""

        def replace(match):
            raw = match.group(0)
            serial = int(raw)
            if serial in self.by_serial:
                return self.by_serial[serial]
            return raw

        return NUMBER_RE.sub(replace, key)


def _copy(obj: Any) -> Any:
    return json.loads(json.dumps(obj))


def normalize_player(player: dict | None, aliases: AliasTable) -> dict:
    if not player:
        return {"alias": "player"}
    out = {"alias": "player"}
    for key in PLAYER_FIELDS:
        if key in player:
            out[key] = _copy(player[key])
    return out


def normalize_entities(obs: dict, aliases: AliasTable) -> list[dict]:
    rows = []
    for ent in obs.get("entities") or []:
        serial = ent.get("serial")
        if not serial:
            continue
        out = {"alias": aliases.alias_for(int(serial))}
        for key in ENTITY_FIELDS:
            if key in ent:
                out[key] = _copy(ent[key])
        container = ent.get("container")
        if container:
            out["container"] = aliases.alias_for(int(container))
        else:
            out["container"] = None
        rows.append(out)
    unique = {}
    for row in rows:
        unique[row["alias"]] = row
    return [unique[key] for key in sorted(unique)]


def normalize_ui(obs: dict, aliases: AliasTable) -> dict:
    nodes = []
    for node in obs.get("nodes") or []:
        if not node.get("visible"):
            continue
        rec = {}
        for key in UI_FIELDS:
            if key == "serial_alias":
                serial = node.get("serial")
                rec[key] = aliases.alias_for(int(serial)) if serial else None
            elif key == "key":
                rec[key] = aliases.sanitize_key(node.get("key", ""))
            elif key in node:
                rec[key] = _copy(node[key])
        if not rec.get("key"):
            rec["key"] = ""
        nodes.append(rec)
    nodes.sort(key=lambda row: json.dumps(row, sort_keys=True, separators=(",", ":")))
    bars = [
        {
            "serial_alias": n.get("serial_alias"),
            "x": n.get("x"),
            "y": n.get("y"),
            "w": n.get("w"),
            "h": n.get("h"),
            "gump_type": n.get("gump_type"),
        }
        for n in nodes
        if n.get("role") == "window" and n.get("gump_type") == "HealthBar"
    ]
    bars.sort(key=lambda row: json.dumps(row, sort_keys=True))
    return {
        "node_count": len(nodes),
        "health_bar_count": len(bars),
        "health_bars": bars,
        "nodes": nodes,
    }


def normalize_input(obs: dict, aliases: AliasTable) -> dict:
    held = obs.get("held_item")
    held_out = None
    if isinstance(held, dict):
        held_out = {
            "alias": aliases.alias_for(int(held.get("serial", 0))) if held.get("serial") else None,
            "graphic": held.get("graphic"),
            "hue": held.get("hue"),
            "layer": held.get("layer"),
            "flags": held.get("flags"),
            "amount": held.get("amount"),
            "container": aliases.alias_for(int(held.get("container", 0))) if held.get("container") else None,
            "x": held.get("x"),
            "y": held.get("y"),
            "z": held.get("z"),
        }
    drop = obs.get("drop_target")
    drop_out = None
    if isinstance(drop, dict):
        drop_out = {
            "alias": aliases.alias_for(int(drop.get("serial", 0))) if drop.get("serial") else None,
            "x": drop.get("x"),
            "y": drop.get("y"),
            "z": drop.get("z"),
            "equip": drop.get("equip"),
            "fallback": aliases.alias_for(int(drop.get("fallback", 0))) if drop.get("fallback") else None,
        }

    def target_alias(serial):
        return aliases.alias_for(int(serial)) if serial else None

    return {
        "pointer_x": obs.get("pointer_x"),
        "pointer_y": obs.get("pointer_y"),
        "pointer_down": bool(obs.get("pointer_down", False)),
        "left_down": bool(obs.get("left_down", False)),
        "right_down": bool(obs.get("right_down", False)),
        "keys_down": obs.get("keys_down", 0),
        "dragging": obs.get("dragging") is not None,
        "target_cursor": obs.get("target_cursor"),
        "targeting": bool(obs.get("targeting", False)),
        "selected_target": target_alias(obs.get("selected_target")),
        "last_target": target_alias(obs.get("last_target")),
        "held_item": held_out,
        "drop_target": drop_out,
    }


def normalize_observation(
    obs: dict,
    aliases: AliasTable,
    *,
    relative_tick: int = 0,
    actions: list[dict] | None = None,
) -> dict:
    player = obs.get("player") or {}
    state = {
        "version": 1,
        "tick": int(relative_tick),
        "screen": obs.get("screen", ""),
        "view": {
            "width": obs.get("width"),
            "height": obs.get("height"),
            "map": obs.get("map"),
            "pointer_x": obs.get("pointer_x"),
            "pointer_y": obs.get("pointer_y"),
        },
        "player": normalize_player(player, aliases),
        "entities": normalize_entities(obs, aliases),
        "input": normalize_input(obs, aliases),
        "ui": normalize_ui(obs, aliases),
    }
    return state


def normalize_action(row: dict, aliases: AliasTable) -> dict:
    if row.get("kind") != "outgoing":
        raise RecordingError("EXPECTED_OUTGOING", kind=row.get("kind"))
    op = row.get("op", "")
    v = [row.get(f"v{i}", 0) for i in range(1, 9)]

    def ent(serial):
        alias = aliases.alias_for(int(serial))
        return alias

    def optional_ent(serial):
        if not serial:
            return None
        return aliases.alias_for(int(serial))

    if op == "walk":
        return {"action": "walk", "direction": v[0], "sequence": v[1], "fast_walk": v[2]}
    if op in ("attack", "double_click", "single_click"):
        return {"action": op, "entity": ent(v[0])}
    if op == "pick_up":
        return {"action": "pick_up", "entity": ent(v[0]), "amount": v[1]}
    if op == "drop":
        return {
            "action": "drop",
            "entity": ent(v[0]),
            "x": v[1],
            "y": v[2],
            "z": v[3],
            "slot": v[4],
            "container": optional_ent(v[5]),
        }
    if op == "equip":
        return {
            "action": "equip",
            "entity": ent(v[0]),
            "layer": v[1],
            "container": optional_ent(v[2]),
        }
    if op in ("status_request", "skills_request", "extended_request"):
        return {"action": op, "kind": v[0], "entity": ent(v[1])}
    if op == "target_object":
        return {
            "action": "target_object",
            "cursor_id": v[0],
            "target_type": v[1],
            "entity": ent(v[2]),
            "x": v[3],
            "y": v[4],
            "z": v[5],
            "graphic": v[6],
        }
    if op == "target_xyz":
        return {
            "action": "target_xyz",
            "cursor_id": v[0],
            "target_type": v[1],
            "x": v[2],
            "y": v[3],
            "z": v[4],
            "graphic": v[5],
        }
    if op == "target_cancel":
        return {
            "action": "target_cancel",
            "mode": v[0],
            "cursor_id": v[1],
            "target_type": v[2],
        }
    if op == "close_status":
        return {"action": "close_status", "entity": ent(v[0])}
    return {
        "action": "unsupported",
        "packet_id": row.get("packet_id", 0),
        "op": op,
    }


def normalize_actions(rows: list[dict], aliases: AliasTable, *, max_tick: int | None = None) -> list[dict]:
    out = []
    for row in rows:
        if row.get("kind") != "outgoing":
            continue
        if max_tick is not None and int(row.get("tick", 0)) > max_tick:
            continue
        out.append(normalize_action(row, aliases))
    return out


def timeline_event_from_row(row: dict, aliases: AliasTable) -> dict | None:
    if row.get("kind") != "server_event":
        return None
    event = row.get("event")
    if event == "health":
        return {
            "event": "health",
            "entity": aliases.alias_for(int(row.get("entity", 0))),
            "max_hits": int(row.get("v1", 0)),
            "hits": int(row.get("v2", 0)),
        }
    if event == "movement":
        return {
            "event": "movement",
            "entity": aliases.alias_for(int(row.get("entity", 0))),
            "x": int(row.get("v1", 0)),
            "y": int(row.get("v2", 0)),
            "z": int(row.get("v3", 0)),
            "direction": int(row.get("v4", 0)) & 7,
        }
    if event == "target_request":
        return {
            "event": "target_request",
            "state": int(row.get("v1", 0)),
            "cursor_id": int(row.get("v2", 0)),
            "target_type": int(row.get("v3", 0)),
        }
    return None


def build_bootstrap(obs: dict, aliases: AliasTable, *, manifest_fixture: str, width: int, height: int) -> dict:
    state = normalize_observation(obs, aliases)
    player = state["player"]
    timing = {}
    fps = obs.get("fps")
    if isinstance(fps, int) and 1 <= fps <= 240:
        timing = {"fps": fps, "tick_ms": max(1, 1000 // fps)}
    return {
        "version": 1,
        "fixture": manifest_fixture,
        "width": width,
        "height": height,
        "aliases": {alias: serial for alias, serial in aliases.mapping().items()},
        "view": {
            "screen": obs.get("screen"),
            "map": obs.get("map"),
            "width": obs.get("width"),
            "height": obs.get("height"),
        },
        "timing": timing,
        "player": player,
        "entities": state["entities"],
        "ui": state["ui"]["nodes"],
    }


def bootstrap_view_state(boot: dict) -> dict:
    return {
        "view": boot["view"],
        "player": boot["player"],
        "entities": boot["entities"],
        "ui": boot["ui"],
    }


def bootstrap_mismatch(boot: dict, obs: dict, aliases: AliasTable) -> dict | None:
    expected = bootstrap_view_state(boot)
    actual_state = normalize_observation(obs, aliases)
    actual = {
        "view": {
            "screen": obs.get("screen"),
            "map": obs.get("map"),
            "width": obs.get("width"),
            "height": obs.get("height"),
        },
        "player": actual_state["player"],
        "entities": actual_state["entities"],
        "ui": actual_state["ui"]["nodes"],
    }
    return first_difference(expected, actual)


def first_difference(first: Any, second: Any, path: str = "") -> dict | None:
    if type(first) is not type(second):
        return {"field": path or ".", "expected": first, "actual": second}
    if isinstance(first, dict):
        keys = sorted(set(first) | set(second))
        for key in keys:
            next_path = f"{path}.{key}" if path else key
            if key not in first:
                return {"field": next_path, "expected": None, "actual": second[key]}
            if key not in second:
                return {"field": next_path, "expected": first[key], "actual": None}
            diff = first_difference(first[key], second[key], next_path)
            if diff:
                return diff
        return None
    if isinstance(first, list):
        if len(first) != len(second):
            return {
                "field": f"{path}.length" if path else "length",
                "expected": len(first),
                "actual": len(second),
            }
        for index, (left, right) in enumerate(zip(first, second)):
            diff = first_difference(left, right, f"{path}.{index}" if path else str(index))
            if diff:
                return diff
        return None
    if first != second:
        return {"field": path or ".", "expected": first, "actual": second}
    return None


def compare_checkpoint_streams(first: list[dict], second: list[dict]) -> dict | None:
    if len(first) != len(second):
        return {
            "checkpoint": None,
            "field": "checkpoint_count",
            "expected": len(first),
            "actual": len(second),
        }
    for left, right in zip(first, second):
        if left.get("checkpoint") != right.get("checkpoint"):
            return {
                "checkpoint": left.get("checkpoint"),
                "field": "checkpoint",
                "expected": left.get("checkpoint"),
                "actual": right.get("checkpoint"),
            }
        diff = first_difference(
            {"state": left.get("state"), "actions": left.get("actions")},
            {"state": right.get("state"), "actions": right.get("actions")},
        )
        if diff:
            # Drop the wrapper prefix for concise reports.
            field = diff["field"]
            if field.startswith("state."):
                field = field[len("state.") :]
            return {"checkpoint": left.get("checkpoint"), **diff, "field": field}
    return None
