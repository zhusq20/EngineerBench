"""Publish a qualified development split and replay new, untrusted JSON designs."""

import gzip
import shutil
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

from . import designs, generate, grading, physics
from .core import SOURCES, Rejected, check, digest, fetch, read, save, submission

DOMAINS = {"water": ("R1", "R2", "R3"), "light": ("D1", "D2", "D3")}


def prepare(root, domain, force=False):
    raw = fetch(root, domain)
    folder = root / "data" / "prepared" / domain
    stamp = folder.parent / (domain + ".json")
    module = physics.adapter(domain)
    if domain == "light":
        from . import room

        module = room
    expected = {
        "source": {k: v[1] for k, v in SOURCES[domain].items()},
        "builder": digest(Path(module.__file__)),
    }
    if domain == "light":
        expected["sky"] = digest(Path(__file__).with_name("sky.rad"))
    if not force and stamp.is_file() and read(stamp)["inputs"] == expected:
        check(
            physics.fingerprint(folder) == read(stamp)["files"],
            "prepared files changed. Run build --fresh",
        )
        return folder
    print("preparing", domain, flush=True)
    stamp.unlink(missing_ok=True)
    module.prepare(raw, folder)
    save(stamp, {"inputs": expected, "files": physics.fingerprint(folder)})
    return folder


def package_assets(root, domain, folder, target):
    target.mkdir(parents=True, exist_ok=True)
    if domain == "water":
        files = ["network.inp", "eligible.csv"]
    else:
        files = ["points.pts", "materials.rad", "sky.rad", "t.wea"]
        with (
            ZipFile(root / "data/raw/toronto.zip") as z,
            z.open("4TU_repository/data/room_info/DA_200.obj") as f,
        ):
            with gzip.GzipFile(
                filename=str(target / "room.obj.gz"), mode="wb", compresslevel=3, mtime=0
            ) as out:
                shutil.copyfileobj(f, out)
    for name in files:
        shutil.copyfile(folder / name, target / name)
    allowed = set(files) | ({"room.obj.gz"} if domain == "light" else set())
    check(set(physics.fingerprint(target)) == allowed, "unexpected public asset")
    return physics.fingerprint(target)


def build(root, domain, jobs=2, force=False):
    folder = prepare(root, domain, force)
    plans = designs.water_plans(folder) if domain == "water" else designs.light_plans()
    controls = physics.controls(root, domain, plans, jobs, force)
    qualified = list(generate.qualify(domain, folder, controls))
    check(tuple(t["id"] for t, _ in qualified) == DOMAINS[domain], "incomplete suite")
    public = root / "build" / "tasks"
    private = root / "build" / "private"
    save(private / (domain + ".json"), controls)
    assets = root / "build" / "assets" / domain
    manifest = package_assets(root, domain, folder, assets)
    for task, tests in qualified:
        tid = task["id"]
        # A task may be distributed as a self-contained directory. No sibling tasks.
        dest = public / tid
        dest.mkdir(parents=True, exist_ok=True)
        check(
            set(physics.fingerprint(dest)) <= set(manifest) | {"TASK.md", "task.json"},
            f"remove extra files from {dest}",
        )
        for f in assets.iterdir():
            shutil.copyfile(f, dest / f.name)
        task["inputs"] = manifest
        task["sources"] = {k: {"url": v[0], "sha256": v[1]} for k, v in SOURCES[domain].items()}
        save(dest / "task.json", task)
        (dest / "TASK.md").write_text(generate.brief_text(task), encoding="utf8")
        save(private / tid / "witness.json", tests.pop("witness"))
        save(private / tid / "counterexample.json", tests.pop("counterexample"))
        save(
            private / tid / "qualification.json",
            dict(
                **tests,
                files=physics.fingerprint(dest),
                signature=controls["base"]["signature"],
                judge_sha256=digest(Path(grading.__file__)),
            ),
        )
        print(tid, "qualified", task["goal"], flush=True)


def inspect(root, tid):
    folder = root / "build" / "tasks" / tid
    seal = read(root / "build" / "private" / tid / "qualification.json")
    check(
        physics.fingerprint(folder) == seal["files"], "public bundle differs from qualified inputs"
    )
    task = read(folder / "task.json")
    domain = task["domain"]
    check(task["id"] == tid and tid in DOMAINS[domain], "task identity")
    prepared = root / "data" / "prepared" / domain
    check(
        seal["signature"] == physics.signature(domain, physics.fingerprint(prepared)),
        "model or simulator changed; rebuild",
    )
    check(seal["judge_sha256"] == digest(Path(grading.__file__)), "grading changed; rebuild")
    return task, prepared


def verify(root, tid, path):
    check(any(tid in ids for ids in DOMAINS.values()), "unknown task")
    out = root / "build" / "runs" / tid / uuid4().hex
    result = {
        "id": tid,
        "time": datetime.now(timezone.utc).isoformat(),
        "status": "INVALID",
        "reward": None,
    }
    try:
        task, prepared = inspect(root, tid)
        domain = task["domain"]
        result["task_sha256"] = digest(root / "build" / "tasks" / tid / "task.json")
        result["signature"] = read(root / "build/private" / tid / "qualification.json")["signature"]
        plan = submission(path)
        result["submission_sha256"] = digest(path)
        result["resources"] = physics.adapter(domain).validate(prepared, plan, task["rules"])
        sim = physics.run(prepared, domain, plan, out, glare="max_dgp" in task["goal"])
        result.update(sim)
        result.update(grading.judge(task, sim["measurements"], task["references"]))
        result["artifacts"] = physics.fingerprint(out)
    except Rejected as e:
        result.update(status="FAIL", reward=0, reason=str(e))
    except Exception as e:
        result.update(status="INVALID", reward=None, reason=f"{type(e).__name__}: {e}")
    save(out / "receipt.json", result)
    return result, out
