"""Controls are evaluated only after targets are fixed. None is used to choose sites."""

import random

from . import facade, storm


def greedy(task, priority):
    options = task["options"]
    plan = dict.fromkeys(options, "none")
    choices = [
        (priority(k, c, item), k, c)
        for k, menu in options.items()
        for c, item in menu.items()
        if c != "none"
    ]
    money = task["budget"]
    land = task.get("land_m2", float("inf"))
    for value, k, c in sorted(choices, reverse=True):
        item = options[k][c]
        if value <= 0 or plan[k] != "none" or item["cost"] > money or item["area"] > land:
            continue
        money -= item["cost"]
        land -= item["area"]
        plan[k] = c
    return plan


def controls(task, responses):
    """The final greedy baseline can observe independent one-location simulations."""
    rng = random.Random(task["id"])
    cases = {
        "largest_area": greedy(task, lambda k, c, p: p["area"]),
        "area_per_cost": greedy(task, lambda k, c, p: p["area"] / p["cost"]),
        "random": greedy(task, lambda k, c, p: rng.random()),
    }
    if task["domain"] == "light":
        base = task["baseline"]
        totals = [sum(r[tag] for r in base.values()) for tag in ("am", "pm")]

        def physical(k, c, p):
            v = responses[k][c]
            if not facade.daylight(v, base[k], task["retain_pct"][k]):
                return 0
            return sum((base[k][key] - v[key]) / b for key, b in zip(("am", "pm"), totals))

        def priority(k, c, p):
            return base[k]["sun"] * p["area"]
    else:
        base = storm.performance(task["baseline"]["1"])

        def physical(k, c, p):
            row = responses[k][c]
            if not storm.sound(row) or not storm.safe(row):
                return 0
            return sum(1 - x / y for x, y in zip(storm.performance(row), base))

        def priority(k, c, p):
            return task["site"]["pipes"][int(k[1:])]["length"] * p["area"]

    cases.update(
        largest_demand=greedy(task, priority),
        single_gain=greedy(task, physical),
        gain_per_cost=greedy(task, lambda k, c, p: physical(k, c, p) / p["cost"]),
    )
    if task["domain"] == "light":
        from .planning import search

        by_area = {
            k: {c: (round(p["area"] * 100000), 0) for c, p in menu.items()}
            for k, menu in task["options"].items()
        }
        cases["max_area"] = search(task, by_area, 1)
    else:
        cases["max_area"] = max_area(task)
    return cases


def stress(task, n=16):
    """Separate random-pack trials, reproducible and independent of the witness search."""
    rng = random.Random("stress:" + task["id"])
    return {f"draw_{i:02d}": greedy(task, lambda k, c, p: rng.random()) for i in range(n)}


def max_area(task):
    """Maximise land used by a drainage plan, breaking ties by cost and product codes."""
    # For each exact area retain the cheapest partial plan.
    states = {0: (0, ())}
    for menu in task["options"].values():
        new = {}
        for area, (spent, seq) in states.items():
            for c, p in menu.items():
                cost = spent + p["cost"]
                if cost > task["budget"]:
                    continue
                value = area + p["area"]
                if value > task["land_m2"]:
                    continue
                entry = (cost, seq + (c,))
                if value not in new or entry < new[value]:
                    new[value] = entry
        states = new
    return dict(zip(task["options"], states[max(states)][1], strict=True))
