"""Exploratory non-LLM control. Six horizontal products and one isolated Python call."""

import argparse
import csv
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "oneshot"))

import collect
import score
import workbench as w

from edf.core import check, digest, save

PRODUCTS = ("H35", "H65", "H95", "B15", "B25", "B35")
SEARCH = """
keys = list(O)
rows = {}
for k in keys:
    base = X[k]
    # None is the unmodified window described in the public brief.
    candidates = [(0,base["am"],base["pm"],"none")]
    for m in M:
        c = m["plan"][k]
        v = m["readings"][k]
        if c=="none" or 200*v["regular"] < (2*base["retain"]+1)*base["regular"]:
            continue
        candidates.append((O[k][c][0],v["am"]+v["beam_error"],v["pm"]+v["beam_error"],c))
    rows[k]=candidates
def half(group):
    out=[(0,0,0,())]
    for k in group:
        out=[(s+c,x+a,y+b,seq+(code,)) for s,x,y,seq in out
              for c,a,b,code in rows[k] if s+c<=B]
    return sorted(out)
left,right=half(keys[:4]),half(keys[4:])
best=None
for s,x,y,seq in left:
    for c,a,b,codes in right:
        if s+c>B: break
        # Minimize the worse of AM/limit_AM and PM/limit_PM using integer comparisons.
        value=(max((x+a)*T["pm"],(y+b)*T["am"]),x+a+y+b,s+c,seq+codes)
        if best is None or value<best: best=value
answer=dict(zip(keys,best[-1]))
"""


def solve(t):
    with tempfile.TemporaryDirectory() as tmp:
        b = w.Workbench(t, "physics", tmp)
        logs = []
        for c in PRODUCTS:
            plan = {k: c if c in menu else "none" for k, menu in t["options"].items()}
            out = b.call(w.SIM, {"plan": plan})
            check("error" not in out, "simulation error")
            logs.append(dict(plan=plan, readings=out))
        result = b.call(w.PY, dict(code=SEARCH))
        check("error" not in result, str(result.get("error", "")))
        check(b.calls == 7, "unexpected tool cost")
        return dict(
            id=t["id"], model="six_horizontal", output=w.protocol.compact(result["value"])
        ), logs


def run(dest, jobs):
    tasks = collect.catalog()
    original = set(collect.ordered_ids(tasks)[:20])
    cases = [t for t in tasks.values() if t["domain"] == "light"]
    check(len(cases) == 81, "expected 81 projects")
    dest.mkdir(parents=True, exist_ok=False)
    rows = []
    with ProcessPoolExecutor(jobs) as pool, (dest / "trials.jsonl").open("x") as raw:
        for answer, logs in pool.map(solve, cases):
            rows.append(answer)
            print(w.protocol.compact(dict(id=answer["id"], calls=logs)), file=raw, flush=True)
            if len(rows) % 10 == 0:
                print("sealed", len(rows), flush=True)
    with (dest / "answers.jsonl").open("x") as f:
        for row in rows:
            print(w.protocol.compact(row), file=f)
    results = score.verify_rows(tasks, rows, dest / "verification", jobs)
    fields = (
        "id group status reason cost budget am pm failed_rooms gap_pct submission_sha256".split()
    )
    with (dest / "windows.csv").open("x", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        for r in results:
            r["group"] = "pilot" if r["id"] in original else "remaining"
            writer.writerow(r)
    counts = {}
    for group in ("pilot", "remaining", "all"):
        subset = [r for r in results if r["group"] == group or group == "all"]
        counts[group] = dict(
            n=len(subset),
            passed=sum(r["status"] == "PASS" for r in subset),
            unverified=sum(r["status"] == "UNVERIFIED" for r in subset),
        )
    save(
        dest / "window_summary.json",
        dict(
            results=counts,
            source_sha256=digest(Path(__file__)),
            answers_sha256=digest(dest / "answers.jsonl"),
            calls_sha256=digest(dest / "trials.jsonl"),
        ),
    )
    print(counts)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dest", type=Path, required=True)
    ap.add_argument("--jobs", type=int, default=8)
    opts = ap.parse_args()
    run(opts.dest, opts.jobs)
