"""Freeze all 81 menus and compute both the stock and custom price floors."""

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import bidding as b
from frontier import optimum
from sweep import SHADES, collect

from edf.core import check, digest, save
from edf.retrofit import audit, facade, release


def exclude(low, high, minimum):
    check(low.keys() == SHADES.keys(), "incomplete sweep")
    mask = []
    for c, row in low.items():
        ok = facade.daylight(row, low["none"], minimum)
        if ok is None or not facade.ray_ok(row):
            mask.append(c)
            continue
        other = high[c]
        if not facade.ray_ok(other) or facade.daylight(other, high["none"], minimum) != ok:
            mask.append(c)
            continue
        check(facade.exposure(row) == facade.exposure(other), "beam drift")
    return mask


def price(args):
    stock, task, low = args
    old, _ = optimum(stock, low)
    cost, plan = optimum(task, low)
    check(cost <= old and audit.optical_table(task, plan, low)["status"] == "PASS", "certificate")
    return dict(stock_min=old, custom_min=cost, design=plan)


def build(path, dest, jobs):
    tasks = collect.catalog()
    excluded, tables, prices = {}, {}, {}
    with path.open() as f:
        for tid, k, row, high in map(json.loads, f):
            check(k not in tables.setdefault(tid, {}), "duplicate window")
            tables[tid][k] = row
            excluded.setdefault(tid, {})[k] = exclude(row, high, tasks[tid]["retain_pct"][k])
    check(set(excluded) == {k for k, t in tasks.items() if t["domain"] == "light"}, "panel")
    items = []
    for tid, mask in excluded.items():
        stock = tasks[tid]
        tasks[tid] = b.expand(stock, mask)
        items.append((stock, tasks[tid], tables[tid]))
    dest.mkdir(parents=True, exist_ok=False)
    save(
        dest / "menus.json",
        dict(
            base_sha256=digest(b.ROOT / release.CATALOG / "tasks.jsonl"),
            tasks_sha256=collect.fingerprint(tasks),
            shapes=SHADES,
            excluded=excluded,
        ),
    )
    with ProcessPoolExecutor(jobs) as pool:
        for tid, record in zip(excluded, pool.map(price, items), strict=True):
            prices[tid] = record
    save(dest / "certificates.json", prices)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--sweep", type=Path, required=True)
    ap.add_argument("--dest", type=Path, required=True)
    ap.add_argument("--jobs", type=int, default=8)
    opts = ap.parse_args()
    build(opts.sweep, opts.dest, opts.jobs)
