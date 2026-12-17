"""The model sees a compact, public-only representation, one project at a time."""

import json
import re

ROUNDS = 5
LIMIT = 3072
SYSTEM = (
    "You are the engineer responsible for one retrofit project. Meet ALL constraints "
    "simultaneously. Use only this project. Do not explain your reasoning. "
    "Return exactly the requested artifact, without preamble."
)


def compact(x):
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def inputs(t):
    light = t["domain"] == "light"
    opt = {
        k: {c: [p["cost"], p["area"]] for c, p in row.items()} for k, row in t["options"].items()
    }
    if light:
        data = {}
        for k, b in t["baseline"].items():
            g = t["rooms"][k]["geometry"]
            data[k] = dict(
                am=b["am"],
                pm=b["pm"],
                retain=t["retain_pct"][k],
                regular=b["regular"],
                fine=b["fine"],
                **g,
            )
    else:
        data = {
            f"S{i}": {k: row[k] for k in ["length", "diameter", "up", "down"]}
            for i, row in enumerate(t["site"]["pipes"])
        }
    return dict(O=opt, X=data, B=t["budget"], A=t.get("land_m2"), T=t["targets"])


def brief(t):
    v = inputs(t)
    if t["domain"] == "light":
        description = """Allocate shades to eight rooms on one Swiss floor. Cap total direct sun separately for morning (08-13, T['am']) and afternoon (13-18, T['pm']), in annual sensor-hours, lower is better. In EACH room retain at least X[k]['retain'] percent of unshaded annual daylight sensor-hours at >=300 lux on BOTH Radiance settings, allow 0.5 percentage point safety margin. Nine sensors per room; Zurich weather. The judge adds the annual ray disagreement count to both periods conservatively. X gives unshaded am/pm, regular/fine unshaded daylight counts and geometry (m). Independent rooms; inward direction (-axis_y,axis_x), north is +Y. Window spans left..right and sill..head. H = one full-width overhang at head, B = three evenly spaced horizontal blades, L/R = full-height fin at local left/right jamb. Suffix = projection cm per blade. A=None means no separate land cap."""
    else:
        base = t["baseline"]["0.5"]
        description = f"""Design distributed retention on one connected Canadian municipal reach. S0 is upstream, then S1 etc. One plan must meet BOTH outlet limits: short burst peak L/s (T['burst_peak_lps']) and wet storm total volume m3 (T['wet_volume_m3']). Without intervention these are {base["burst"]["peak"]} L/s and {base["wet"]["volume"]} m3. Both storms require zero reported flooding and end network storage. SWMM at 1 and 0.5 second maximum steps, tighter pair when inconclusive. Burst 30 mm in one hour, initially empty. Wet 39.17 mm in two hours with facilities initially 45% saturated. Each reach drains a 24 m wide strip, 80% impervious. X gives length, pipe diameter, upstream/downstream inverts (m). G1-3 = rain gardens, 300 mm surface ponding, soil and gravel. C1-3 = deep underground infiltration cells with 1200 mm storage layer and void ratio 5. Sizes increase by suffix. Each intercepts 90% of impervious runoff."""
    lines = [
        description,
        "Choose exactly one listed code per location. 'none' means no work at this location. Leaving ALL locations untreated violates the targets.",
        f"Total cost must be <= B={v['B']}. Total area must be <= A={v['A']} if A is numeric. Meet targets T={compact(v['T'])}.",
        "Options O by location, code:cost/area_m2. Use the exact codes including case.",
    ]
    for k, row in v["O"].items():
        lines.append(k + "  " + "  ".join(f"{c}:{a}/{b}" for c, (a, b) in row.items()))
    lines.append("Measurements X by location, columns: " + " ".join(next(iter(v["X"].values()))))
    for k, row in v["X"].items():
        lines.append(k + "  " + " ".join(map(str, row.values())))
    return "\n".join(lines)


def messages(t, arm, records):
    body = brief(t)
    if arm == "direct":
        instruction = "One final submission. No tools. Output ONLY a JSON object mapping every location to its chosen code."
    else:
        instruction = """Implement just the function solve(O, X, B, A, T, H) in Python 3.10. The runner calls it with the actual input dictionaries. Return a dict mapping ALL locations to product codes. Never redefine or copy the input data. O[k][code] is a two-element list [cost,area]. X[k] is a dict keyed by the column names. Keys k are strings. T is a dict of target limits. H is a list of previous trials, oldest first. You may return H[i]['plan'] to retain a previous design. You have 4 CPU seconds, 512 MiB and Python standard library (math, itertools, copy, collections, functools, heapq, bisect, operator, statistics, fractions, decimal, json, random). No numpy, files, network, or outside packages. Your job is to produce a feasible retrofit, not to minimize cost. The all-none plan fails. Use engineering estimates of the effects."""
        if arm == "shared":
            instruction += (
                "\nPrepare the initial design. You will have four later turns to review. H=[]"
            )
        else:
            if arm == "sim":
                instruction += "\nAfter a legal submission the simulator reports the actual achieved metrics. Use those measurements to revise. Keep a verified PASS if one exists. "
                instruction += (
                    "The report contains conservative totals am,pm and per-room [am,pm,lower daylight retention %,ray error] before adding ray error."
                    if t["domain"] == "light"
                    else "The report contains worst-case peak and wet volume across accepted steps, flooding and final storage."
                )
            else:
                instruction += "\nYou can compute and review cost, area and legality only. No simulator feedback is available. "
            instruction += f"\nTurn {len(records) + 1} of {ROUNDS}. " + (
                "This is the final submission; choose your best design."
                if len(records) + 1 == ROUNDS
                else "Submit an improved design, or retain your best if appropriate."
            )
            instruction += "\nH=" + compact(history(records, arm))
            instruction += (
                "\nYour most recent code (not automatically executed in this turn):\n"
                + records[-1]["source"][-3500:]
            )
        instruction += "\nOutput exactly one short Python code block starting with def solve(O, X, B, A, T, H): and ending with the return statement. Strict runtime rule: no itertools.product, no full enumeration, no recursive search. Limit the search to at most 1000 designs. Construct a budget-feasible plan with a fast heuristic. Use compact loops. Limit the function to 35 lines. No # comments, no docstrings, no sample calls, no tests."
    return [
        dict(role="system", content=SYSTEM),
        dict(role="user", content=body + "\n" + instruction),
    ]


def history(records, arm):
    reports = []
    for r in records:
        d = dict(plan=r["plan"], **r["static"])
        if arm == "sim" and r["static"]["legal"]:
            d["report"] = r["feedback"]
        reports.append(d)
    return reports


def source(text):
    blocks = re.findall(r"```(?:python3?|py|json)?[ \t]*\n(.*?)```", text, flags=re.S | re.I)
    return (blocks[-1] if blocks else text).strip()


def inspect_plan(t, plan, error):
    if error:
        return {"legal": False, "error": error}
    if type(plan) is not dict or plan.keys() != t["options"].keys():
        return {"legal": False, "error": "Expected exactly one code per location"}
    bad = [k for k, v in plan.items() if type(v) is not str or v not in t["options"][k]]
    if bad:
        return {"legal": False, "error": "Unlisted product at " + ",".join(bad)}
    items = [t["options"][k][c] for k, c in plan.items()]
    cost = sum(x["cost"] for x in items)
    a = round(sum(x["area"] for x in items), 5)
    return dict(
        legal=cost <= t["budget"] and a <= t.get("land_m2", float("inf")), cost=cost, area=a
    )
