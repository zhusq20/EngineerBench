"""Measure all made-to-order shades, without changing the frozen product dictionary."""

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "oneshot"))
import collect

from edf.batch import solar
from edf.core import check
from edf.retrofit import facade, release

SHADES = {"none": None}
for prefix, start, end, edge, count in [
    ("H", 15, 95, "top", 1),
    ("B", 10, 35, "top", 3),
    ("L", 15, 75, "left", 1),
    ("R", 15, 75, "right", 1),
]:
    for cm in range(start, end + 1, 5):
        SHADES[f"{prefix}{cm}"] = dict(edge=edge, count=count, depth_cm=cm)


def sweep(args):
    tid, k, room, minimum, folder = args
    regular, higher = {}, {}
    for code, shape in SHADES.items():
        with TemporaryDirectory(dir=folder) as tmp:
            r = regular[code] = solar.simulate(room, shape, Path(tmp), sampling=facade.SAMPLING)
        if facade.daylight(r, regular["none"], minimum) is None or not facade.ray_ok(r):
            continue
        with TemporaryDirectory(dir=folder) as tmp:
            higher[code] = solar.simulate(room, shape, Path(tmp), sampling=((4, 8192), (5, 12288)))
    return tid, k, regular, higher


def run(dest, jobs):
    tasks = collect.catalog()
    with TemporaryDirectory() as d, dest.open("x") as f:
        folder = Path(d)
        release.prepare(collect.ROOT, folder)
        items = [
            (tid, k, r, tasks[tid]["retain_pct"][k], folder)
            for tid in collect.ordered_ids(tasks)
            for k, r in tasks[tid].get("rooms", {}).items()
        ]
        with ProcessPoolExecutor(jobs) as pool:
            for i, row in enumerate(pool.map(sweep, items), 1):
                check(row[2]["none"] == tasks[row[0]]["baseline"][row[1]], "baseline drift")
                print(json.dumps(row, separators=(",", ":")), file=f, flush=True)
                if i % 40 == 0:
                    print(i, "of", len(items), flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dest", type=Path, required=True)
    ap.add_argument("--jobs", type=int, default=8)
    args = ap.parse_args()
    run(args.dest, args.jobs)
