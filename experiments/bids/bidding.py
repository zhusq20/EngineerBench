"""Competitive bids. Keep the original engineering constraints and trial interface."""

import argparse
import math
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from sweep import SHADES, collect

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import workbench as w

from edf.batch import solar
from edf.core import Rejected, Uncertain, check, digest, read, save, submission
from edf.retrofit import facade, judge, release

ROOT = collect.ROOT
CATALOG = ROOT / "benchmarks/bids100/menus.json"
OBJECTIVE = (
    "This is a competitive bid. First meet every constraint. Among compliant designs "
    "minimize total installed cost. A compliant bid beats any failing bid. Among compliant "
    "bids the cheaper wins, and identical costs tie. No credit for surplus performance."
)


def product(room, code):
    p = SHADES[code]
    if p is None:
        return dict(cost=0, area=0)
    g = room["geometry"]
    span = g["right"] - g["left"] if p["edge"] == "top" else g["head"] - g["sill"]
    area = round(span * p["count"] * p["depth_cm"] / 100, 5)
    return dict(cost=math.ceil(35 + 16 * p["count"] + 100 * area), area=area, **p)


def expand(t, excluded):
    options = {}
    check(excluded.keys() == t["rooms"].keys(), "missing window")
    for k, room in t["rooms"].items():
        check(set(excluded[k]) <= SHADES.keys(), "bad exclusion")
        menu = {c: product(room, c) for c in SHADES if c not in excluded[k]}
        check(all(menu.get(c) == p for c, p in t["options"][k].items()), "original choice lost")
        options[k] = menu
    return dict(t, options=options)


def catalog(path=CATALOG):
    tasks = collect.catalog()
    spec = read(path)
    check(spec["base_sha256"] == digest(ROOT / release.CATALOG / "tasks.jsonl"), "base drift")
    check(spec["shapes"] == SHADES, "shape drift")
    excluded = spec["excluded"]
    check(set(excluded) == {k for k, t in tasks.items() if t["domain"] == "light"}, "panel")
    for k, mask in excluded.items():
        tasks[k] = expand(tasks[k], mask)
    check(collect.fingerprint(tasks) == spec["tasks_sha256"], "bid catalog drift")
    return tasks


def prompt(t):
    system, user = w.prompt(t, "physics")
    user["content"] = OBJECTIVE + "\n" + user["content"]
    if t["domain"] == "light":
        errors = {k: r["beam_error"] for k, r in t["baseline"].items()}
        user["content"] = f"Unshaded beam_error per window: {errors}.\n" + user["content"]
    return [system, user]


def measure(room, code, folder, evidence=None):
    with TemporaryDirectory(dir=folder) as d:
        row = solar.simulate(room, SHADES[code], Path(d), sampling=facade.SAMPLING)
        if evidence:
            shutil.copytree(d, evidence, ignore=shutil.ignore_patterns("*.oct"))
        return row


class Bench(w.Workbench):
    def __init__(self, task, folder):
        super().__init__(task, "physics", folder)

    def measure(self, plan):
        if self.t["domain"] == "water":
            return super().measure(plan)
        if not self.cache:
            release.prepare(ROOT, self.folder)
        for k, c in plan.items():
            if (k, c) not in self.cache:
                r = measure(self.t["rooms"][k], c, self.folder)
                self.cache[k, c] = {x: r[x] for x in ("am", "pm", "beam_error", "regular")}
        return {k: self.cache[k, c] for k, c in plan.items()}


def verify(t, path, dest):
    """One fresh run per final bid. No response tables or reference designs."""
    dest.mkdir(parents=True, exist_ok=False)
    r = dict(id=t["id"], task_sha256=collect.fingerprint(t))
    try:
        r["submission_sha256"] = digest(path)
        plan = submission(path)
        resources = judge.validate(t, plan)
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            if t["domain"] == "water":
                r.update(judge.evaluate(t, plan, folder, dest))
            else:
                release.prepare(ROOT, folder)
                metrics = {
                    k: measure(room, plan[k], folder, dest / k) for k, room in t["rooms"].items()
                }
                r.update(resources=resources, design=plan, metrics=metrics)
                reasons = judge.optical(t, metrics)
                r.update(status="FAIL" if reasons else "PASS", reason=", ".join(reasons))
        r["artifacts"] = {
            str(f.relative_to(dest)): digest(f) for f in dest.rglob("*") if f.is_file()
        }
    except Rejected as e:
        r.update(status="FAIL", reason=str(e))
    except Uncertain as e:
        r.update(status="UNVERIFIED", reason=str(e))
    except Exception as e:
        r.update(status="INVALID", reason=str(e))
    r.pop("reward", None)
    r["bid"] = r["resources"]["cost"] if r["status"] == "PASS" else None
    save(dest / "receipt.json", r)
    return r


def compare(a, b):
    check(a["id"] == b["id"] and a["task_sha256"] == b["task_sha256"], "different projects")
    check(all(r["status"] in ("PASS", "FAIL", "UNVERIFIED") for r in (a, b)), "invalid receipt")
    if "UNVERIFIED" in (a["status"], b["status"]):
        return "excluded"
    if a["bid"] is None and b["bid"] is None:
        return "both_failed"
    if a["bid"] == b["bid"]:
        return "tie"
    return "win" if b["bid"] is None or (a["bid"] is not None and a["bid"] < b["bid"]) else "loss"


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("id")
    ap.add_argument("--dest", required=True, type=Path)
    ap.add_argument("--verify", type=Path)
    args = ap.parse_args()
    task = catalog()[args.id]
    if args.verify:
        receipt = verify(task, args.verify, args.dest)
        print(receipt["status"], receipt["bid"], receipt["reason"])
        sys.exit(["PASS", "FAIL", "INVALID", "UNVERIFIED"].index(receipt["status"]))
    release.export(ROOT, args.id, args.dest)
    save(args.dest / "task.json", task)
    (args.dest / "TASK.md").write_text(
        "在满足所有硬性要求的前提下使总造价最低。合格者优先，合格同价并列。\n\n"
        + release.brief(task)
    )
