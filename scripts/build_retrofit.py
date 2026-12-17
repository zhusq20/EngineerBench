"""Rebuild the hundred public briefs and private qualification evidence from pinned inputs."""

import argparse
import os
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

os.environ["OPENBLAS_NUM_THREADS"] = "1"

from edf.batch import solar, sources
from edf.core import check, save
from edf.retrofit import audit, facade, planning, storm


def build(root, dest, jobs):
    check(not dest.exists() or not any(dest.iterdir()), "choose a new output directory")
    private = dest / "build/retrofit100"
    private.mkdir(parents=True, exist_ok=True)
    raw = sources.fetch(root, "water")
    sources.fetch(root, "light")
    with TemporaryDirectory(prefix="edf100-") as tmp, ProcessPoolExecutor(jobs) as pool:
        folder = Path(tmp)
        solar.setup(raw, folder)
        floors = dict(facade.floors(raw))
        print("floor candidates", len(floors), flush=True)
        rows = defaultdict(dict)
        items = [((s, k), r, folder) for s, rooms in floors.items() for k, r in enumerate(rooms, 1)]
        for (s, k), r in pool.map(facade.panel_sweep, items):
            rows[s][f"W{k}"] = r
        save(private / "facade.json", rows)
        print("first optical sweep complete", flush=True)
        cases = [
            r
            for r in pool.map(
                planning.floor_case, [(s, v, list(rows[s].values())) for s, v in floors.items()]
            )
            if r
        ]
        high = defaultdict(dict)
        # Keep a reserve in case higher-precision measurements disqualify a witness.
        items = [
            (t["id"], k, v, list(t["options"][k]), folder)
            for t, _, _ in cases[:84]
            for k, v in t["rooms"].items()
        ]
        for tid, k, row in pool.map(facade.confirmation, items):
            high[tid][k] = row
        save(private / "confirmation.json", high)
        print("confirmation complete", len(high), flush=True)
        candidates = list(pool.map(storm.single_sweep, storm.streets(raw)))
        save(private / "drainage.json", candidates)
        stable = [r for r in candidates if planning.stable_reach(r)]
        water = list(pool.map(planning.street_case, stable))
        check(len(water) == 19 and all(water), "unexpected drainage qualification")
        inputs = [(case, rec[3], None, folder) for case, rec in zip(water, stable, strict=True)]
        for case in cases[:84]:
            tid = case[0]["id"]
            if planning.confirm_floor(case, rows[tid], high[tid]):
                inputs.append((case, rows[tid], high[tid], folder))
            if len(inputs) == 100:
                break
        check(len(inputs) == 100, "insufficient jointly feasible projects")
        print("qualifying projects", len(inputs), flush=True)
        outputs = list(pool.map(audit.qualify, inputs))
        from edf.retrofit.release import publish

        publish(dest, [(args[0][0], out) for args, out in zip(inputs, outputs, strict=True)])
        print("released", dest, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--dest", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=8, choices=range(1, 65))
    args = parser.parse_args()
    build(args.root.resolve(), args.dest.resolve(), args.jobs)
