"""Optional independent check for trusted local run logs only. Executes recorded Python."""

import argparse
import tempfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import assess
import collect
import workbench as w

from edf.core import check, read, save


def repeat(item):
    root, arm, t = item
    folder = root / arm / t["id"]
    r = read(folder / "answer.json")
    events = assess.traces(folder, r)
    counts = Counter()
    with tempfile.TemporaryDirectory() as tmp:
        b = w.Workbench(t, arm, tmp)
        for event in events:
            result = b.call(event["tool"], event["arguments"])
            counts["calls"] += 1
            if result != event["result"]:
                counts["different_" + event["tool"]] += 1
            if event["index"] <= w.LIMIT and "error" not in event["result"]:
                counts[event["tool"]] += 1
                if event["tool"] == w.SIM:
                    cols = (
                        {"peak", "volume", "flood", "storage"}
                        if t["domain"] == "water"
                        else {"am", "pm", "regular", "beam_error"}
                    )
                    check(
                        all(set(row) == cols for row in event["result"].values()),
                        "unexpected fields",
                    )
    return t["id"], arm, counts


def audit(root, dest, jobs):
    tasks = collect.catalog()
    spec = read(root / "protocol.json")
    items = [(root, arm, tasks[k]) for k in spec["ids"] for arm in spec["arms"]]
    with ProcessPoolExecutor(jobs) as pool:
        results = list(pool.map(repeat, items))
    counts = sum((c for k, a, c in results), Counter())
    drift = [dict(id=k, arm=a) for k, a, c in results if any(x.startswith("different_") for x in c)]
    save(dest, dict(sessions=len(results), totals=dict(counts), different=drift))
    print(dict(counts), drift, flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--trusted-run", type=Path, required=True)
    ap.add_argument("--dest", type=Path, required=True)
    ap.add_argument("--jobs", type=int, default=8)
    opts = ap.parse_args()
    audit(opts.trusted_run, opts.dest, opts.jobs)
