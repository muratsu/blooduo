"""Offline-only session launch guard for replay and capture."""

from __future__ import annotations

import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

try:
    from .schema import RecordingError
except ImportError:
    from schema import RecordingError

import client as blooduo_client


def launch_offline(options: dict, *, launcher=None):
    """Launch a headless offline client. Any shard endpoint is rejected."""
    if options.get("connect"):
        raise RecordingError("SHARD_CONNECTION_FORBIDDEN")
    if options.get("profile"):
        raise RecordingError("SHARD_CONNECTION_FORBIDDEN")
    opts = dict(options)
    opts.pop("connect", None)
    opts.pop("profile", None)
    opts["window"] = False
    opts["read_only"] = False
    launch_fn = launcher or blooduo_client.launch
    info = launch_fn(opts)
    if not info.get("offline") or info.get("window"):
        raise RecordingError("SHARD_CONNECTION_FORBIDDEN")
    return info
