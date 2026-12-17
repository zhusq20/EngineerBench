"""Public contract. Only frozen task data and a fresh physical run enter the verdict."""

from ..core import Rejected, Uncertain, check, require
from . import facade, storm


def validate(task, plan):
    options = task["options"]
    require(type(plan) is dict and plan.keys() == options.keys(), "submit one choice per location")
    cost = 0
    area = 0
    for k, code in plan.items():
        require(type(code) is str and code in options[k], f"unknown product at {k}")
        item = options[k][code]
        cost += item["cost"]
        area += item["area"]
    require(cost <= task["budget"], "budget exceeded")
    if "land_m2" in task:
        require(area <= task["land_m2"], "land allowance exceeded")
    return dict(cost=cost, area_m2=round(area, 5))


def optical(task, metrics):
    reasons = []
    for k, baseline in task["baseline"].items():
        r = metrics[k]
        for x in (baseline, r):
            check(x["am"] + x["pm"] == x["sun"] and 0 <= x["sun"] <= 32850, "sun evidence")
            check(all(0 <= x[v] <= 32850 for v in ("regular", "fine")), "illuminance evidence")
            if not facade.ray_ok(x):
                raise Uncertain(k + " ray disagreement")
        ok = facade.daylight(r, baseline, task["retain_pct"][k])
        if ok is None:
            raise Uncertain(k + " daylight disagreement or insufficient margin")
        if not ok:
            reasons.append(k + " daylight")
    for period, total in zip(
        ("am", "pm"), map(sum, zip(*(facade.exposure(x) for x in metrics.values())))
    ):
        if total > task["targets"][period]:
            reasons.append(period + " direct sun")
    return reasons


def hydraulic(task, rows):
    """A pair of complete, converged routings must agree on every constraint."""
    target = task["targets"]
    verdicts = []
    for r in rows:
        if not storm.sound(r):
            return None
        peak, volume = storm.performance(r)
        verdicts.append(
            [
                name
                for name, ok in (
                    ("burst peak", peak <= target["burst_peak_lps"]),
                    ("wet volume", volume <= target["wet_volume_m3"]),
                    ("flooding or final network storage", storm.safe(r)),
                )
                if not ok
            ]
        )
    if len(verdicts) != 2 or verdicts[0] != verdicts[1]:
        return None
    # Reject materially divergent metrics even when both lie on one side of a limit.
    for event in storm.STORMS:
        for metric, atol in (("peak", 1), ("volume", 2)):
            a, b = (r[event][metric] for r in rows)
            if abs(a - b) > max(atol, 0.01 * max(a, b)):
                return None
    return verdicts[0]


def evaluate(task, plan, folder, evidence=None):
    result = {"design": plan, "metrics": {}}
    metrics = result["metrics"]
    try:
        result["resources"] = validate(task, plan)
        if task["domain"] == "light":
            for k, room in task["rooms"].items():
                metrics[k] = facade.measure(
                    room, plan[k], folder, evidence / k if evidence else None
                )
            reasons = optical(task, metrics)
        else:
            for pair in (storm.STEPS[:2], storm.STEPS[2:]):
                for step in pair:
                    metrics[step] = storm.simulate(
                        task["site"],
                        task["options"],
                        plan,
                        step,
                        folder,
                        evidence / step if evidence else None,
                    )
                reasons = hydraulic(task, [metrics[s] for s in pair])
                if reasons is not None:
                    break
            if reasons is None:
                raise Uncertain("both routing pairs inconclusive")
    except Rejected as e:
        reasons = [str(e)]
    except Uncertain as e:
        return dict(result, status="UNVERIFIED", reward=None, reason=str(e))
    return dict(
        result,
        status="FAIL" if reasons else "PASS",
        reward=int(not reasons),
        reason=", ".join(reasons),
    )
