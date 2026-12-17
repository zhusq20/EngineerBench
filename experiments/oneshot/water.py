"""Complete the drainage domain once, retaining every previously issued project."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import collect

from edf.core import check, digest, read
from edf.retrofit import release


def remaining(tasks):
    order = collect.ordered_ids(tasks)
    return [k for k in order[20:] if tasks[k]["domain"] == "water"]


def extend(run, jobs):
    tasks = collect.catalog()
    ids = remaining(tasks)
    spec = read(run / "protocol.json")
    check(spec["collector"] == digest(Path(collect.__file__)), "collector changed")
    check(spec["ids"] == collect.ordered_ids(tasks) and len(ids) == 15, "order changed")
    check(
        spec["catalog_sha256"] == digest(collect.ROOT / release.CATALOG / "tasks.jsonl")
        and spec["prompt_source"] == digest(Path(collect.protocol.__file__)),
        "inputs changed",
    )
    check(
        all((run / tid / "answer.json").exists() for tid in spec["ids"][:20]),
        "requires initial panel",
    )
    with ThreadPoolExecutor(jobs) as pool:
        list(pool.map(lambda k: collect.take(tasks[k], run, spec["model"], spec["effort"]), ids))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", type=Path, required=True)
    ap.add_argument("--jobs", type=int, default=3, choices=range(1, 9))
    args = ap.parse_args()
    extend(args.run.resolve(), args.jobs)
