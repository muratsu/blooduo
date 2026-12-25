"""Synthetic typed server packets used by the offline replay driver.

The canonical bundle stores typed events, never packet bytes. This module maps
those typed events to the existing Blood offline fixture packets at replay time.
"""

from __future__ import annotations

import struct

try:
    from .schema import RecordingError
except ImportError:
    from schema import RecordingError


def health_packet(serial: int, max_hits: int, hits: int) -> bytes:
    return b"\xA1" + struct.pack(">IHH", serial & 0xFFFFFFFF, max_hits, hits)


def target_request_packet(state: int, cursor_id: int, target_type: int) -> bytes:
    # 0x6C is a fixed 19-byte packet in the 7.0.60.0 packet table.
    head = (
        b"\x6C"
        + struct.pack(">B", state & 0xFF)
        + struct.pack(">I", cursor_id & 0xFFFFFFFF)
        + struct.pack(">B", target_type & 0xFF)
    )
    return head.ljust(19, b"\x00")


def movement_packet(player: dict, x: int, y: int, z: int, direction: int) -> bytes:
    serial = int(player.get("serial", 0)) & 0xFFFFFFFF
    graphic = int(player.get("graphic", 0)) & 0xFFFF
    hue = int(player.get("hue", 0)) & 0xFFFF
    flags = int(player.get("flags", 0)) & 0xFF
    # Layout: id | serial u32 | graphic u16 | graphic_inc u8 | hue u16 | flags u8
    #         | x u16 | y u16 | server_id u16 | direction u8 | z i8
    return (
        b"\x20"
        + struct.pack(">I", serial)
        + struct.pack(">H", graphic)
        + bytes([0])
        + struct.pack(">H", hue)
        + bytes([flags])
        + struct.pack(">HHH", x & 0xFFFF, y & 0xFFFF, 0)
        + bytes([direction & 0xFF, z & 0xFF])
    )


def packet_for_event(row: dict, aliases, player: dict) -> bytes:
    event = row.get("event")
    if event == "health":
        serial = aliases.serial_for(row["entity"])
        return health_packet(serial, int(row["max_hits"]), int(row["hits"]))
    if event == "target_request":
        return target_request_packet(
            int(row.get("state", 0)), int(row["cursor_id"]), int(row["target_type"])
        )
    if event == "movement":
        alias = row["entity"]
        if alias != "player":
            raise RecordingError("UNSUPPORTED_EVENT", event="movement", entity=alias)
        return movement_packet(
            player,
            int(row["x"]),
            int(row["y"]),
            int(row["z"]),
            int(row["direction"]),
        )
    raise RecordingError("UNKNOWN_EVENT", event=event)
