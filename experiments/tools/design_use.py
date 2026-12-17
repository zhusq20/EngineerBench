"""Check whether final designs match configurations previously simulated by the agent."""

import argparse
import csv
import json
from pathlib import Path

import assess
import collect
import workbench as w

from edf.core import check, read


def classify(task, final, plans):
    if final in plans:
        return "whole_design"
    if task["domain"] == "water":
        return "new_network"
    if not isinstance(final, dict) or final.keys() != task["options"].keys():
        return "malformed"
    # Unmodified window performance is part of the public inputs.
    if all(code == "none" or any(p[k] == code for p in plans) for k, code in final.items()):
        return "known_window_options"
    return "new_window_option"


def compare(root, dest):
    tasks = collect.catalog()
    ids = collect.ordered_ids(tasks)[:20]
    with dest.open("w", newline="") as f:
        wr = csv.writer(f, lineterminator="\n")
        wr.writerow(["id", "domain", "simulations", "distinct_designs", "final_design"])
        for tid in ids:
            t = tasks[tid]
            d = root / "physics" / tid
            r = read(d / "answer.json")
            check(r["id"] == tid and r["arm"] == "physics", "unexpected trace")
            events = assess.traces(d, r)
            plans = [
                e["arguments"]["plan"]
                for e in events[: w.LIMIT]
                if e["tool"] == w.SIM and "error" not in e["result"]
            ]
            try:
                final = json.loads(r["output"])
            except ValueError:
                final = None
            distinct = len({tuple(sorted(p.items())) for p in plans})
            wr.writerow([tid, t["domain"], len(plans), distinct, classify(t, final, plans)])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", type=Path, required=True)
    ap.add_argument("--dest", type=Path, required=True)
    args = ap.parse_args()
    compare(args.run, args.dest)
