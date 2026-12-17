"""Exercise the submission interface and re-parse native evidence for 200 solutions."""

import argparse
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

os.environ["OPENBLAS_NUM_THREADS"] = "1"

from audit_batch import optical

from edf.batch import drainage, solar
from edf.core import check, digest, read, save
from edf.retrofit import facade, release, storm


def replay(args):
    root, tid, expected, folder = args
    task, _ = release.inspect(root, tid)
    plan = expected["design"]
    label = expected["status"]
    name = tid + "-" + label
    design = folder / (name + ".json")
    save(design, plan)
    actual, out = release.verify(root, tid, design)
    check(
        all(actual.get(k) == v for k, v in expected.items()),
        name + " replay mismatch " + actual.get("reason", ""),
    )
    check(read(out / "receipt.json") == actual, "corrupt receipt")
    for k, sha in actual["artifacts"].items():
        check(digest(out / k) == sha, "corrupt artifact " + k)
    if task["domain"] == "light":
        for key, room in task["rooms"].items():
            w = out / key
            geom = solar.room(room["geometry"], facade.PRODUCTS[plan[key]])[0]
            check(geom == (w / "room.rad").read_text(), "wrong geometry")
            row = optical(lambda path: (w / path).read_bytes(), folder / "prep")
            check(row == actual["metrics"][key], "optical evidence mismatch")
    else:
        for step, results in actual["metrics"].items():
            for event, values in results.items():
                base = out / step
                model = storm.network(task["site"], task["options"], plan, event, step)
                check(model == (base / (event + ".inp")).read_text(), "wrong network")
                parsed = drainage.parse((base / (event + ".rpt")).read_text(), False)
                check(parsed == values, "hydraulic evidence mismatch")
    return name, out


def run(root, certificates, jobs):
    records = read(certificates)
    check(len(records) == 100, "expected 100 records")
    with TemporaryDirectory() as temp:
        folder = Path(temp)
        release.prepare(root, folder)
        items = [
            (root, k, r["replay"][status], folder)
            for k, r in records.items()
            for status in ("PASS", "FAIL")
        ]
        result = root / "build/retrofit100"
        result.mkdir(parents=True, exist_ok=True)
        archive = result / "evidence.zip"
        with (
            ProcessPoolExecutor(jobs) as pool,
            ZipFile(archive, "w", ZIP_DEFLATED, compresslevel=2) as z,
        ):
            for i, (name, path) in enumerate(pool.map(replay, items), 1):
                for f in path.rglob("*"):
                    if f.is_file():
                        z.write(f, name + "/" + str(f.relative_to(path)))
                if i % 20 == 0:
                    print(i, "receipts checked", flush=True)
        with ZipFile(archive) as z:
            check(z.testzip() is None, "archive CRC")
            check(sum(k.endswith("receipt.json") for k in z.namelist()) == 200, "receipt count")
        save(
            result / "evidence.json",
            dict(
                projects=len(records),
                replays=len(items),
                sha256=digest(archive),
                catalog_sha256=digest(root / release.CATALOG / "tasks.jsonl"),
            ),
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--audit", type=Path, default=Path("build/retrofit100/audit.json"))
    parser.add_argument("--jobs", type=int, default=8, choices=range(1, 33))
    args = parser.parse_args()
    run(args.root.resolve(), args.audit, args.jobs)
