"""Regrade only final submissions. No network model connection or program execution."""

import argparse
import csv
import json
import statistics
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "oneshot"))
import collect
import run_tools as rt
import score
import workbench as w
from collect import ROOT, fingerprint

from edf.core import check, digest, read, save

ARMS = ("direct", "python", "physics")
BASE = ROOT / "reports/oneshot/answers.jsonl"


def direct_answers(tasks):
    check(
        digest(BASE) == read(BASE.with_name("summary.json"))["answers_sha256"], "baseline changed"
    )
    return {
        r["id"]: dict(r, arm="direct", tools=[], denied=0, errors=0)
        for r in score.read_answers(BASE, tasks)
        if r["model"] == rt.MODEL and r["effort"] == rt.EFFORT
    }


def validate(tasks, rows):
    ids = collect.ordered_ids(tasks)[:20]
    check(
        Counter((r["arm"], r["id"]) for r in rows) == Counter((a, k) for a in ARMS for k in ids),
        "expected one independent submission per condition on the same 20 tasks",
    )
    check(len({r["session_sha256"] for r in rows}) == len(rows), "shared session")
    base = direct_answers(tasks)
    for r in rows:
        tid, arm = r["id"], r["arm"]
        t = tasks[tid]
        check(
            r["model"] == rt.MODEL and r["effort"] == rt.EFFORT and r["turns"] == 1,
            "model, effort or user turn count mismatch",
        )
        if arm == "direct":
            check(r == base[tid], "direct answer changed")
            continue
        check(
            r["prompt_sha256"] == fingerprint(w.prompt(t, arm))
            and r["tools_sha256"] == fingerprint(w.definitions(t, arm)),
            "prompt or tools changed",
        )
        check(set(r["tools"]) <= set(x["name"] for x in w.definitions(t, arm)), "unavailable tool")
        check(r["denied"] == max(0, len(r["tools"]) - w.LIMIT), "wrong budget")
        check(
            r["final_messages"] == 1 or (r["final_messages"] == 0 and r["output"] == ""),
            "ambiguous submission",
        )


def traces(folder, r):
    path = folder / "calls.jsonl"
    check(digest(path) == r["calls_sha256"], "tool log changed")
    events = list(map(json.loads, path.read_text().splitlines()))
    check([e["index"] for e in events] == list(range(1, len(events) + 1)), "tool order")
    check(Counter(e["tool"] for e in events) == Counter(r["tools"]), "tool accounting")
    for e in events[w.LIMIT :]:
        check(e["result"].get("error", "").startswith("Tool allowance exhausted."), "over budget")
    return events


def freeze(tasks, root, path):
    cfg = read(root / "protocol.json")
    ids = collect.ordered_ids(tasks)[:20]
    check(
        cfg["ids"] == ids and cfg["arms"] == list(ARMS[1:]) and cfg["calls"] == w.LIMIT,
        "wrong tool budget or sample",
    )
    check(cfg["catalog"] == digest(ROOT / w.release.CATALOG / "tasks.jsonl"), "catalog changed")
    for name, sha in cfg["sources"].items():
        matches = list((ROOT / "experiments").glob("*/" + name))
        check(len(matches) == 1 and digest(matches[0]) == sha, "changed source: " + name)
    direct = direct_answers(tasks)
    rows = [direct[k] for k in ids]
    for arm in ARMS[1:]:
        for k in ids:
            folder = root / arm / k
            r = read(folder / "answer.json")
            check(
                r["arm"] == arm and r["id"] == k and not (folder / "incident.json").exists(),
                "invalid run",
            )
            check(
                all(r[key] == v for key, v in read(folder / "issued.json").items()), "issue drift"
            )
            events = traces(folder, r)
            rows.append(
                dict(
                    r,
                    client=cfg["client"],
                    tools=[e["tool"] for e in events],
                    denied=max(0, len(events) - w.LIMIT),
                    errors=sum("error" in e["result"] for e in events[: w.LIMIT]),
                )
            )
    validate(tasks, rows)
    path.parent.mkdir(exist_ok=True, parents=True)
    with path.open("x") as f:
        for row in rows:
            print(w.protocol.compact(row), file=f)


def paired(rows, new, old):
    table = {(r["arm"], r["id"]): r["status"] for r in rows}
    pairs = [(s, table[old, k]) for (a, k), s in table.items() if a == new]
    valid = [(x == "PASS", y == "PASS") for x, y in pairs if "UNVERIFIED" not in (x, y)]
    return dict(
        both=sum(x and y for x, y in valid),
        new_only=sum(x and not y for x, y in valid),
        old_only=sum(y and not x for x, y in valid),
        neither=sum(not x and not y for x, y in valid),
        excluded=len(pairs) - len(valid),
    )


def summarize(rows):
    summary = {}
    for arm in ARMS:
        part = [r for r in rows if r["arm"] == arm]
        summary[arm] = dict(
            by_domain={
                domain: dict(
                    Counter(r["status"] for r in part if domain == "all" or r["domain"] == domain)
                )
                for domain in ("all", "light", "water")
            },
            python_projects=sum(r["python_calls"] > 0 for r in part),
            sim_projects=sum(r["sim_calls"] > 0 for r in part),
            totals={
                k: sum(r[k] for r in part)
                for k in ("python_calls", "sim_calls", "errors", "denied")
            },
            median_calls=statistics.median(r["python_calls"] + r["sim_calls"] for r in part),
            median_output_tokens=statistics.median(r["output_tokens"] for r in part),
        )
    for left, right in (("python", "direct"), ("physics", "direct"), ("physics", "python")):
        summary[left + "_vs_" + right] = paired(rows, left, right)
    return summary


def grade(tasks, answers, dest, jobs):
    rows = list(map(json.loads, answers.read_text().splitlines()))
    validate(tasks, rows)
    results = score.verify_rows(tasks, rows, dest, jobs)
    for r, g in zip(rows, results, strict=True):
        calls = r["tools"][: w.LIMIT]
        g.update(
            arm=r["arm"],
            python_calls=calls.count(w.PY),
            sim_calls=calls.count(w.SIM),
            errors=r["errors"],
            denied=r["denied"],
            output_tokens=r["usage"]["outputTokens"],
        )
    fields = "id domain arm model status reason cost budget am pm failed_rooms peak volume gap_pct python_calls sim_calls errors denied output_tokens submission_sha256".split()
    with (dest / "projects.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(results)
    summary = dict(answers_sha256=digest(answers), results=summarize(results))
    save(dest / "summary.json", summary)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", type=Path)
    ap.add_argument("--answers", type=Path, required=True)
    ap.add_argument("--dest", type=Path, required=True)
    ap.add_argument("--jobs", type=int, default=8)
    opts = ap.parse_args()
    tasks = collect.catalog()
    if opts.run:
        freeze(tasks, opts.run, opts.answers)
    grade(tasks, opts.answers, opts.dest, opts.jobs)
