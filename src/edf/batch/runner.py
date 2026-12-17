"""Every candidate and every new submission goes through the same physical judge."""

import json
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from ..core import Rejected
from . import solar


def module(domain):
    if domain == "light":
        return solar
    from . import drainage

    return drainage


def evaluate(task, plan, w):
    site = task["site"]
    adapter = module(site["domain"])
    try:
        resources = adapter.validate(site, plan, task["rules"])
    except Rejected as err:
        return dict(status="FAIL", reward=0, reason=str(err))
    values = adapter.simulate(site, plan, w)
    status, reason = adapter.score(task, values)
    return dict(
        status=status,
        reason=reason,
        reward={"PASS": 1, "FAIL": 0}.get(status),
        resources=resources,
        metrics=values,
    )


def encode(record):
    return json.dumps(
        record, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    )


def run_site(args):
    site, work = args
    started = time.monotonic()
    adapter = module(site["domain"])
    result = {"site_id": site["id"], "tasks": [], "rejected": {}}
    try:
        plans = adapter.plans(site)
        with TemporaryDirectory(dir=work) as tmp:
            w = Path(tmp)
            controls = {name: adapter.simulate(site, plan, w) for name, plan in plans.items()}
        result["controls"] = controls
        options = list(adapter.proposals(site, controls))
        for code, title, rules, goal, good, bad in options:
            task = dict(
                id=site["id"] + "-" + code,
                title=title,
                site=site,
                rules=rules,
                goal=goal,
                baseline=controls["base"],
                split="development",
            )
            task["request"] = adapter.brief(task)
            tests = [(good, "PASS"), (bad, "FAIL")]
            for key, expected in tests:
                adapter.validate(site, plans[key], rules)
                status, reason = adapter.score(task, controls[key])
                if status != expected:
                    result["rejected"][code] = status + " " + reason
                    break
            else:
                # Even identical designs from different tasks must re-run the simulator.
                checks = []
                archive = work / (task["id"] + ".zip")
                with ZipFile(archive, "w", compression=ZIP_DEFLATED, compresslevel=2) as evidence:
                    for key, expected in tests:
                        with TemporaryDirectory(dir=work) as tmp:
                            w = Path(tmp)
                            receipt = evaluate(task, plans[key], w)
                            if (
                                receipt["status"] != expected
                                or receipt.get("metrics") != controls[key]
                            ):
                                result["rejected"][code] = "independent replay mismatch"
                                break
                            for f in w.iterdir():
                                if f.suffix in (".dc", ".rad", ".bin", ".pts", ".rpt", ".inp"):
                                    evidence.write(f, expected + "/" + f.name)
                            checks.append(dict(design=plans[key], **receipt))
                            evidence.writestr(expected + "/receipt.json", encode(checks[-1]))
                if len(checks) == 2:
                    result["tasks"].append(dict(task=task, tests=checks))
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"[:500]
        result["tasks"] = []
    result["elapsed_s"] = round(time.monotonic() - started, 3)
    return result
