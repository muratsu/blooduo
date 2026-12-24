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
        finally:
            client.request("stop", tree=False)


if __name__ == "__main__":
    main(sys.argv[1])
