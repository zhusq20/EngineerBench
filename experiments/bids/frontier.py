"""Exact minimum-price certificate, computed offline. No feedback to the solver."""

from edf.core import check
from edf.retrofit import facade


def optimum(task, table):
    """Branch and bound using five lower bounds on the remaining exposure.

    For every suffix and remaining budget, minimize weighted exposure ignoring the
    two individual caps. If ANY lower bound exceeds its corresponding weighted
    allowance the prefix cannot be completed. Only strictly cheaper bids matter.
    """
    check(task["domain"] == "light", "independent rooms required")
    keys = list(task["options"])
    budget = task["budget"]
    weights = [(1, 0), (0, 1), (1, 1), (1, 2), (2, 1)]
    lower = [[0] * (budget + 1) for _ in weights]
    stages = []
    for k in reversed(keys):
        rows = table[k]
        base = task["baseline"][k]
        check(rows["none"] == base, "baseline mismatch")
        choices = []
        for code, item in task["options"][k].items():
            row = rows[code]
            ok = facade.daylight(row, base, task["retain_pct"][k])
            check(ok is not None and facade.ray_ok(row), "uncertain option")
            if ok:
                choices.append((item["cost"], *facade.exposure(row), code))
        # A cheaper (or tied) option with both exposures no worse can replace this one.
        keep = []
        for option in sorted(choices):
            _, x, y, _ = option
            if not any(a <= x and b <= y for _, a, b, _ in keep):
                keep.append(option)
        lower = [
            [
                min(i * x + j * y + old[b - cost] for cost, x, y, _ in keep if cost <= b)
                for b in range(budget + 1)
            ]
            for (i, j), old in zip(weights, lower)
        ]
        stages.append((keep, lower))

    best, design = budget + 1, None

    def visit(index, spent, am, pm, seq):
        nonlocal best, design
        if index < 0:
            best, design = spent, dict(zip(keys, seq, strict=True))
            return
        choices, bounds = stages[index]
        money = best - spent - 1
        if any(i * am + j * pm < bound[money] for (i, j), bound in zip(weights, bounds)):
            return
        for cost, x, y, code in choices:
            if spent + cost >= best:
                break
            if am >= x and pm >= y:
                visit(index - 1, spent + cost, am - x, pm - y, seq + (code,))

    visit(len(keys) - 1, 0, task["targets"]["am"], task["targets"]["pm"], ())
    check(design is not None, "no compliant bid")
    return best, design
