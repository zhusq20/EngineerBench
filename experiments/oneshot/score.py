"""Replay sealed answers with the public verifier. No inference or generated code execution."""

import argparse
import csv
import json
import shutil
import tempfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import collect
import water

# collect loads the original direct-prompt module from experiments/agents100.
from analyze import grade as metrics
from collect import ROOT, fingerprint, protocol

from edf.core import check, digest, read, save
from edf.retrofit import release

QWEN = "Qwen3.6-35B-A3B-Q8_0"


def validate_answer(task, row):
    check(row["id"] == task["id"], "wrong project")
    check(
        row["prompt_sha256"] == fingerprint(protocol.messages(task, "direct", [])),
        "wrong direct prompt",
    )
    check(isinstance(row["output"], str) and row["turns"] == 1, "wrong turn count or output type")
    if row["model"] != QWEN:
        check(
            row["items"].count("userMessage") == 1
            and row["final_messages"] in (0, 1)
            and set(row["items"]) <= {"userMessage", "reasoning", "agentMessage"},
            "unexpected activity",
        )


def freeze(tasks, ids, runs, qwen_zip, dest):
    rows, seen = [], set()
    for run in runs:
        spec = read(run / "protocol.json")
        check(
            spec["ids"] == collect.ordered_ids(tasks) and spec["arm"] == "direct",
            "wrong project order or protocol",
        )
        check(spec["collector"] == digest(Path(collect.__file__)), "changed collector")
        check(
            spec["catalog_sha256"] == digest(ROOT / release.CATALOG / "tasks.jsonl")
            and spec["prompt_source"] == digest(Path(protocol.__file__)),
            "changed inputs",
        )
        for tid in ids:
            record = read(run / tid / "answer.json")
            issued = read(run / tid / "issued.json")
            check(all(record[k] == v for k, v in issued.items()), "issue record mismatch")
            check(
                record["model"] == spec["model"] and record["effort"] == spec["effort"],
                "wrong model",
            )
            check(record["session_sha256"] not in seen, "reused session")
            seen.add(record["session_sha256"])
            validate_answer(tasks[tid], record)
            rows.append(dict(record, client=spec["client"]))
    with ZipFile(qwen_zip) as z:
        old = json.loads(z.read("run/protocol.json"))
        check(
            old["model"] == QWEN
            and old["catalog_sha256"] == digest(ROOT / release.CATALOG / "tasks.jsonl"),
            "wrong baseline",
        )
        for tid in ids:
            r = json.loads(z.read(f"run/{tid}/direct-1.json"))
            check(r["arm"] == "direct" and r["round"] == 1 and r["id"] == tid, "wrong Qwen arm")
            row = dict(
                id=tid,
                model=QWEN,
                turns=1,
                prompt_sha256=r["prompt_sha256"],
                output=r["output"],
                client=old["server"],
                usage=r["usage"],
                seconds=r["elapsed_s"],
                effort="off",
            )
            validate_answer(tasks[tid], row)
            rows.append(row)
    dest.parent.mkdir(exist_ok=True, parents=True)
    with dest.open("x", encoding="utf8") as f:
        for row in rows:
            print(protocol.compact(row), file=f)


