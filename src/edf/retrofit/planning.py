"""Construct feasibility witnesses with a cost/land dynamic program.

No witness, predicted gain or solver table is used to grade a submission.
"""

import math

from . import facade, storm


def search(task, gains, weight):
    """Keep one incumbent per narrow resource bin. Always enforce the exact bounds."""
    budget = task["budget"]
    land = task.get("land_m2")
    # (value, cost, land used, sequence of product codes)
    states = {(0, 0): (0.0, 0, 0, ())}
    for key, menu in gains.items():
        new = {}
        for code, (x, y) in menu.items():
            item = task["options"][key][code]
            gain = weight * x + (1 - weight) * y
            for value, spent, occupied, seq in states.values():
                cost = spent + item["cost"]
                area = occupied + (item["area"] if land else 0)
                if cost > budget or (land and area > land):
                    continue
                bucket = (cost * 80 // budget, area * 60 // land) if land else (cost, 0)
                if bucket not in new or value + gain > new[bucket][0]:
                    new[bucket] = (value + gain, cost, area, seq + (code,))
        states = new
    return dict(zip(gains, max(states.values())[3], strict=True))


def potential(task, single):
    base = storm.performance(task["baseline"]["1"])
    gains = {}
    for k, menu in single.items():
        gains[k] = {"none": (0, 0)}
        for c, row in menu.items():
            if storm.sound(row) and storm.safe(row):
                gains[k][c] = tuple(1 - v / b for v, b in zip(storm.performance(row), base))
    return gains


def street_case(record):
    tid, site, base, single = record
    opts = storm.options(site)
    if any(not storm.sound(r) or not storm.safe(r) for r in base.values()):
        return None
    # A common allowance per metre. Funds and surface land are separate resources.
    length = sum(e["length"] for e in site["pipes"])
    task = dict(
        id=tid,
        domain="water",
        site=site,
        options=opts,
        baseline=base,
        budget=round(142 * length),
        land_m2=round(0.70 * length),
    )
    gains = potential(task, single)
    candidates = {}
    for i in range(1, 10):
        plan = search(task, gains, i / 10)
        code = tuple(plan.values())
        if code not in candidates:
            candidates[code] = (plan, storm.simulate(site, opts, plan, "1"))
    choices = []
    ref = storm.performance(base["1"])
    for plan, result in candidates.values():
        if not storm.sound(result) or not storm.safe(result):
            continue
        reductions = [1 - v / b for v, b in zip(storm.performance(result), ref)]
        choices.append((min(reductions) + 0.4 * sum(reductions), plan, result))
    for _, plan, coarse in sorted(choices, key=lambda item: -item[0]):
        refined = storm.simulate(site, opts, plan, "0.5")
        if not storm.sound(refined) or not storm.safe(refined):
            continue
        peak, volume = [
            max(pair) for pair in zip(storm.performance(coarse), storm.performance(refined))
        ]
        task["targets"] = dict(
            burst_peak_lps=math.ceil(peak + max(1, 0.008 * ref[0])),
            wet_volume_m3=math.ceil(volume + max(2, 0.008 * ref[1])),
        )
        return task, plan, {"1": coarse, "0.5": refined}
    return None


def floor_case(record):
    tid, room_list, rows = record
    rooms = {f"W{i + 1}": r for i, r in enumerate(room_list)}
    baseline = {}
    floor = {}
    opts = {}
    eligible = {}
    for k, response in zip(rooms, rows, strict=True):
        room = rooms[k]
        base = baseline[k] = response["none"]
        if min(base["regular"], base["fine"]) < 2000 or base["sun"] < 150:
            return None
        target = floor[k] = 92 if room["source"]["roomtype"] == "Bedroom" else 94
        opts[k] = {}
        eligible[k] = {}
        for c, r in response.items():
            clear = facade.daylight(r, base, target)
            if clear is None or not facade.ray_ok(r):
                continue
            opts[k][c] = facade.product(room, c)
            if clear:
                eligible[k][c] = facade.exposure(r)
        if "none" not in eligible[k] or len(eligible[k]) < 4 or len(opts[k]) < 7:
            return None
    budget = round(0.62 * sum(facade.product(r, "H65")["cost"] for r in room_list))
    task = dict(
        id=tid,
        domain="light",
        rooms=rooms,
        options=opts,
        baseline=baseline,
        budget=budget,
        retain_pct=floor,
    )
    before = [sum(v) for v in zip(*(facade.exposure(x) for x in baseline.values()))]
    if min(before) < 1500:
        return None
    gains = {
        k: {
            c: tuple((x - y) / b for x, y, b in zip(row["none"], values, before))
            for c, values in row.items()
        }
        for k, row in eligible.items()
    }
    best = None
    for weight in (0.2, 0.35, 0.45, 0.5, 0.55, 0.65, 0.8):
        plan = search(task, gains, weight)
        after = [sum(v) for v in zip(*(eligible[k][c] for k, c in plan.items()))]
        fractions = [1 - x / y for x, y in zip(after, before)]
        score = min(fractions) + 0.4 * sum(fractions)
        if best is None or score > best[0]:
            best = score, plan, after
    _, plan, after = best
    # Leave room for alternatives. Round absolute limits up to tens of point-hours.
    limits = [math.ceil((x + 0.06 * (b - x)) / 10) * 10 for x, b in zip(after, before)]
    if any(x > 0.90 * b for x, b in zip(limits, before)) or len(set(plan.values()) - {"none"}) < 2:
        return None
    task["targets"] = dict(zip(("am", "pm"), limits))
    evidence = {k: row[plan[k]] for k, row in zip(rooms, rows)}
    return task, plan, evidence


def confirm_floor(case, responses, higher):
    """Remove products that don't agree under the two additional optical settings."""
    task, plan, _ = case
    for k, menu in task["options"].items():
        for c in list(menu):
            low = responses[k][c]
            high = higher[k][c]
            minimum = task["retain_pct"][k]
            a = facade.daylight(low, responses[k]["none"], minimum)
            b = facade.daylight(high, higher[k]["none"], minimum)
            if a is None or a != b or not facade.ray_ok(high):
                del menu[c]
        if plan[k] not in menu or "none" not in menu or len(menu) < 6:
            return False
    return True


def stable_reach(record):
    _, _, base, single = record
    # Keep numerical headroom for simultaneous interventions.
    rows = list(base.values()) + [r for m in single.values() for r in m.values()]
    return all(
        storm.sound(r) and all(max(map(abs, e["errors"])) <= 0.35 for e in r.values()) for r in rows
    )
