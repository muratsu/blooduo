"""Shared helpers for the recording/replay polish tests."""

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "tools/blooduo"
RECORDING = TOOLS / "recording"
EXAMPLES = RECORDING / "examples"

for entry in (str(TOOLS), str(RECORDING)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

DEFAULT_DATA = Path.home() / "Downloads" / "Ultima Online Classic"
if "BLOODUO_DATA_DIR" not in os.environ and DEFAULT_DATA.is_dir():
    os.environ["BLOODUO_DATA_DIR"] = str(DEFAULT_DATA)


def temp_dir(test, prefix="blooduo-rec-"):
    tmp = tempfile.TemporaryDirectory(prefix=prefix)
    test.addCleanup(tmp.cleanup)
    return Path(tmp.name)


def copy_bundle(source: Path, target: Path) -> Path:
    shutil.copytree(source, target)
    return target


def write_jsonl(path: Path, rows: list[dict]):
    path.write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def scan_tree(root: Path, needles: list[str]) -> list[tuple[str, str]]:
    hits = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        data = path.read_bytes()
        for needle in needles:
            if needle.encode() in data:
                hits.append((str(path.relative_to(root)), needle))
    return hits
