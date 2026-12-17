"""Summarize only the sites and tasks whose evidence has already been audited."""

import csv
import json
from pathlib import Path

from edf.core import check, digest, read


def inventory(root):
    base = root / "build"
    pilot = read(root / "reports/replay.json")
    check(pilot["ok"], "pilot replay failed")
    for rec in pilot["runs"]:
        check(
            digest(base / "tasks" / rec["id"] / "task.json") == rec["task_sha256"], "pilot updated"
        )
    yield ("water", "Loenen", "native_network", "NL", "Loenen", "R1 R2 R3", 3)
    yield ("light", "Toronto", "native_room", "CA", "DA 200", "D1 D2 D3", 3)
    for domain in ("water", "light"):
        folder = base / "batch" / domain
        audit = read(root / f"reports/{domain}_audit.json")
        check(digest(folder / "tasks.jsonl") == audit["catalog"], "run audit_batch.py first")
        sites = {}
        for t in map(json.loads, (folder / "tasks.jsonl").read_text().splitlines()):
            s = t["site"]
            if domain == "water":
                fields = (
                    ("native_network", "NL")
                    if s["id"].startswith("NL")
                    else ("municipal_reach", "CA")
                )
                ref = s["source"]["city"]
            else:
                fields = ("reconstructed_room", "CH")
                ref = "building-" + str(s["source"]["building_id"])
            sites.setdefault((domain, s["id"], *fields, ref), []).append(t["id"])
        check(len(sites) == audit["sites"], "incorrect count")
        for k, v in sorted(sites.items()):
            yield (*k, " ".join(v), len(v))


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    rows = list(inventory(root))
    with (root / "reports/site_catalog.csv").open("w", newline="", encoding="utf8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(
            ["domain", "site", "model_basis", "country", "source_reference", "tasks", "count"]
        )
        writer.writerows(rows)
    print(len(rows), "sites,", sum(r[-1] for r in rows), "tasks")