def read_answers(path, tasks):
    rows = list(map(json.loads, path.read_text().splitlines()))
    models = sorted({r["model"] for r in rows})
    order = collect.ordered_ids(tasks)
    check(models, "empty answers")
    ids = order[: len(rows) // len(models)]
    extended = order[:20] + water.remaining(tasks)
    if set(r["id"] for r in rows) == set(extended):
        ids = extended
    sessions = [r["session_sha256"] for r in rows if r["model"] != QWEN]
    check(len(set(sessions)) == len(sessions), "reused session")
    expected = Counter((m, k) for k in ids for m in models)
    check(Counter((r["model"], r["id"]) for r in rows) == expected, "unpaired or repeated results")
    for row in rows:
        validate_answer(tasks[row["id"]], row)
    return rows


def grade(arg):
    root, task, row, idx = arg
    tid = task["id"]
    design = root / f"{idx:04d}.json"
    # Submit the entire final message. Do not repair JSON or pick one of several proposals.
    design.write_text(row["output"], encoding="utf8")
    rec, folder = release.verify(root, tid, design)
    check(rec["status"] != "INVALID", "verifier error for " + tid + ": " + rec.get("reason", ""))
    for relative, sha in rec.get("artifacts", {}).items():
        check(digest(folder / relative) == sha, "artifact changed")
    gap, extra = None, {}
    reason = rec.get("reason", "")
    if "resources" in rec:
        status, gap, extra = metrics(task, dict(static={"legal": True}, physical=rec))
    elif reason in ("budget exceeded", "land allowance exceeded"):
        status = "BUDGET"
    else:
        check(rec["status"] == "FAIL", "unexpected static result")
        status = "FORMAT"
    result = dict(
        model=row["model"],
        id=tid,
        domain=task["domain"],
        status=status,
        reason=reason,
        cost=rec.get("resources", {}).get("cost"),
        budget=task["budget"],
        gap_pct=gap,
        **extra,
        submission_sha256=digest(design),
    )
    return result, folder


def summarize(rows, tasks):
    order = collect.ordered_ids(tasks)
    selected = {r["id"] for r in rows}
    panels = {"all": selected}
    if selected == set(order[:20] + water.remaining(tasks)):
        panels = {"pilot20": set(order[:20]), "additional_water": set(water.remaining(tasks))}
    for domain in ("light", "water"):
        panels[domain] = {tid for tid in selected if tasks[tid]["domain"] == domain}
    groups = {}
    for model in sorted({r["model"] for r in rows}):
        groups[model] = {}
        for domain, ids in panels.items():
            part = [r for r in rows if r["model"] == model and r["id"] in ids]
            counts = Counter(r["status"] for r in part)
            groups[model][domain] = dict(
                total=len(part),
                scored=len(part) - counts["UNVERIFIED"],
                active_legal=sum((r["cost"] or 0) > 0 for r in part),
                **{k: counts[k] for k in ("FORMAT", "BUDGET", "FAIL", "PASS", "UNVERIFIED")},
            )
    return groups


def verify_rows(tasks, rows, dest, jobs):
    """Grade final text in an isolated root after the caller validates its run protocol."""
    dest.mkdir(parents=True, exist_ok=False)
    results = []
    with tempfile.TemporaryDirectory(prefix="eb-replay-") as tmp:
        root = Path(tmp)
        shutil.copytree(ROOT / release.CATALOG, root / release.CATALOG)
        weather = Path("data/batch/raw/zh.zip")
        if (ROOT / weather).exists():
            (root / weather.parent).mkdir(parents=True)
            shutil.copyfile(ROOT / weather, root / weather)
        items = [(root, tasks[r["id"]], r, i) for i, r in enumerate(rows)]
        with (
            ProcessPoolExecutor(jobs) as pool,
            ZipFile(dest / "evidence.zip", "x", compression=ZIP_DEFLATED, compresslevel=2) as z,
        ):
            for idx, (r, folder) in enumerate(pool.map(grade, items)):
                results.append(r)
                for f in sorted(folder.rglob("*")):
                    if f.is_file():
                        z.write(f, f"{idx:04d}/" + str(f.relative_to(folder)))
    with ZipFile(dest / "evidence.zip") as z:
        check(z.testzip() is None, "evidence CRC")
    return results


def replay(tasks, path, dest, jobs):
    rows = read_answers(path, tasks)
    results = verify_rows(tasks, rows, dest, jobs)
    fields = "model id domain status reason cost budget gap_pct am pm failed_rooms peak volume submission_sha256".split()
    with (dest / "projects.csv").open("w", newline="", encoding="utf8") as f:
        writer = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(results)
    summary = summarize(results, tasks)
    save(
        dest / "summary.json",
        dict(
            answers_sha256=digest(path),
            catalog_sha256=digest(ROOT / release.CATALOG / "tasks.jsonl"),
            results=summary,
        ),
    )
    for model, data in summary.items():
        print(model, data, flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--answers", type=Path, required=True)
    ap.add_argument("--runs", type=Path, nargs="+")
    ap.add_argument("--complete-water", action="store_true")
    ap.add_argument("--limit", type=int, default=100, choices=range(1, 101))
    ap.add_argument(
        "--baseline", type=Path, default=ROOT / "build/agents100/EngineerBench-Agents-evaluator.zip"
    )
    ap.add_argument("--dest", type=Path, required=True)
    ap.add_argument("--jobs", type=int, default=8)
    args = ap.parse_args()
    tasks = collect.catalog()
    if args.runs:
        select = collect.ordered_ids(tasks)[: args.limit]
        if args.complete_water:
            check(args.limit == 20, "water extension follows the 20-project pilot")
            select += water.remaining(tasks)
        freeze(tasks, select, args.runs, args.baseline, args.answers)
    replay(tasks, args.answers, args.dest, args.jobs)
