"""Replay saved programs and re-simulate all unique legal plans, including intermediate ones.

Only use trusted local run archives in a disposable isolated Linux worker.
"""

import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

import run
from analyze import get

from edf.core import check, save
from edf.retrofit import release


def compute(item):
    task, history, record = item
    re = run.decision(task, record["arm"], history, dict(output=record["output"]))
    return all(re[key] == record[key] for key in ("source", "plan", "static"))


def simulate(item):
    task, record, folder = item
    measured, report = run.assess(task, record["plan"], folder)
    return measured == record["physical"] and report == record["feedback"]


def audit(root, directory, out, jobs):
    data = get(root, directory)
    scripts = {}
    sims = {}
    for tid, (task, streams) in data.items():
        for arm, h in streams.items():
            for i, r in enumerate(h):
                if i == 0 and arm == "sim":
                    continue
                key = f"{tid}/{r['arm']}-{r['round']}"
                scripts[key] = (task, h[:i], r)
                if r["static"]["legal"]:
                    k = (tid, tuple(sorted(r["plan"].items())))
                    if k in sims:
                        other = scripts[sims[k]][2]
                        check(
                            other["physical"] == r["physical"]
                            and other["feedback"] == r["feedback"],
                            "inconsistent duplicate " + key,
                        )
                    sims[k] = key
    with TemporaryDirectory(prefix="edf-audit-") as tmp, ProcessPoolExecutor(jobs) as pool:
        folder = Path(tmp)
        release.prepare(root, folder)
        bad = [k for k, ok in zip(scripts, pool.map(compute, scripts.values())) if not ok]
        print(len(scripts), "decisions, differences", bad, flush=True)
        tasks = [(scripts[k][0], scripts[k][2], folder) for k in sims.values()]
        drift = [k for k, ok in zip(sims.values(), pool.map(simulate, tasks)) if not ok]
        print(len(tasks), "unique simulations, differences", drift, flush=True)
        save(
            out,
            dict(
                decisions=len(scripts),
                different_decisions=bad,
                unique_physical_runs=len(tasks),
                different_simulations=drift,
            ),
        )
        check(not bad and not drift, "see replay exceptions")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=12)
    args = parser.parse_args()
    audit(args.root, args.run, args.out, args.jobs)
