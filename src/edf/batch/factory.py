"""Publish a batch, export one public bundle, or verify an arbitrary delivery."""

import hashlib
import json
import re
import shutil
import tempfile
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

from ..core import Rejected, check, digest, read, save, submission
from .runner import encode, evaluate, module, run_site
from .sources import ASSETS, fetch


def family(tid):
    if re.fullmatch("CH[0-9]+-[HFL]", tid):
        return "light"
    if re.fullmatch("(CA[A-Z]+|NLTUINDORP)-[VRP]", tid):
        return "water"
    raise ValueError("unknown task id")


def signature(domain):
    directory = Path(__file__).parent
    deps = (
        ["numpy", "pyradiance", "shapely", "pyarrow"]
        if domain == "light"
        else ["swmm-toolkit", "shapely"]
    )
    shared = ["runner.py", "sources.py"]
    files = shared + (
        ["dwellings.py", "solar.py", "../sky.rad", "../light.py"]
        if domain == "light"
        else ["drainage.py", "pipes.py", "../water.py"]
    )
    return dict(
        versions={s: version(s) for s in deps},
        code={s: digest(directory / s) for s in files},
        inputs={k: dict(url=u, sha256=h) for k, (u, h) in ASSETS[domain].items()},
    )


def write_lines(path, rows):
    with path.open("w", encoding="utf8") as out:
        for row in rows:
            print(encode(row), file=out)


def publish(root, domain, work, stats, rows, elapsed):
    dest = root / "build/batch" / domain
    dest.mkdir(parents=True, exist_ok=True)
    priv = dest / "private"
    priv.mkdir(exist_ok=True)
    assets = dest / "assets"
    assets.mkdir(exist_ok=True)
    names = (
        ["sky.rad", "weather.epw", "weather.wea", "year.smx", "suns.rad"]
        if domain == "light"
        else ["Tuindorp.inp"]
    )
    for f in names:
        shutil.copyfile(work / "prep" / f, assets / f)
    public = []
    accepted = []
    cases = []
    with ZipFile(priv / "evidence.zip", "w", allowZip64=True) as out:
        for row in rows:
            if row["tasks"]:
                accepted.append(row["site_id"])
            for entry in row["tasks"]:
                task = entry["task"]
                check(
                    [s["status"] for s in entry["tests"]] == ["PASS", "FAIL"],
                    "incomplete qualification",
                )
                check(task["id"].startswith(row["site_id"] + "-"), "mismatched site")
                archive = work / (task["id"] + ".zip")
                public.append(task)
                cases.append(
                    dict(id=task["id"], tests=entry["tests"], archive_sha256=digest(archive))
                )
                out.write(archive, archive.name)
    check(len(public) == len({t["id"] for t in public}) > 0, "empty or duplicate batch")
    check(len(accepted) == len(set(accepted)), "duplicate site")
    write_lines(dest / "tasks.jsonl", public)
    write_lines(priv / "qualifications.jsonl", cases)
    write_lines(
        priv / "controls.jsonl", ({k: v for k, v in row.items() if k != "tasks"} for row in rows)
    )
    summary = dict(
        domain=domain,
        created=datetime.now(timezone.utc).isoformat(),
        stats=stats,
        input_sites=len(rows),
        accepted_sites=len(accepted),
        tasks=len(public),
        replays=len(public) * 2,
        task_types=dict(Counter(t["id"].split("-")[1] for t in public)),
        unmatched=[r["site_id"] for r in rows if not r["tasks"]],
        errors={r["site_id"]: r["error"] for r in rows if "error" in r},
        rejected=dict(Counter(v for r in rows for v in r["rejected"].values())),
        elapsed_s=round(elapsed, 2),
        signature=signature(domain),
        assets={s: digest(assets / s) for s in names},
        catalog_sha256=digest(dest / "tasks.jsonl"),
        evidence={
            s: digest(priv / s) for s in ["evidence.zip", "qualifications.jsonl", "controls.jsonl"]
        },
    )
    save(dest / "manifest.json", summary)
    save(root / f"reports/{domain}_scale.json", summary)
    print(
        f"{domain}: {len(accepted)}/{len(rows)} sites, {len(public)} tasks, {len(public) * 2} independent checks, {len(summary['errors'])} errors",
        flush=True,
    )
    return summary


