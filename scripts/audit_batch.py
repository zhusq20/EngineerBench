"""Audit every published task against the sealed native solver evidence."""

import os

os.environ["OPENBLAS_NUM_THREADS"] = "1"
import argparse
import hashlib
import io
import json
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path
from zipfile import ZipFile

import numpy as np

from edf.batch import drainage, factory, solar
from edf.core import check, digest, read, save


@lru_cache(maxsize=2)
def evidence(folder):
    return ZipFile(folder / "private/evidence.zip")


def optical(open_file, assets):
    sky, _, hours = solar.weather(assets)
    n = len(hours) * 9

    def bits(name):
        b = open_file(name)
        check(len(b) == (n + 7) // 8, "truncated rays")
        return np.unpackbits(np.frombuffer(b, dtype="u1"))[:n].reshape(9, -1)

    mask = bits("visibility.bin")
    r = dict(
        sun=int(mask.sum()),
        am=int(mask[:, hours < 13].sum()),
        pm=int(mask[:, hours >= 13].sum()),
        beam_error=int((mask != bits("rays.bin")).sum()),
    )
    for tag in ("regular", "fine"):
        data = open_file(tag + ".dc").split(b"\n\n", 1)[1]
        a = np.fromstring(data.decode(), sep=" ").reshape(9, 146, 3)
        lux = (a * np.array([47.4, 119.9, 11.6])).reshape(9, 438) @ sky
        r[tag] = int((lux >= 300).sum())
    return r


def audit_one(args):
    folder, task, private = args
    tid = task["id"]
    site = task["site"]
    data = evidence(folder).read(tid + ".zip")
    check(hashlib.sha256(data).hexdigest() == private["archive_sha256"], tid + " artifact hash")
    check(len(private["tests"]) == 2, tid + " qualification count")
    with ZipFile(io.BytesIO(data)) as case:
        check(case.testzip() is None, tid + " CRC")
        for target, expected in zip(("PASS", "FAIL"), private["tests"]):

            def extract(name):
                return case.read(target + "/" + name)

            r = json.loads(extract("receipt.json"))
            check(r == expected and r["status"] == target, tid + " receipt")
            adapter = factory.module(site["domain"])
            check(
                adapter.validate(site, r["design"], task["rules"]) == r["resources"],
                tid + " design",
            )
            if site["domain"] == "light":
                check(
                    extract("room.rad").decode() == solar.room(site["geometry"], r["design"])[0],
                    tid + " geometry",
                )
                measured = optical(extract, folder / "assets")
            else:
                measured = {}
                for tag, step in [("standard", "00:00:01"), ("refined", "0.5")]:
                    inp = drainage.model(site, r["design"], step, folder / "assets")
                    check(inp == extract(tag + ".inp").decode(), tid + " network")
                    measured[tag] = drainage.parse(
                        extract(tag + ".rpt").decode(), tid.startswith("NL")
                    )
            check(measured == r["metrics"], tid + " measurements")
            check(adapter.score(task, measured)[0] == target, tid + " verdict")
    return tid


def audit(root, domain, jobs):
    folder = root / "build/batch" / domain
    m = read(folder / "manifest.json")
    check(m["signature"] == factory.signature(domain), "changed software")
    for key in ["assets", "evidence"]:
        for file, sha in m[key].items():
            check(
                digest(folder / ("assets" if key == "assets" else "private") / file) == sha,
                "file digest " + file,
            )
    check(digest(folder / "tasks.jsonl") == m["catalog_sha256"], "catalog changed")

    def records(name):
        return {x["id"]: x for x in map(json.loads, (folder / name).read_text().splitlines())}

    tasks = records("tasks.jsonl")
    tests = records("private/qualifications.jsonl")
    check(tasks.keys() == tests.keys() and len(tasks) == m["tasks"], "task count")
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        ids = list(
            pool.map(audit_one, [(folder, t, tests[k]) for k, t in tasks.items()], chunksize=20)
        )
    summary = dict(
        domain=domain,
        catalog=m["catalog_sha256"],
        verified_tasks=len(ids),
        verified_receipts=2 * len(ids),
        sites=len({t["site"]["id"] for t in tasks.values()}),
    )
    check(summary["sites"] == m["accepted_sites"], "site count")
    save(root / f"reports/{domain}_audit.json", summary)
    print(summary, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--jobs", type=int, default=6)
    p.add_argument("--domain", choices=["light", "water", "all"], default="all")
    p.add_argument("--root", type=Path, default=Path.cwd())
    a = p.parse_args()
    for d in ["light", "water"] if a.domain == "all" else [a.domain]:
        audit(a.root, d, a.jobs)
