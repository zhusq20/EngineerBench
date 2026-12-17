"""Replay the final submissions in a clean root with only public inputs and weather."""

import argparse
import os
import shutil
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

os.environ["OPENBLAS_NUM_THREADS"] = "1"
from analyze import get

from edf.core import check, digest, save
from edf.retrofit import release


def replay(item):
    root, tid, arm, record = item
    label = tid + "-" + arm
    if record["plan"] is None:
        check(not record["static"]["legal"], "missing valid submission")
        return label, "NO_DESIGN", None
    design = root / (label + ".json")
    save(design, record["plan"])
    actual, folder = release.verify(root, tid, design)
    if not record["static"]["legal"]:
        check(actual["status"] == "FAIL" and "metrics" not in actual, label + " static drift")
        return label, "REJECTED", folder
    for key, val in record["physical"].items():
        check(actual.get(key) == val, label + " result drift: " + key)
    for f, sha in actual["artifacts"].items():
        check(digest(folder / f) == sha, label + " digest mismatch")
    return label, actual["status"], folder


def recheck(root, run, out, jobs):
    projects = get(root, run)
    out.mkdir(parents=True, exist_ok=True)
    archive = out / "evidence.zip"
    with TemporaryDirectory(prefix="eb-eval-check-") as tmp:
        staging = Path(tmp)
        shutil.copytree(root / release.CATALOG, staging / release.CATALOG)
        weather = Path("data/batch/raw/zh.zip")
        (staging / weather.parent).mkdir(parents=True)
        if (root / weather).exists():
            shutil.copyfile(root / weather, staging / weather)
        tasks = [
            (staging, tid, arm, h[-1])
            for tid, (_, streams) in projects.items()
            for arm, h in streams.items()
        ]
        statuses = {}
        with (
            ProcessPoolExecutor(jobs) as pool,
            ZipFile(archive, "w", compression=ZIP_DEFLATED, compresslevel=2) as z,
        ):
            for name, status, folder in pool.map(replay, tasks):
                statuses[name] = status
                if folder:
                    for f in sorted(folder.rglob("*")):
                        if f.is_file():
                            z.write(f, name + "/" + str(f.relative_to(folder)))
                if len(statuses) % 50 == 0:
                    print(len(statuses), "checked", flush=True)
        with ZipFile(archive) as z:
            check(z.testzip() is None, "archive CRC")
        save(
            out / "recheck.json",
            dict(
                counts=dict(Counter(statuses.values())),
                sha256=digest(archive),
                catalog_sha256=digest(root / release.CATALOG / "tasks.jsonl"),
                cases=statuses,
            ),
        )
        print(Counter(statuses.values()), flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=Path.cwd())
    ap.add_argument("--run", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--jobs", type=int, default=12)
    args = ap.parse_args()
    recheck(args.root, args.run, args.out, args.jobs)
