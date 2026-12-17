"""Check a new set of feasible designs on both SWMM step pairs after freezing the catalog."""

import argparse
import json
import os
import random
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

os.environ["OPENBLAS_NUM_THREADS"] = "1"

from edf.core import read, save
from edf.retrofit import baselines, judge, release, storm


def compare(item):
    task, index, plan = item
    if plan is None:
        rng = random.Random(f"routing-audit-v1/{task['id']}/{index}")
        plan = baselines.greedy(task, lambda k, c, p: rng.random())
    judge.validate(task, plan)
    metrics = {s: storm.simulate(task["site"], task["options"], plan, s) for s in storm.STEPS}

    def decision(pair):
        reasons = judge.hydraulic(task, [metrics[s] for s in pair])
        if reasons is None:
            return "UNVERIFIED"
        return "FAIL" if reasons else "PASS"

    return dict(
        id=task["id"],
        trial=index,
        design=plan,
        metrics=metrics,
        standard=decision(storm.STEPS[:2]),
        refined=decision(storm.STEPS[2:]),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--jobs", type=int, default=8, choices=range(1, 49))
    parser.add_argument(
        "--replay",
        type=Path,
        help="check PASS and FAIL designs in an audit.json instead of new draws",
    )
    args = parser.parse_args()

    catalog = args.root / release.CATALOG / "tasks.jsonl"
    ids = [
        r["id"] for r in map(json.loads, catalog.read_text().splitlines()) if r["domain"] == "water"
    ]
    tasks = [release.inspect(args.root, k)[0] for k in ids]
    if args.replay:
        certificates = read(args.replay)
        items = [
            (t, label, certificates[t["id"]]["replay"][label]["design"])
            for label in ("PASS", "FAIL")
            for t in tasks
        ]
        name = "routing-replay.json"
    else:
        items = [(t, i, None) for i in range(12) for t in tasks]
        name = "routing.json"
    with ProcessPoolExecutor(args.jobs) as pool:
        audit = list(pool.map(compare, items))
    counts = Counter(r["standard"] + "/" + r["refined"] for r in audit)
    save(
        args.root / "build/retrofit100" / name,
        dict(
            catalog=read(args.root / release.CATALOG / "manifest.json")["catalog_sha256"],
            counts=dict(counts),
            runs=audit,
        ),
    )
    print(counts)
