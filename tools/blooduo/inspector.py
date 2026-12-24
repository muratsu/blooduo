"""Write a portable, local inspection report from one synchronized observation."""

import base64
import json
from html import escape
from pathlib import Path

from commands import capture, execute


def report(client, destination=None):
    obs = capture(client, {"observe": True, "full": True})
    image = base64.b64encode(Path(obs.pop("image")).read_bytes()).decode()
    events = execute(client, "events", {"last": 48})
    output = Path(destination or client.path / "inspect.html")
    data = json.dumps(
        {"observation": obs, "events": events}, ensure_ascii=True
    ).replace("<", "\\u003c")
    template = Path(__file__).with_name("inspect.html").read_text()
    output.write_text(
        template.replace("IMAGE_DATA", image)
        .replace("SESSION_NAME", escape(client.id))
        .replace("REPORT_DATA", data)
    )
    return {"path": str(output.resolve()), "screen": obs["screen"], "tick": obs["tick"]}
