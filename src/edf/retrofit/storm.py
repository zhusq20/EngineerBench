"""Budget-constrained garden and storage retrofits under two design storms."""

import math
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from swmm.toolkit import solver

from ..batch import drainage, pipes
from ..core import check

# Five-minute intensity in mm/h; percent initial LID saturation.
STORMS = {
    "burst": ([10, 20, 35, 50, 75, 60, 40, 30, 20, 10, 5, 5], 0),
    "wet": (
        [
            10,
            12,
            14,
            16,
            18,
            25,
            28,
            30,
            32,
            28,
            24,
            20,
            18,
            20,
            22,
            26,
            24,
            22,
            20,
            18,
            14,
            12,
            10,
            7,
        ],
        45,
    ),
}
CELL = """Cell IT
Cell SURFACE 30 0 0.1 0.1 5
Cell STORAGE 1200 5 7 0 NO
Cell DRAIN 0 0.5 0 0 0 0
"""
STEPS = ("1", "0.5", "0.25", "0.125")


def streets(raw):
    for site in pipes.extract(raw)[0]:
        if len(site["pipes"]) >= 8:
            yield "DR" + site["id"][2:], site


def options(site):
    result = {}
    for i, e in enumerate(site["pipes"]):
        # Longer bunds on steep reaches require more terracing. Design assumptions only.
        grade = (e["up"] - e["down"]) / e["length"]
        choices = {"none": dict(cost=0, area=0)}
        for kind, widths, price, fixed in (
            ("Garden", (0.8, 1.25, 1.8), 100, 1900),
            ("Cell", (0.4, 0.65, 0.9), 224, 3300),
        ):
            for size, width in enumerate(widths, 1):
                area = round(width * e["length"])
                factor = 1 + min(0.8, grade * (16 if kind == "Garden" else 4))
                choices[kind[0] + str(size)] = dict(
                    area=area, kind=kind, cost=math.ceil(fixed + area * price * factor)
                )
        result[f"S{i}"] = choices
    return result


def network(site, choices, plan, event, step):
    text = drainage.model(dict(site, plots={}), [], step, None)
    rates, saturation = STORMS[event]
    storm = "".join(f"Storm {i // 12}:{i % 12 * 5:02d} {v}\n" for i, v in enumerate(rates + [0]))
    text = re.sub(
        r"\[TIMESERIES\].*?\[SUBCATCHMENTS\]",
        "[TIMESERIES]\n" + storm + "[SUBCATCHMENTS]",
        text,
        flags=re.S,
    )
    text = text.replace("03:00:00", "05:00:00").replace("00:00:30", "00:00:15")
    text = text.replace("MAX_TRIALS 50", "MAX_TRIALS 100\nHEAD_TOLERANCE 0.0015")
    text = text.replace("[LID_USAGE]", CELL + "[LID_USAGE]")
    for key, code in sorted(plan.items()):
        if code != "none":
            opt = choices[key][code]
            a = opt["area"]
            text += f"{key} {opt['kind']} 1 {a} {math.sqrt(a):.1f} {saturation} 90 0 * * 0\n"
    return text


def run(text, w, stem):
    check(solver.swmm_version_info() == "5.2.4", "incorrect SWMM version")
    inp, rpt, out = [w / (stem + suffix) for suffix in (".inp", ".rpt", ".out")]
    inp.write_text(text)
    # Each process owns SWMM's global state. Do not call from multiple threads.
    try:
        solver.swmm_open(str(inp), str(rpt), str(out))
        solver.swmm_start(1)
        while solver.swmm_step() > 0:
            pass
        solver.swmm_end()
        solver.swmm_report()
    finally:
        solver.swmm_close()
    return drainage.parse(rpt.read_text(errors="replace"), False)


def simulate(site, choices, plan, step, folder=None, evidence=None):
    with TemporaryDirectory(dir=folder) as tmp:
        row = {
            event: run(network(site, choices, plan, event, step), Path(tmp), event)
            for event in STORMS
        }
        if evidence is not None:
            shutil.copytree(tmp, evidence, ignore=shutil.ignore_patterns("*.out"))
        return row


def single_sweep(pair):
    tid, site = pair
    choices = options(site)
    blank = dict.fromkeys(choices, "none")
    base = {step: simulate(site, choices, blank, step) for step in STEPS[:2]}
    single = {
        k: {c: simulate(site, choices, blank | {k: c}, STEPS[0]) for c in row if c != "none"}
        for k, row in choices.items()
    }
    return tid, site, base, single


def sound(result):
    return all(
        not e["warnings"] and e["nonconverging"] <= 1 and max(map(abs, e["errors"])) <= 1
        for e in result.values()
    )


def performance(row):
    return row["burst"]["peak"], row["wet"]["volume"]


def safe(row):
    return all(e["flood"] == 0 and e["storage"] == 0 for e in row.values())