def build(root, domain, jobs):
    begin = time.monotonic()
    raw = fetch(root, domain)
    if domain == "light":
        from .dwellings import extract
    else:
        from .drainage import extract
    sites, stats = extract(raw)
    print(domain, len(sites), "candidate sites", flush=True)
    with tempfile.TemporaryDirectory(prefix="edf-batch-") as tmp:
        work = Path(tmp)
        module(domain).setup(raw, work)
        rows = []
        with ProcessPoolExecutor(max_workers=jobs) as pool:
            for row in pool.map(run_site, [(s, work) for s in sites]):
                rows.append(row)
                if "error" in row:
                    print(row["site_id"], row["error"], flush=True)
                if len(rows) % 100 == 0:
                    print(domain, len(rows), "sites computed", flush=True)
        check(not any("error" in row for row in rows), "worker errors, preserving previous release")
        return publish(root, domain, work, stats, rows, time.monotonic() - begin)


def inspect(root, tid):
    domain = family(tid)
    dest = root / "build/batch" / domain
    seal = read(dest / "manifest.json")
    check(seal["signature"] == signature(domain), "engine or code changed. Rebuild batch")
    catalog = dest / "tasks.jsonl"
    check(seal["catalog_sha256"] == digest(catalog), "modified task catalog")
    with catalog.open(encoding="utf8") as f:
        for line in f:
            if '"id":"' + tid + '"' in line:
                task = json.loads(line)
                if task["id"] == tid:
                    break
        else:
            raise ValueError(f"{tid} did not qualify")
    assets = dest / "assets"
    check(
        all(digest(assets / s) == sha for s, sha in seal["assets"].items()), "changed model assets"
    )
    return task, assets, seal


def verify(root, tid, path):
    out = root / "build/runs" / tid / uuid4().hex
    result = dict(id=tid, time=datetime.now(timezone.utc).isoformat())
    try:
        task, assets, seal = inspect(root, tid)
        plan = submission(path)
        result.update(
            submission_sha256=digest(path),
            design=plan,
            task_sha256=hashlib.sha256(encode(task).encode()).hexdigest(),
            signature=seal["signature"],
        )
        with tempfile.TemporaryDirectory(prefix="edf-score-") as tmp:
            work = Path(tmp)
            shutil.copytree(assets, work / "prep")
            if task["site"]["domain"] == "light":
                import pyradiance

                shutil.copytree(Path(pyradiance.__path__[0]) / "lib", work / "lib")
            w = work / "run"
            w.mkdir()
            result.update(evaluate(task, plan, w))
            out.mkdir(parents=True)
            for p in w.iterdir():
                if p.suffix not in (".out", ".oct"):
                    shutil.copyfile(p, out / p.name)
            result["artifacts"] = {f.name: digest(f) for f in out.iterdir()}
    except Rejected as e:
        result.update(status="FAIL", reason=str(e), reward=0)
    except Exception as e:
        result.update(status="INVALID", reason=str(e), reward=None)
    save(out / "receipt.json", result)
    return result, out


def export(root, tid, dest):
    task, assets, seal = inspect(root, tid)
    check(not dest.exists() or not any(dest.iterdir()), "choose an empty export directory")
    dest.mkdir(parents=True, exist_ok=True)
    site = task["site"]
    adapter = module(site["domain"])
    save(dest / "task.json", task)
    if site["domain"] == "light":
        scene, points, rot = adapter.room(site["geometry"], None)
        (dest / "room.rad").write_text(scene)
        adapter.np.savetxt(dest / "sensors.xyz", points @ rot, fmt="%.8f")
        for f in ["weather.epw", "sky.rad"]:
            shutil.copyfile(assets / f, dest / f)
    else:
        (dest / "network.inp").write_text(adapter.model(site, [], "00:00:01", assets))
    save(dest / "sources.json", seal["signature"]["inputs"])
    (dest / "TASK.md").write_text(
        f"# {tid} {task['title']}\n\n{task['request']}\n\n完整边界见 task.json 中的 rules、goal 和 baseline。\n",
        encoding="utf8",
    )
    shutil.copyfile(Path(__file__).with_name(site["domain"] + ".md"), dest / "RULES.md")
    print(dest)
