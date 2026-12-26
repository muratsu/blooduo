"""Synthetic server inputs at Session.feed_bytes, never a real transport."""

import struct

from client import Error, select


FIXTURES = (
    "login",
    "servers",
    "characters",
    "creation",
    "world",
    "gump",
    "paperdoll",
    "container",
    "tabs",
    "gallery",
)
WORLD_WINDOWS = ("paperdoll", "gump", "container", "tabs")


def variable(opcode, data):
    return bytes([opcode]) + struct.pack(">H", len(data) + 3) + data


def gump(layout, lines=(), x=120, y=140, sender=34, serial=7):
    raw = layout.encode("ascii")
    body = (
        struct.pack(">IIIIH", sender, serial, x, y, len(raw))
        + raw
        + struct.pack(">H", len(lines))
    )
    for line in lines:
        data = line.encode("utf-16be")
        body += struct.pack(">H", len(data) // 2) + data
    return variable(0xB0, body)


LAYOUT = """resizepic 0 0 0x0D60 300 200
button 10 20 0x0FA5 0x0FA6 1 0 7
checkbox 10 60 0x00D2 0x00D3 1 21
textentry 10 90 200 20 0x0444 22 1
"""
PACKETS = {
    "servers": variable(
        0xA8, b"\0\0\1\0\3" + b"Atlantic".ljust(32, b"\0") + bytes([50, 1, 1, 2, 3, 4])
    ),
    "relay": bytes.fromhex("8c 7f000001 0a21 deadbeef"),
    "characters": variable(
        0xA9,
        b"\2"
        + b"Hero".ljust(120, b"\0")
        # ModernUO 7.0.118 character list: one 7.0.13+ city record.
        + b"\1\1"
        + b"Britain".ljust(32, b"\0")
        + b"Castle".ljust(32, b"\0")
        + bytes(24)
        # Endless Journey character-list flags from the loopback shard:
        # ContextMenus | AOS | SE | ML (tooltips, context menus, paperdoll books).
        + struct.pack(">I", 0x000001A8),
    ),
    "world": (
        b"\x1b" + struct.pack(">IIHHHHB", 0x11223344, 0, 400, 1000, 1000, 0, 0)
    ).ljust(37, b"\0")
    + b"\x55",
    # An equipped backpack, its open window, then a stack of gold.
    "container": bytes.fromhex("2e 40000002 0e75 00 15 11223344 0000")
    + bytes.fromhex("24 40000002 003c 0000")
    + bytes.fromhex("25 40000010 0eed 00 0005 000a 0014 00 40000002 0444")
    + variable(
        0xD6, bytes.fromhex("0000 40000010 0000 00000007 000f9f4d 0000 00000000")
    )
    + bytes.fromhex(
        "a1 11223344 0078 005a a2 11223344 003c 001e a3 11223344 0050 0032"
    ),
    "gump": gump(
        LAYOUT + "text 44 20 0 2\ntext 32 60 0 3\ntext 218 92 0 4\n",
        ["", "Hello", "Submit", "Enabled", "Message"],
    ),
    "tabs": gump(
        """resizepic 0 0 0x0D60 280 160
button 15 15 0x0FA5 0x0FA6 0 1 0
button 115 15 0x0FA5 0x0FA6 0 2 0
page 1
checkbox 15 65 0x00D2 0x00D3 1 31
text 36 65 0 0
page 2
radio 15 65 0x00D2 0x00D3 0 32
text 36 65 0 1
""",
        ["Show details", "Compact view"],
    ),
    "paperdoll": bytes.fromhex("88 11223344") + b"Hero".ljust(60, b"\0") + bytes([2]),
}


def fixture(client, name):
    if not client.info["offline"]:
        raise Error("OFFLINE_ONLY")
    obs = client.request()
    if name in WORLD_WINDOWS and obs["screen"] == "in-game":
        return client.request("feed", packet=list(PACKETS[name]))
    if obs["screen"] != "login":
        raise Error("NEED_FRESH_CLIENT")
    if name == "login":
        return obs
    if name not in FIXTURES:
        raise Error("UNKNOWN_FIXTURE")

    def act(op, key, text=""):
        return client.request(
            op, target=select(obs, key)["id"], screen=obs["screen"], text=text
        )

    def receive(key):
        return client.request("feed", packet=list(PACKETS[key]))

    obs = act("fill", "login.username", "tester")
    obs = act("fill", "login.password", "fixture")
    obs = act("click", "login.submit")
    obs = receive("servers")
    if name == "servers":
        return obs
    obs = act("click", "server.3")
    receive("relay")
    obs = receive("characters")
    if name == "characters":
        return obs
    if name == "creation":
        return act("click", "characters.new")
    obs = act("dblclick", "character.0")
    # The outgoing character selection must be observed before entering the world.
    obs = client.request("step")
    if obs["last_packet"] != 0x5D:
        raise Error("CHARACTER_SELECTION_FAILED", packet=obs["last_packet"])
    obs = receive("world")
    if name == "gallery":
        return client.request("gallery")
    return receive(name) if name in WORLD_WINDOWS else obs
