"""Run independent scenarios in isolated clients and generate a local report."""

import json
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from html import escape
from pathlib import Path

from client import HOME, ROOT, Error, atomic, private
from performance import SUITE as PERFORMANCE_MANIFEST
from scenario import run
from scenario_validation import read_scenario


def files(path):
    if not path.is_dir():
        return [path]
    # The native benchmark matrix has its own runner and schema.
    return sorted(p for p in path.rglob("*.json") if p.resolve() != PERFORMANCE_MANIFEST)


def selected(paths, changed):
    if not changed:
        return paths
    packages = set()
    for path in changed:
        if path in paths:
            continue
        try:
            packages.add(path.relative_to(ROOT / "blood/packages").parts[0])
        except ValueError:
            return paths
    plans = []
    for path in paths:
        try:
            affected = read_scenario(path).get("packages")
        except Error:
            # Keep invalid files in the watch report until they are repaired.
            plans.append(path)
            continue
        if path in changed or not affected or packages.intersection(affected):
            plans.append(path)
    return plans or paths


def suite(path, jobs=1, watch=False):
    if not 1 <= jobs <= 8:
        raise Error("WORKER_LIMIT")
    path = path.resolve()

    def scan():
        return {
            p: p.stat().st_mtime_ns
            for p in files(path) + list((ROOT / "blood/packages").rglob("*.blood"))
        }

    previous = {}
    while True:
        current = scan()
        if current == previous:
            time.sleep(0.5)
            continue
        changed = {
            p
            for p in current.keys() | previous.keys()
            if current.get(p) != previous.get(p)
        }
        plans = selected(files(path), changed if previous else set())
        previous = current
        if not plans:
            raise Error("EMPTY_SUITE")

        def one(file):
            try:
                return run(file)
            except Error as error:
                return {"scenario": file.name, "passed": False, **error.data}

        with ThreadPoolExecutor(max_workers=jobs) as pool:
            results = list(pool.map(one, plans))
        directory = Path(tempfile.mkdtemp(dir=private(HOME), prefix="suite-"))
        report = {
            "passed": all(r["passed"] for r in results),
            "results": results,
            "directory": str(directory),
        }
        atomic(directory / "report.json", report)
        html = [
            '<!doctype html><meta charset="utf-8"><title>BloodUO tests</title>',
            "<style>body{background:#121a23;color:#f5efdf;font:16px system-ui;margin:3em}a{color:#70dad0}img{max-width:32%;vertical-align:top}section{border-top:1px solid #456}</style><h1>BloodUO tests</h1>",
        ]
        for r in results:
            html.append(
                f"<section><h2>{'PASS' if r['passed'] else 'FAIL'} · {escape(r['scenario'])}</h2>"
            )
            if "directory" in r:
                root = Path(r["directory"])
                html.append(
                    f'<a href="{root.as_uri()}/report.json">Step details</a><p>'
                )
                for image in sorted(root.glob("*.png")):
                    html.append(
                        f'<a href="{image.as_uri()}"><img src="{image.as_uri()}" alt="{escape(image.name)}"></a>'
                    )
            html.append("</section>")
        (directory / "index.html").write_text("".join(html))
        if not watch:
            if not report["passed"]:
                raise Error("SUITE_FAILED", **report)
            return report
        print(json.dumps(report), flush=True)
