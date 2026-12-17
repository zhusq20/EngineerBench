"""Generate intervention lists, feasible alternatives and negative controls."""

from . import water
from .core import read


def water_plans(folder):
    ranking = read(folder / "impervious_m2.json")
    opts = water.inventory(folder)
    kind = "Bio_retention_system"
    order = sorted((s for s in ranking if (s, kind) in opts), key=lambda s: (-ranking[s], s))
    keep = order[6:24]
    selection = {
        "base": [],
        "design": order[:24],
        "draft": keep + order[125:131],
        "change": keep + order[24:30],
        "remaining": keep,
    }
    return {
        k: ([{"site": s, "facility": kind} for s in sites], False) for k, sites in selection.items()
    }


def light_plans():
    def bank(face, n, d, glare=False):
        return dict(bank=face, n=n, depth_cm=d), glare

    return {
        "base": (None, False),
        "top": bank("front", 1, 150, True),
        "side": bank("side", 4, 50, True),
        "short": bank("side", 4, 35),
        "split": bank("side", 5, 40),
    }
