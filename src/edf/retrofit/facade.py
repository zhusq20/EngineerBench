"""One budget for eight windows on a single documented floor plan."""

import math
import shutil
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

from ..batch import dwellings, solar

SAMPLING = ((3, 3072), (4, 6144))
PRODUCTS = {
    "none": None,
    **{
        f"{code}{cm}": dict(edge=edge, count=n, depth_cm=cm)
        for code, edge, n, sizes in (
            ("H", "top", 1, (35, 65, 95)),
            ("B", "top", 3, (15, 25, 35)),
            ("L", "left", 1, (40, 75)),
            ("R", "right", 1, (40, 75)),
        )
        for cm in sizes
    },
}


def floors(raw):
    groups, _ = dwellings.candidates(raw)
    for site, rows in sorted(groups.items()):
        by_plan = defaultdict(dict)
        for score, room in sorted(rows, key=lambda row: -row[0]):
            g, source = room["geometry"], room["source"]
            if g["axis_x"] < -0.35:
                continue
            key = tuple(round(v, 2) for v in g.values())
            by_plan[source["id"]].setdefault(key, room)
        if not by_plan:
            continue
        rooms = list(max(by_plan.values(), key=len).values())
        if len(rooms) < 8:
            continue
        rooms = sorted(rooms[:8], key=lambda r: r["source"]["area_id"])
        if len({r["source"]["window_wkt"] for r in rooms}) == 8:
            yield f"FL{site:05d}", rooms


def measure(room, name, folder, evidence=None):
    with TemporaryDirectory(dir=folder) as tmp:
        row = solar.simulate(room, PRODUCTS[name], Path(tmp), sampling=SAMPLING)
        if evidence is not None:
            shutil.copytree(tmp, evidence, ignore=shutil.ignore_patterns("*.oct"))
        return row


def panel_sweep(args):
    key, room, folder = args
    return key, {name: measure(room, name, folder) for name in PRODUCTS}


def daylight(row, base, minimum):
    """Both independent settings must clear or miss the floor by at least 0.5 pp."""
    margins = [200 * row[tag] - 2 * minimum * base[tag] for tag in ("regular", "fine")]
    denom = [base["regular"], base["fine"]]
    if all(v >= b for v, b in zip(margins, denom)):
        return True
    if all(v <= -b for v, b in zip(margins, denom)):
        return False
    return None


def ray_ok(row):
    return row["beam_error"] <= max(3, row["sun"] * 0.005)


def exposure(row):
    # Reserve one point-hour in each period for every disputed ray.
    return tuple(row[key] + row["beam_error"] for key in ("am", "pm"))


def product(room, code):
    p = PRODUCTS[code]
    if p is None:
        return dict(cost=0, area=0)
    g = room["geometry"]
    span = g["right"] - g["left"] if p["edge"] == "top" else g["head"] - g["sill"]
    area = round(span * p["count"] * p["depth_cm"] / 100, 5)
    return dict(cost=math.ceil(35 + 16 * p["count"] + 100 * area), area=area, **p)


def confirmation(args):
    """Independent, higher resolution check of every offered option."""
    tid, k, room, codes, folder = args
    data = {}
    for name in codes:
        with TemporaryDirectory(dir=folder) as tmp:
            data[name] = solar.simulate(
                room, PRODUCTS[name], Path(tmp), sampling=((4, 8192), (5, 12288))
            )
    return tid, k, data
