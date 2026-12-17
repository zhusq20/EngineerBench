"""Exploratory control. Supply the same legal first plan, then use the frozen revision protocol."""

import argparse
import concurrent.futures as cf
import json
import os
import queue
import tempfile
from pathlib import Path

import protocol as p
import run

from edf.core import check, digest, read
from edf.retrofit import baselines, release

SEED = """def solve(O, X, B, A, T, H):
    plan = dict.fromkeys(O, 'none')
    land = float('inf') if A is None else A
    choices = [(area / price, k, c) for k in O for c, (price, area) in O[k].items() if c != 'none']
    for score, k, c in sorted(choices, reverse=True):
        cost, area = O[k][c]
        if plan[k] == 'none' and cost <= B and area <= land:
            plan[k] = c
            B -= cost
            land -= area
    return plan"""


def initial(t):
    r = run.decision(
        t,
        "seed",
        [],
        dict(output=SEED, finish="given", usage=dict(prompt_tokens=0, completion_tokens=0)),
    )
    check(r["plan"] == baselines.greedy(t, lambda k, c, p: p["area"] / p["cost"]), "seed drift")
    check(r["static"]["legal"] and r["static"]["cost"] > 0, "bad seed")
    return r


def experiment(args):
    root, out = args.root.resolve(), args.out.resolve()
    config = read(args.primary / "protocol.json")
    for name, sha in config["sources"].items():
        check(digest(run.HERE / name) == sha, name + " changed")
    catalog = root / release.CATALOG / "tasks.jsonl"
    seal = read(catalog.with_name("manifest.json"))
    check(digest(catalog) == config["catalog_sha256"] == seal["catalog_sha256"], "task drift")
    check(release.signature() == seal["signature"], "judge drift")
    tasks = list(map(json.loads, catalog.read_text().splitlines()))
    check([t["id"] for t in tasks] == config["ids"], "mismatched tasks")
    config.update(initial="area_per_cost", direct_turns=0)
    config["sources"]["seeded.py"] = digest(Path(__file__))
    out.mkdir(parents=True, exist_ok=True)
    if (out / "protocol.json").exists():
        check(read(out / "protocol.json") == config, "configuration drift")
    else:
        run.atomic(out / "protocol.json", config)
    slots = queue.Queue()
    for _ in range(args.parallel):
        for i in range(args.replicas):
            slots.put(i)
    with (
        tempfile.TemporaryDirectory(prefix="edf-seed-") as tmp,
        cf.ProcessPoolExecutor(args.jobs) as pool,
    ):
        folder = Path(tmp)
        release.prepare(root, folder)
        pool.submit(os.getpid).result()

        def submit(t, arm, history):
            turn = len(history) + 1
            path = out / t["id"] / f"{arm}-{turn}.json"
            path.parent.mkdir(exist_ok=True)
            msgs = p.messages(t, arm, history) if history else None
            if path.exists():
                r = read(path)
                if msgs:
                    check(r["prompt_sha256"] == run.fingerprint(msgs), "prompt drift")
                else:
                    check(r["source"] == SEED, "seed drift")
                return r
            if msgs:
                i = slots.get()
                try:
                    raw = run.request(i, msgs)
                finally:
                    slots.put(i)
                r = run.decision(t, arm, history, raw)
            else:
                r = initial(t)
            if r["static"]["legal"]:
                old = next((a for a in history if a["plan"] == r["plan"]), None)
                if old:
                    r.update(
                        physical=old["physical"], feedback=old["feedback"], reused=old["round"]
                    )
                else:
                    raw, report = pool.submit(run.assess, t, r["plan"], folder).result()
                    r.update(physical=raw, feedback=report)
            else:
                r.update(physical=None, feedback=None)
            r.update(id=t["id"], arm=arm, round=turn)
            run.atomic(path, r)
            print(
                t["id"],
                arm,
                turn,
                r["feedback"]["status"] if r["feedback"] else "ILLEGAL",
                flush=True,
            )
            return r

        def branch(t, arm):
            history = [read(out / t["id"] / "seed-1.json")]
            for _ in range(1, p.ROUNDS):
                history.append(submit(t, arm, history))

        with cf.ThreadPoolExecutor(max_workers=args.replicas * args.parallel + 32) as clients:
            work = [clients.submit(submit, t, "seed", []) for t in tasks]
            for f in cf.as_completed(work):
                f.result()
            work = [clients.submit(branch, t, a) for t in tasks for a in ("code", "sim")]
            for f in cf.as_completed(work):
                f.result()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=Path.cwd())
    ap.add_argument("--primary", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--replicas", type=int, default=8)
    ap.add_argument("--parallel", type=int, default=13)
    ap.add_argument("--jobs", type=int, default=16)
    experiment(ap.parse_args())
