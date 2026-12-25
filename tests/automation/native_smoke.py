"""Explicit offline native-window smoke test with installed assets."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/blooduo"))
from client import Client, launch
from commands import execute


def main(data_dir):
    info = launch({"window": True, "data_dir": data_dir, "timeout": 240})
    with Client(info["session"]) as client:
        try:
            print("Session", client.path, flush=True)
            execute(client, "fixture", {"name": "gump"})
            for layer in ("full", "world", "ui"):
                result = execute(
                    client,
                    "screenshot",
                    {"layer": layer, "output": str(client.path / f"{layer}.png")},
                )
                print(result, flush=True)
                assert result["backend"] == "metal"
                assert result["size"] == (640, 480)
            assert execute(client, "capabilities", {})["backend"] == "metal"
            print(execute(client, "perf", {}))
            execute(client, "reset", {})
            execute(client, "fixture", {"name": "world"})
            execute(client, "press", {"key": "enter"})
            execute(client, "type", {"text": "WASD is text"})
            chat = client.request(layer="ui")
            assert chat["keyboard_owner"]
            line = chat["_image"].crop((0, chat["height"] - 18, 160, chat["height"]))
            assert len(line.getcolors(4096) or []) > 2  # Glyphs, caret and background.
            execute(client, "press", {"key": "enter"})
            sent = client.request("step")
            assert sent["last_packet"] == 0xAD and not sent["keyboard_owner"]
            assert not any(e["kind"] == "walk-request" for e in execute(client, "events", {})["events"])
            execute(client, "reset", {})
            execute(client, "fixture", {"name": "container"})
            # Inspect the item itself, excluding the +/- badge at (+12,+10).
            execute(client, "mousedown", {"target": "container.1073741826.item.1073741840"})
            for x, y in [(440, 330), (520, 220)]:
                client.request("hover", x=x, y=y)
                held = client.request(layer="ui")
                assert held["held_item"]["serial"] == 0x40000010
                assert held["_image"].crop((x-12, y-12, x+12, y+10)).getbbox()
            execute(client, "reset", {})
            execute(client, "fixture", {"name": "container"})
            moved = execute(
                client, "move", {"target": "container.1073741826", "to": [100, 90]}
            )
            assert moved["window"]["x"] == 100
            dropped = execute(
                client,
                "drag",
                {"target": "container.1073741826.item.1073741840", "to": [160, 150]},
            )
            assert dropped["drop_target"]["serial"] == 0x40000002
            assert dropped["drop_target"]["x"] == 60
            assert not client.request(tree=False)["held_item"]
            execute(client, "reset", {})
            execute(client, "fixture", {"name": "gallery"})
            execute(client, "click", {"target": "gallery.combobox"})
            execute(client, "click", {"target": "gallery.combobox.option.1"})
            execute(
                client, "expect", {"target": "gallery.combobox", "is": {"selected": 1}}
            )
            gallery = execute(
                client,
                "screenshot",
                {"target": "gallery", "output": str(client.path / "gallery.png")},
            )
            assert gallery["backend"] == "metal" and gallery["size"] == (380, 240)
        finally:
            client.request("stop", tree=False)


if __name__ == "__main__":
    main(sys.argv[1])
