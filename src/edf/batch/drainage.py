"""Multi-site SWMM design tasks. Native Dutch network and reconstructed GIS reaches."""

import math
import re
import shutil
import subprocess
import sys

from ..core import check, require
from . import pipes


def extract(raw):
    sites, stats = pipes.extract(raw)
    for site in sites:
        # A uniform notional 24 m-wide tributary strip per pipe. Area in m².
        site["plots"] = {
            f"S{i}": round(e["length"] * 24 * 0.065) for i, e in enumerate(site["pipes"])
        }
    block = (raw / "Tuindorp.inp").read_text().split("[SUBCATCHMENTS]")[1].split("[SUBAREAS]")[0]
    plots = {}
    for line in block.splitlines():
        if line.startswith("sub_"):
            s, g, n, a, f, *_ = line.split()
            if float(f) >= 30 and float(a) > 0.05:
                plots[s] = round(float(a) * 10000 * 0.065)
    sites.append(
        dict(
            id="NLTUINDORP",
            domain="water",
            source=dict(city="Tuindorp", member="data/Tuindorp/networks/Tuindorp.inp"),
            plots=plots,
        )
    )
    return sites, stats


def setup(raw, work):
    (work / "prep").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(raw / "Tuindorp.inp", work / "prep/Tuindorp.inp")


def model(site, plan, step, prep):
    # 5 minute intensities in mm/h. Synthetic 30 mm burst on a common clock.
    storm = "\n".join(
        f"Storm {5 * i // 60}:{5 * i % 60:02d} {v}"
        for i, v in enumerate([10, 20, 35, 50, 75, 60, 40, 30, 20, 10, 5, 5, 0])
    )
    if site["id"] == "NLTUINDORP":
        storm = re.sub(
            r"^Storm (\S+) (\d+)$",
            lambda m: "Storm " + m[1] + " " + str(float(m[2]) * 0.65),
            storm,
            flags=re.M,
        )
        text = (prep / "Tuindorp.inp").read_text()
        text = re.sub(
            r"^R_([123]) +INTENSITY.*$", r"R_\1 INTENSITY 0:05 1 TIMESERIES Storm", text, flags=re.M
        )
        text = re.sub(
            r"^\[TIMESERIES\].*?^\[REPORT\]",
            f"[TIMESERIES]\n{storm}\n[REPORT]",
            text,
            flags=re.M | re.S,
        )
        for name, val in [
            ("REPORT_START_TIME", "00:00:00"),
            ("ROUTING_STEP", step),
            ("MAX_TRIALS", 100),
            ("HEAD_TOLERANCE", 0.0015),
            ("WET_STEP", "00:00:15"),
            ("MINIMUM_STEP", 0.1),
        ]:
            text = re.sub("^" + name + " .*$", f"{name} {val}", text, flags=re.M)
    else:
        text = f"""[TITLE]
{site["id"]} - reconstructed reach, imposed tributary strips
[OPTIONS]
FLOW_UNITS LPS
FLOW_ROUTING DYNWAVE
INFILTRATION HORTON
START_DATE 07/01/2020
END_DATE 07/01/2020
END_TIME 03:00:00
REPORT_START_DATE 07/01/2020
ROUTING_STEP {step}
VARIABLE_STEP 0.75
MINIMUM_STEP 0.1
MAX_TRIALS 50
REPORT_STEP 00:01:00
WET_STEP 00:00:30
DRY_STEP 00:01:00
THREADS 1
[RAINGAGES]
G INTENSITY 0:05 1 TIMESERIES Storm
[TIMESERIES]
{storm}
"""
        edges = site["pipes"]
        sections = {
            name: []
            for name in [
                "SUBCATCHMENTS",
                "SUBAREAS",
                "INFILTRATION",
                "JUNCTIONS",
                "CONDUITS",
                "XSECTIONS",
                "OUTFALLS",
            ]
        }
        for i, e in enumerate(edges):
            last = i == len(edges) - 1
            dest = "OUT" if last else f"N{i + 1}"
            delta = 0 if last else e["down"] - edges[i + 1]["up"]
            sections["SUBCATCHMENTS"].append(
                f"S{i} G N{i} {24 * e['length'] / 10000:.7f} 80 {e['length']} 1 0"
            )
            sections["SUBAREAS"].append(f"S{i} 0.014 0.16 1 3 25 OUTLET")
            sections["INFILTRATION"].append(f"S{i} 55 5 4 7 0")
            sections["JUNCTIONS"].append(f"N{i} {e['up']} 4 0 0 0")
            sections["CONDUITS"].append(f"C{i} N{i} {dest} {e['length']} 0.013 0 {delta:.4f} 0 0")
            sections["XSECTIONS"].append(f"C{i} CIRCULAR {e['diameter']} 0 0 0 1")
        sections["OUTFALLS"].append(f"OUT {edges[-1]['down']} FREE NO")
        for name, rows in sections.items():
            text += "[" + name + "]\n" + "\n".join(rows) + "\n"
    text += """
[LID_CONTROLS]
Garden BC
Garden SURFACE 300 0.0 0.1 0.1 5
Garden SOIL 300 0.437 0.105 0.047 30 30 61
Garden STORAGE 500 0.35 7 0 NO
Garden DRAIN 0 0.5 6 6 0 0
[LID_USAGE]
"""
    for name, area in sorted(site["plots"].items()):
        if name in plan:
            text += f"{name} Garden 1 {area} {math.sqrt(area):.1f} 0 85 0 * * 0\n"
    return text


