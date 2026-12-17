"""One judge for both generated controls and independently simulated submissions."""

import math

from .core import Uncertain, check


def evidence(condition, message):
    if not condition:
        raise Uncertain(message)


def usable_water(x, base):
    check(
        set(x["outlets"]) == {"40003", "40004"} and x["cso_m3"] == sum(x["outlets"].values()),
        "corrupt water evidence",
    )
    check(
        len(x["errors_pct"]) == 2 and all(math.isfinite(q) for q in x["errors_pct"]),
        "mass balance missing",
    )
    check(
        min(*x["outlets"].values(), x["flood_m3"], x["stored_m3"], x["nonconverging_pct"]) >= 0,
        "negative result",
    )
    evidence(x["warnings"] == base["warnings"], "new or changed SWMM warning")
    evidence(
        x["nonconverging_pct"] <= 1 and max(map(abs, x["errors_pct"])) <= 1, "poor SWMM convergence"
    )


def water_checks(goal, design, refs):
    checks = {}
    for tag in ("standard", "refined"):
        x = design[tag]
        b = refs["base"][tag]
        ref = refs[goal["relative_to"]][tag]
        for item in (b, x, ref):
            usable_water(item, b)
        check(ref["cso_m3"] > 0, "zero reference CSO")
        target = ref["cso_m3"] * (100 - goal["reduction_pct"]) / 100
        evidence(abs(x["cso_m3"] - target) >= 3, "CSO within 3 m³ of rounded target")
        checks[tag] = {
            "cso": x["cso_m3"] <= target,
            "flood": x["flood_m3"] <= b["flood_m3"],
            "storage": x["stored_m3"] <= b["stored_m3"],
            **{f"outlet_{k}": v <= b["outlets"][k] for k, v in x["outlets"].items()},
        }
    return checks


def sun(x):
    v = x["sun_hours"]
    check(
        len(v) == 3 and all(type(h) is int and 0 <= h <= 18 * 1936 for h in v),
        "bad visibility data",
    )
    evidence(len(set(v)) == 1, "unstable visibility threshold")
    return v[1]


def light_checks(goal, x, refs):
    b = refs["base"]
    check(sun(b) > 0, "zero reference sunlight")
    if "max_dgp" in goal:
        evidence(x.get("dgp") is not None, "no HDR glare evidence")
        check(0 <= x["dgp"] <= 1, "invalid glare score")
        common = {"dgp": x["dgp"] <= goal["max_dgp"], "sun": sun(x) <= sun(refs["top"])}
    else:
        common = {"sun": sun(x) * 100 <= sun(b) * (100 - goal["reduction_pct"])}
    checks = {}
    for tag in ("ambient", "fine"):
        for a in (x, b):
            per = a[tag]["per_desk_hours_300"]
            check(
                len(per) == 18
                and all(0 <= v <= 3650 for v in per)
                and sum(per) == a[tag]["hours_300"],
                "invalid desk counts",
            )
        check(b[tag]["hours_300"] > 0, "dark reference scene")
        checks[tag] = {
            **common,
            "daylight": 100 * x[tag]["hours_300"] >= goal["retain_pct"] * b[tag]["hours_300"],
        }
    return checks


def judge(task, measurements, refs):
    evaluator = water_checks if task["domain"] == "water" else light_checks
    try:
        checks = evaluator(task["goal"], measurements, refs)
    except Uncertain as e:
        return {"status": "UNVERIFIED", "reward": None, "reason": str(e)}
    first, second = checks.values()
    if first != second:
        return {
            "status": "UNVERIFIED",
            "reward": None,
            "reason": "settings disagree",
            "checks": checks,
        }
    ok = all(first.values())
    return {"status": "PASS" if ok else "FAIL", "reward": int(ok), "checks": checks}
