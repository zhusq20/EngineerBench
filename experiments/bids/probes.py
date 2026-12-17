"""Audit what was measurable before submission. Never run recorded Python programs."""

import argparse
import json
from collections import defaultdict
from pathlib import Path

import bidding as b
import evaluate_bids as ev
from bidding import collect, w
from frontier import optimum

from edf.core import check


def extract(rows, root, path, reconnect=None):
    import assess

    with path.open("x") as f:
        for row in rows:
            tid, model = row["id"], row["model"]
            source = reconnect if "previous_transport" in row else root
            events = assess.traces(source / model / tid, row)
            calls = []
            for event in events[: w.LIMIT]:
                if event["tool"] == w.SIM and "error" not in event["result"]:
                    calls.append([event["arguments"]["plan"], collect.fingerprint(event["result"])])
            print(w.protocol.compact(dict(id=tid, model=model, simulations=calls)), file=f)


def audit(panel, answers, probes, sweep, dest):
    data = defaultdict(dict)
    with sweep.open() as f:
        for tid, k, low, _ in map(json.loads, f):
            if tid in panel:
                data[tid][k] = low
    check(len(answers) == len(probes), "missing traces")
    results = []
    for row, trace in zip(answers, probes, strict=True):
        tid = row["id"]
        t = panel[tid]
        check(tid == trace["id"] and trace["model"] == row["model"], "wrong trace")
        plans = trace["simulations"]
        known = {k: {"none": v["none"]} for k, v in t["options"].items()}
        for plan, sha in plans:
            check(plan.keys() == known.keys(), "incomplete trial")
            if t["domain"] == "light":
                values = {
                    k: {tag: data[tid][k][c][tag] for tag in ("am", "pm", "beam_error", "regular")}
                    for k, c in plan.items()
                }
                for k, c in plan.items():
                    known[k][c] = t["options"][k][c]
            else:
                values = b.Bench(t, "/tmp").measure(plan)
            check(collect.fingerprint(values) == sha, "simulator mismatch")
        best = None
        selected = None
        if t["domain"] == "light":
            try:
                best, _ = optimum(dict(t, options=known), data[tid])
            except RuntimeError as error:
                if str(error) != "no compliant bid":
                    raise
            try:
                final = json.loads(row["output"])
                selected = all(final[k] in v for k, v in known.items())
            except (KeyError, ValueError, TypeError):
                selected = False
        results.append(
            dict(
                id=tid,
                model=row["model"],
                successful_simulations=len(plans),
                python_calls=row["tools"][: w.LIMIT].count(w.PY),
                errors=row["errors"],
                denied=row["denied"],
                all_final_choices_measured=selected,
                minimum_using_measured_choices=best,
            )
        )
    ev.write_csv(dest, results)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--reserve", action="store_true", help="Use the frozen 21-site follow-up")
    ap.add_argument("--allow-incidents", action="store_true")
    ap.add_argument("--run", type=Path)
    ap.add_argument("--reconnect", type=Path)
    ap.add_argument("--answers", type=Path, default=ev.REPORT / "answers.jsonl")
    ap.add_argument("--probes", type=Path, default=ev.REPORT / "simulations.jsonl")
    ap.add_argument("--sweep", type=Path, required=True)
    ap.add_argument("--dest", type=Path, required=True)
    opts = ap.parse_args()
    if opts.reserve:
        from reserve import panel
    else:
        panel = ev.sample.panel
    tasks = panel(b.catalog())
    rows = list(map(json.loads, opts.answers.read_text().splitlines()))
    ev.validate(tasks, rows, allow_incidents=opts.allow_incidents)
    rows = [r for r in rows if "incident" not in r]
    if opts.run:
        extract(rows, opts.run, opts.probes, opts.reconnect)
    audit(
        tasks,
        rows,
        list(map(json.loads, opts.probes.read_text().splitlines())),
        opts.sweep,
        opts.dest,
    )
