"""Audit each fixture in an offline client, independent of attached sessions."""

from collections import Counter

from client import Client, ROLES, launch
from commands import audit
from fixtures import FIXTURES, fixture


def run():
    coverage = {
        kind: {"role": role, "fixtures": [], "nodes": 0} for kind, role in ROLES.items()
    }
    reports = {}
    counts = Counter()
    info = launch({})
    with Client(info["session"]) as client:
        try:
            for name in FIXTURES:
                client.request("reset")
                obs = fixture(client, name)
                issues = list(audit(obs))
                counts.update(row["issue"] for row in issues)
                kinds = Counter(n["kind"] for n in obs["nodes"])
                for kind, total in kinds.items():
                    entry = coverage.setdefault(
                        kind, {"role": "unknown", "fixtures": [], "nodes": 0}
                    )
                    entry["fixtures"].append(name)
                    entry["nodes"] += total
                reports[name] = {
                    "screen": obs["screen"],
                    "nodes": len(obs["nodes"]),
                    "roles": dict(Counter(n["role"] for n in obs["nodes"])),
                    "issues": issues,
                }
        finally:
            client.request("stop", tree=False)
    return {
        "issues": dict(counts),
        "kinds": coverage,
        "unseen": sorted(k for k, v in coverage.items() if not v["nodes"]),
        "fixtures": reports,
    }