def parse(text, native):
    check(
        "ERROR " not in text and "Total elapsed time" in text,
        "invalid report " + str([s for s in text.splitlines() if "ERROR" in s])[:200],
    )
    block = text.split("Outfall Loading Summary")[1].split("  System")[0]
    out = {}
    for line in block.splitlines():
        row = line.split()
        if row and row[0] in ("OUT", "j_90431", "j_90550"):
            out[row[0]] = [
                round(float(row[-2]) * (1000 if native else 1), 3),
                round(float(row[-1]) * 1000),
            ]
    check(len(out) == (2 if native else 1), "outfall count")

    def value(field):
        return round(float(next(s for s in text.splitlines() if field in s).split()[-1]) * 1000)

    errors = [float(q) for q in re.findall(r"Continuity Error .*?([+-]?[0-9]+\.[0-9]+)", text)]
    check(len(errors) == 2, "mass balance")
    return dict(
        outfalls=out,
        volume=sum(v[1] for v in out.values()),
        peak=max(v[0] for v in out.values()),
        storage=value("Final Stored Volume"),
        flood=value("Flooding Loss"),
        errors=errors,
        nonconverging=float(re.search(r"Steps Not Converging\s+:\s*([\d.]+)", text)[1]),
        warnings=[s.strip() for s in text.splitlines() if "WARNING" in s],
    )


def simulate(site, plan, w):
    result = {}
    for tag, step in [("standard", "00:00:01"), ("refined", "0.5")]:
        inp = model(site, plan, step, w.parent / "prep")
        (w / (tag + ".inp")).write_text(inp)
        proc = subprocess.run(
            [sys.executable, "-m", "edf.water", tag],
            cwd=w,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=180,
        )
        report = (w / (tag + ".rpt")).read_text(errors="replace")
        result[tag] = parse(report, site["id"] == "NLTUINDORP")
        check(proc.returncode == 0, proc.stderr[-250:])
    return result


def plans(site):
    order = sorted(site["plots"], key=lambda name: (-site["plots"][name], name))
    n = max(2, min(len(order) // 3, 16))
    return dict(
        base=[],
        best=order[:n],
        weak=order[-n:],
        next=order[1 : n + 1],
        unbuilt=order[1:n],
        draft=order[-n:],
        plus=order[-n:] + [order[0]],
    )


def validate(site, plan, rules):
    require(
        type(plan) is list and all(type(k) is str and k in site["plots"] for k in plan),
        "unknown plot",
    )
    require(len(plan) == len(set(plan)) <= rules["limit"], "count or duplicate")
    require(not set(plan).intersection(rules.get("banned", [])), "withdrawn plot")
    require(set(plan).issuperset(rules.get("keep", [])), "missing approved work")
    area = sum(site["plots"][k] for k in plan)
    require(area <= rules["area_m2"], "area budget")
    return dict(count=len(plan), area_m2=area)


def proposals(site, records):
    choices = plans(site)
    n = len(choices["best"])
    for code, title, metric, good, bad, extra in [
        ("V", "削减总外排体积", "volume", "best", "weak", {}),
        (
            "R",
            "最大场地退出后重排",
            "volume",
            "next",
            "unbuilt",
            dict(keep=choices["unbuilt"], banned=choices["best"][:1]),
        ),
        ("P", "保留已批设施并增设一处削峰", "peak", "plus", "draft", dict(keep=choices["draft"])),
    ]:
        scores = {
            k: [records[k][tag][metric] for tag in ("standard", "refined")] for k in (good, bad)
        }
        y = max(scores[good])
        z = min(scores[bad])
        if z - y < (7 if metric == "volume" else 3):
            continue
        limit = math.floor((y + z) / 2)
        if limit >= min(q[metric] for q in records["base"].values()):
            continue
        budget = math.ceil(
            max(sum(site["plots"][s] for s in choices[k]) for k in [good, bad]) * 1.06
        )
        yield (
            code,
            title,
            dict(limit=n + int(code == "P"), area_m2=budget, **extra),
            dict(metric=metric, limit=limit),
            good,
            bad,
        )


def score(task, x):
    goal = task["goal"]
    metric = goal["metric"]
    checks = []
    for key in ("standard", "refined"):
        v = x[key]
        b = task["baseline"][key]
        for row in [v, b]:
            if (
                row["nonconverging"] > 1
                or max(map(abs, row["errors"])) > 1
                or row["warnings"] != b["warnings"]
            ):
                return "UNVERIFIED", "continuity, convergence or warning"
        if abs(v[metric] - goal["limit"]) < (3 if metric == "volume" else 1):
            return "UNVERIFIED", "boundary of report precision"
        checks.append(
            (
                v[metric] <= goal["limit"],
                v["flood"] <= b["flood"],
                v["storage"] <= b["storage"],
                v["volume"] <= b["volume"],
                v["peak"] <= b["peak"],
            )
        )
    if checks[0] != checks[1]:
        return "UNVERIFIED", "routing steps disagree"
    if not all(checks[0]):
        return "FAIL", "performance or downstream constraint"
    return "PASS", ""


def brief(task):
    goal = task["goal"]
    metric = "总外排体积（m³）" if goal["metric"] == "volume" else "最大单排口峰值（L/s）"
    origin = (
        "荷兰原生管网，合成降雨 19.5 mm"
        if task["site"]["id"] == "NLTUINDORP"
        else "市政 GIS 实测属性衍生的连续管段，假设每段服务宽 24 m 的带状汇水区，合成降雨 30 mm"
    )
    return (
        f"{origin}。{metric}不超过 {goal['limit']}。提交完整的生物滞留设施位置 JSON 字符串数组，"
        "每个编号只能使用一次。site.plots 给出各处固定面积（m²），遵守 rules 的项数、面积、保留和禁用清单。"
        "两种路由步长均须达标，外排总体积、最大单排口峰值、地面溢水量和期末管网存水均不能超过无改造基线。"
    )
