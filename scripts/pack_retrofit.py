"""Package public inputs only. Give each participant a single extracted project directory."""

import argparse
import csv
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

os.environ["OPENBLAS_NUM_THREADS"] = "1"

from edf.core import check, read
from edf.retrofit import release


def pack(root, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    index = io.StringIO()
    writer = csv.writer(index, lineterminator="\n")
    writer.writerow(["project", "domain", "source", "locations", "budget", "brief"])
    catalog = root / release.CATALOG / "tasks.jsonl"
    tasks = list(map(json.loads, catalog.read_text().splitlines()))
    check(len(tasks) == len({t["id"] for t in tasks}) == 100, "incomplete catalog")
    with ZipFile(dest, "x", ZIP_DEFLATED, compresslevel=6) as z:
        for t in tasks:
            tid = t["id"]
            with TemporaryDirectory() as tmp:
                folder = Path(tmp) / tid
                release.export(root, tid, folder)
                check(t == read(folder / "task.json"), "export mismatch")
                for f in sorted(folder.iterdir()):
                    z.write(f, tid + "/" + f.name)
            source = (
                t["site"]["source"]["city"]
                if t["domain"] == "water"
                else "plan-" + str(t["rooms"]["W1"]["source"]["plan_id"])
            )
            writer.writerow(
                [tid, t["domain"], source, len(t["options"]), t["budget"], tid + "/TASK.md"]
            )
        z.writestr("index.csv", index.getvalue())
        z.writestr(
            "README.md",
            "# EngineerBench · 100 道联合改造题\n\n从 index.csv 选择一个项目。每个目录都可单独使用。先读 TASK.md 和 RULES.md，再根据 task.json 及工程文件试算。以 blank.json 为模板，在题包外提交一份完整的 JSON 设计。题目只用于模拟研究，未做现场校准。\n",
        )
    with ZipFile(dest) as z:
        check(z.testzip() is None, "archive CRC")
        check(sum(n.endswith("/TASK.md") for n in z.namelist()) == 100, "missing brief")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("archive", type=Path)
    a = parser.parse_args()
    pack(a.root.resolve(), a.archive)
