"""Shared helpers for differential polish tests."""

from __future__ import annotations

import copy
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DIFF = ROOT / "tools/blooduo/differential"
for entry in (str(DIFF), str(ROOT / "tools/blooduo"), str(ROOT / "tools/blooduo/recording")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

DEFAULT_DATA = Path.home() / "Downloads/Ultima Online Classic"
if "BLOODUO_DATA_DIR" not in os.environ and DEFAULT_DATA.is_dir():
    os.environ["BLOODUO_DATA_DIR"] = str(DEFAULT_DATA)

from cases import CASE_BUILDERS, materialize_cases, mock_streams  # noqa: E402
from comparator import Stream, load_stream  # noqa: E402


def temp_dir(test, prefix="blooduo-diff-") -> Path:
    tmp = tempfile.TemporaryDirectory(prefix=prefix)
    if isinstance(test, type):
        test.addClassCleanup(tmp.cleanup)
    else:
        test.addCleanup(tmp.cleanup)
    return Path(tmp.name)


def make_stream_from_doc(doc: dict) -> Stream:
    return Stream(
        client=doc["client"],
        label=doc.get("label", "mock"),
        metadata=copy.deepcopy(doc.get("metadata") or {}),
        checkpoints=copy.deepcopy(doc.get("checkpoints") or []),
        results=copy.deepcopy(doc.get("results") or []),
        source="test",
    )


def real_doc(doc: dict, *, client: str | None = None) -> dict:
    """Promote a hand-authored mock doc to a real-labelled stream for tests."""
    out = copy.deepcopy(doc)
    out["label"] = "real"
    if client:
        out["client"] = client
    out["metadata"]["label"] = "real"
    if client:
        out["metadata"]["client"] = client
    return out
