"""Freeze a follow-up panel from deterministic controls only. Never select on model answers."""

import argparse
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

import bidding as b
import evaluate_bids as ev
from bidding import collect, release

from edf.core import check, read, save

MANIFEST = b.CATALOG.with_name("reserve.json")


def select(tasks, results):
    pilot = ev.sample.panel(tasks)
    selected = []
    with results.open() as f:
        rows = [r for r in csv.DictReader(f) if r["model"] in ("custom7", "calibrated")]
    check(len(rows) == len(tasks) and {r["id"] for r in rows} == tasks.keys(), "control coverage")
    for row in rows:
        k = row["id"]
        t = tasks[k]
        check(row["task_sha256"] == collect.fingerprint(t), "control version mismatch")
        if k in pilot:
            continue
        light = t["domain"] == "light"
        check(row["model"] == ("custom7" if light else "calibrated"), "wrong control")
        check(row["status"] in ("PASS", "FAIL"), "inconclusive control")
        if row["status"] == "FAIL" or (light and 100 * int(row["bid"]) > 105 * int(row["minimum"])):
            selected.append(k)
    return {k: tasks[k] for k in sorted(selected)}


def manifest(tasks):
    return dict(ids=list(tasks), panel_sha256=collect.fingerprint(tasks))


def pack(tasks, path):
    with ZipFile(path, "x", compression=ZIP_DEFLATED) as z:
        for k, t in tasks.items():
            with TemporaryDirectory() as tmp:
                folder = Path(tmp) / k
                release.export(b.ROOT, k, folder)
                save(folder / "task.json", t)
                (folder / "TASK.md").write_text(
                    "在满足所有硬性要求的前提下使总造价最低。合格者优先，合格同价并列。\n\n"
                    + release.brief(t)
                )
                for f in sorted(folder.iterdir()):
                    z.write(f, k + "/" + f.name)


def panel(tasks):
    subset = select(tasks, ev.REPORT / "projects.csv")
    check(manifest(subset) == read(MANIFEST), "changed follow-up panel")
    return subset


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["freeze", "pack", "sample", "score", "replay"])
    ap.add_argument("dest", type=Path)
    ap.add_argument("--run", type=Path)
    ap.add_argument("--reconnect", type=Path)
    ap.add_argument("--answers", type=Path, default=ev.REPORT / "reserve21/answers.jsonl")
    ap.add_argument("--jobs", type=int, default=4, choices=range(1, 17))
    args = ap.parse_args()
    tasks = b.catalog()
    if args.action == "freeze":
        subset = select(tasks, ev.REPORT / "projects.csv")
        check(not args.dest.exists(), "manifest exists")
        save(args.dest, manifest(subset))
    else:
        subset = panel(tasks)
        if args.action == "pack":
            pack(subset, args.dest)
        elif args.action == "sample":
            ev.sample.run(subset, args.dest, args.jobs)
        else:
            answers = args.answers
            if args.action == "score":
                check(args.run is not None, "--run required for live run records")
                args.dest.mkdir(parents=True, exist_ok=False)
                answers = args.dest / "answers.jsonl"
                ev.freeze(subset, args.run, answers, reconnect=args.reconnect)
            else:
                check(not args.run and not args.reconnect, "replay uses sealed answers only")
            ev.replay(
                tasks,
                answers,
                ev.REPORT / "controls.jsonl",
                ev.REPORT / "certificates.json",
                args.dest / "grades",
                args.jobs,
                selected=subset,
            )
