"""Qualification runs and falsification attempts. Never consulted by the judge."""

from math import prod

from ..core import check
from . import baselines, judge


def optical_table(task, plan, table):
    # Rooms are physically independent. Only their budget and exposure totals are coupled.
    metrics = {k: table[k][c] for k, c in plan.items()}
    reasons = judge.optical(task, metrics)
    return dict(
        design=plan,
        resources=judge.validate(task, plan),
        metrics=metrics,
        status="FAIL" if reasons else "PASS",
        reason=", ".join(reasons),
        reward=int(not reasons),
    )


def light_count(task, table):
    """Exact integer count by cost DP and a bounded search over compatible products."""
    from .facade import daylight, exposure

    budget = task["budget"]
    targets = task["targets"]
    # Suffix lower bounds for any remaining AM/PM linear combination at a given budget.
    weights = ((1, 0), (0, 1), (1, 1), (1, 2), (2, 1))
    counts = [1] * (budget + 1)
    bounds = [[0] * (budget + 1) for _ in weights]
    stages = []
    for key, menu in reversed(list(task["options"].items())):
        row = table[key]
        viable = [
            (p["cost"], *exposure(row[c]))
            for c, p in menu.items()
            if daylight(row[c], row["none"], task["retain_pct"][key])
        ]
        counts = [
            sum(counts[b - p["cost"]] for p in menu.values() if p["cost"] <= b)
            for b in range(budget + 1)
        ]
        bounds = [
            [
                min(i * x + j * y + old[b - cost] for cost, x, y in viable if cost <= b)
                for b in range(budget + 1)
            ]
            for (i, j), old in zip(weights, bounds)
        ]
        stages.append((viable, bounds))

    def count(index, budget, am, pm):
        if index < 0:
            return int(min(am, pm) >= 0)
        choices, limits = stages[index]
        if any(i * am + j * pm < bound[budget] for (i, j), bound in zip(weights, limits)):
            return 0
        return sum(
            count(index - 1, budget - cost, am - x, pm - y)
            for cost, x, y in choices
            if cost <= budget and am >= x and pm >= y
        )

    return counts[budget], count(len(stages) - 1, budget, targets["am"], targets["pm"])


def water_count(task):
    """Count all legal drainage combinations using two partial inventories and a Fenwick tree."""
    menus = list(task["options"].values())
    mid = len(menus) // 2
    money, land = task["budget"], task["land_m2"]

    def sums(menus):
        states = [(0, 0)]
        for row in menus:
            states = [
                (c + r["cost"], a + r["area"])
                for c, a in states
                for r in row.values()
                if c + r["cost"] <= money and a + r["area"] <= land
            ]
        return sorted(states)

    left = sums(menus[:mid])
    right = sums(menus[mid:])
    tree = [0] * (land + 2)
    pos = total = 0
    for cost, area in reversed(right):
        while pos < len(left) and left[pos][0] <= money - cost:
            i = left[pos][1] + 1
            while i < len(tree):
                tree[i] += 1
                i += i & -i
            pos += 1
        i = land - area + 1
        while i:
            total += tree[i]
            i -= i & -i
    return total


def qualify(args):
    case, table, higher, folder = args
    task, design, expected = case
    tid = task["id"]
    light = task["domain"] == "light"
    controls = baselines.controls(task, table)
    trials = baselines.stress(task)
    results = {}
    for name, plan in (controls | trials).items():
        if light:
            result = optical_table(task, plan, table)
            high = optical_table(
                task | {"baseline": {k: r["none"] for k, r in higher.items()}}, plan, higher
            )
            check(high["reason"] == result["reason"], tid + " resolution change")
        else:
            result = judge.evaluate(task, plan, folder)
        results[name] = result
    # Use a legal, substantial installation as a counterexample, not a malformed submission.
    negative = max(
        (r for k, r in results.items() if k in controls and r["status"] == "FAIL"),
        key=lambda r: r["resources"]["cost"],
    )
    replay = {}
    for label, plan, metrics in (
        ("PASS", design, expected),
        ("FAIL", negative["design"], negative["metrics"]),
    ):
        receipt = judge.evaluate(task, plan, folder)
        check(
            receipt["status"] == label and receipt["metrics"] == metrics,
            tid + " independent " + label,
        )
        replay[label] = receipt
    if light:
        legal, solutions = light_count(task, table)
        check(0 < solutions < legal, "no decision boundary")
    else:
        legal, solutions = water_count(task), None
    stats = dict(
        id=tid,
        domain=task["domain"],
        locations=len(task["options"]),
        combinations=prod(map(len, task["options"].values())),
        legal=legal,
        solutions=solutions,
        **{k: results[k]["status"] for k in controls},
    )
    for status in ("PASS", "FAIL", "UNVERIFIED"):
        stats["stress_" + status.lower()] = sum(results[k]["status"] == status for k in trials)
    return dict(stats=stats, controls=results, replay=replay)
