"""Loenen adapter. All geometry, treatment shares and SWMM settings are server owned."""

import csv
import io
import math
import re
import subprocess
import sys
from decimal import Decimal
from zipfile import ZipFile

from .core import check, read, require, save


def prepare(raw, folder):
    import openpyxl

    prefix = "data/Loenen - v8/"
    with ZipFile(raw / "loenen.zip") as z:
        text = z.read(prefix + "Loenen - v8.inp").decode().replace("\r\n", "\n")
        wb = openpyxl.load_workbook(
            io.BytesIO(z.read(prefix + "implementation_details.xlsx")), data_only=True
        )

    def sheet(name):
        rows = list(wb[name].values)
        return [s.replace(" ", "_") for s in rows[1][1:8]], {r[0]: r[1:8] for r in rows[2:] if r[0]}

    names, areas = sheet("Allowed_NBS (m²)")
    columns, shares = sheet("Allowed_imperviousness_area (%)")
    check(names == columns and len(set(names)) == 7, "facility columns")
    rows = text.split("[SUBCATCHMENTS]")[1].split("[SUBAREAS]")[0]
    opts = []
    sites = {}
    for line in rows.splitlines():
        if not line.startswith("SubC_"):
            continue
        s, _, _, ha, pct, *_ = line.split()
        m2 = float(ha) * 1e4
        sites[s] = m2 * float(pct) / 100
        for j, kind in enumerate(names):
            a, t = areas[s][j], shares[s][j]
            if kind != "Cistern" and 0 < a < m2 and 0 < t <= 100:
                opts.append((s, kind, round(a, 2), t))
    check(len(sites) == 325 and len(opts) == 1887, "unexpected Loenen inventory")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "network.inp").write_text(text)
    with (folder / "eligible.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["site", "facility", "footprint_m2", "from_impervious_pct"])
        w.writerows(opts)
    save(folder / "impervious_m2.json", sites)


def inventory(folder):
    with (folder / "eligible.csv").open() as f:
        return {
            (r["site"], r["facility"]): (Decimal(r["footprint_m2"]), r["from_impervious_pct"])
            for r in csv.DictReader(f)
        }


def key(x):
    return x["site"], x["facility"]


def validate(folder, plan, rules):
    require(
        type(plan) is list and len(plan) <= rules["limit"], "expected an array within project limit"
    )
    opts = inventory(folder)
    sites = set()
    total = Decimal(0)
    for x in plan:
        require(
            type(x) is dict
            and set(x) == {"site", "facility"}
            and all(type(i) is str for i in x.values()),
            "expected site and facility only",
        )
        s, u = key(x)
        require((s, u) in opts, "ineligible site or facility")
        require(s not in sites, "duplicate site")
        require(s not in rules.get("banned", []), "site withdrawn")
        sites.add(s)
        total += opts[(s, u)][0]
    require(total <= rules["area_m2"], "area budget exceeded")
    pairs = set(map(key, plan))
    kept = len(pairs.intersection(map(key, rules.get("previous", []))))
    require(kept >= rules.get("min_keep", 0), "too few unchanged installations")
    return dict(items=len(plan), area_m2=float(total), kept=kept)


def model(folder, plan, step):
    opts = inventory(folder)
    lines = (folder / "network.inp").read_text().splitlines()
    selected = {k["site"]: k["facility"] for k in plan}
    records = []
    for site in read(folder / "impervious_m2.json"):
        if site in selected:
            name = selected[site]
            area, share = opts[(site, name)]
            records.append(f"{site} {name} 1 {area} {math.sqrt(area):.1f} 0 {share} 0 * * 0")
    check(len(records) == len(plan), "inconsistent generated plan")
    i = lines.index("[LID_USAGE]") + 3
    lines[i:i] = records
    text = "\n".join(lines) + "\n"
    for prop, value in [("MAX_TRIALS", "40"), ("ROUTING_STEP", step)]:
        text, n = re.subn("^" + prop + " .*$", prop + " " + value, text, flags=re.M)
        check(n == 1, "missing routing option")
    return text


def parse(report):
    check("ERROR " not in report and "Total elapsed time" in report, "incomplete SWMM report")
    block = report.split("Outfall Loading Summary")[1].split("  System")[0]
    outlets = {}
    for s in block.splitlines():
        a = s.split()
        if a and a[0] in ("40003", "40004"):
            outlets[a[0]] = round(float(a[-1]) * 1000)
    check(len(outlets) == 2, "missing CSO outfall")

    def field(name):
        return round(1000 * float(next(s for s in report.splitlines() if name in s).split()[-1]))

    errors = [float(x) for x in re.findall(r"Continuity Error .*?([+-]?[0-9]+\.[0-9]+)", report)]
    check(len(errors) == 2, "missing mass balance")
    return dict(
        outlets=outlets,
        cso_m3=sum(outlets.values()),
        flood_m3=field("Flooding Loss"),
        stored_m3=field("Final Stored Volume"),
        errors_pct=errors,
        nonconverging_pct=float(re.search(r"Steps Not Converging\s+:\s*([\d.]+)", report)[1]),
        warnings=[s.strip() for s in report.splitlines() if "WARNING" in s],
    )


def simulate(folder, plan, work):
    result = {}
    for tag, step in [("standard", "0:00:01"), ("refined", "0.5")]:
        (work / f"{tag}.inp").write_text(model(folder, plan, step))
        # A child process owns all of SWMM's global solver state.
        proc = subprocess.run(
            [sys.executable, "-m", "edf.water", tag],
            cwd=work,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=240,
        )
        check(proc.returncode == 0, proc.stderr.decode(errors="replace")[-800:])
        result[tag] = parse((work / f"{tag}.rpt").read_text(errors="replace"))
    return result


if __name__ == "__main__":
    from swmm.toolkit import solver

    tag = sys.argv[1]
    check(
        tag in ("standard", "refined") and solver.swmm_version_info() == "5.2.4",
        "SWMM version or tag",
    )
    solver.swmm_run(tag + ".inp", tag + ".rpt", tag + ".out")
