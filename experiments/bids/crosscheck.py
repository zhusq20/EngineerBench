"""Optional independent MILP with higher-resolution daylight data (SciPy 1.15.2)."""

import argparse
import json
from collections import defaultdict
from pathlib import Path

import bidding as b
import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp

from edf.core import check, read, save


def minimum(t, data):
    # One binary variable per measured window/product. Ineligible options have upper bound 0.
    costs, allowed, columns = [], [], []
    keys = list(t["options"])
    for k, menu in t["options"].items():
        base = data[k]["none"]
        for c, item in menu.items():
            v = data[k][c]
            costs.append(item["cost"])
            allowed.append(
                int(
                    all(
                        200 * v[tag] >= (2 * t["retain_pct"][k] + 1) * base[tag]
                        for tag in ("regular", "fine")
                    )
                )
            )
            columns.append(
                [int(i == k) for i in keys] + [v["am"] + v["beam_error"], v["pm"] + v["beam_error"]]
            )
    bounds = Bounds(np.zeros(len(costs)), allowed)
    limits = LinearConstraint(
        np.array(columns).T,
        [1] * len(keys) + [0, 0],
        [1] * len(keys) + [t["targets"]["am"], t["targets"]["pm"]],
    )
    result = milp(
        costs, integrality=1, bounds=bounds, constraints=limits, options={"mip_rel_gap": 0}
    )
    check(result.success and abs(result.fun - round(result.fun)) < 1e-6, "no integer optimum")
    check(round(result.fun) <= t["budget"], "above budget")
    return round(result.fun)


def crosscheck(sweep, path, out):
    tasks = b.catalog()
    stock = b.collect.catalog()
    cert = read(path)
    tables = defaultdict(dict)
    with sweep.open() as f:
        for tid, k, _, high in map(json.loads, f):
            tables[tid][k] = high
    check(
        set(tables) == set(cert) == {k for k, t in tasks.items() if t["domain"] == "light"}, "panel"
    )
    prices = {}
    for tid, data in tables.items():
        values = dict(stock_min=minimum(stock[tid], data), custom_min=minimum(tasks[tid], data))
        check(all(cert[tid][k] == price for k, price in values.items()), tid + " MILP mismatch")
        prices[tid] = values
    save(out, prices)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--sweep", type=Path, required=True)
    ap.add_argument("--certificates", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    crosscheck(args.sweep, args.certificates, args.out)
