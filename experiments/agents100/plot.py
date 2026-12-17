"""Render the two comparisons from the published summaries. Matplotlib is optional."""

import argparse
import json
from pathlib import Path

import matplotlib as mpl

mpl.use("Agg")
from matplotlib import pyplot as plt


def draw(ax, names, series, colors, label):
    ax.set_xlim(0, 100)
    y = list(range(len(names)))
    base = [0] * len(names)
    for (key, vals), color in zip(series.items(), colors, strict=True):
        ax.barh(y, vals, height=0.68, left=base, color=color, label=key, edgecolor="white", lw=0.6)
        base = [a + b for a, b in zip(base, vals)]
    if set(base) != {100}:
        raise ValueError("expected a partition of 100 projects")
    ax.set_ylim(len(y) - 0.48, -0.52)
    ax.set_yticks(y, names)
    ax.set_xticks(range(0, 101, 10))
    ax.tick_params(axis="y", length=0, pad=6)
    ax.tick_params(axis="x", length=2.5, pad=3, color="#7b8a9b")
    ax.set_xlabel(label, labelpad=4)
    ax.spines[["left", "top", "right"]].set_visible(False)
    ax.spines["bottom"].set_color("#a1acb8")
    ax.legend(
        frameon=False,
        loc="lower left",
        bbox_to_anchor=(0, 1.02, 1, 0.2),
        mode="expand",
        ncols=4,
        borderaxespad=0,
        handlelength=1.15,
        handletextpad=0.36,
        columnspacing=0.6,
        borderpad=0,
    )


def render(dest):
    main, control = [
        json.loads((p / "summary.json").read_text())["all"] for p in (dest, dest / "seeded")
    ]
    mpl.rcParams.update(
        {
            "pdf.fonttype": 42,
            "font.family": "DejaVu Sans",
            "font.size": 9.2,
            "axes.labelsize": 10,
            "legend.fontsize": 8.9,
            "text.color": "#162b3d",
            "axes.labelcolor": "#162b3d",
            "xtick.color": "#39546a",
            "ytick.color": "#162b3d",
        }
    )
    fig, (top, lower) = plt.subplots(
        2,
        1,
        figsize=(7.05, 3.72),
        gridspec_kw={
            "height_ratios": [3, 2],
            "hspace": 1.06,
            "bottom": 0.145,
            "top": 0.90,
            "left": 0.193,
            "right": 0.975,
        },
    )
    rows = [main[a]["rounds"][-1] for a in ("direct", "code", "sim")]
    draw(
        top,
        ["Direct", "Python", "Python + sim."],
        {
            "Legal retrofit": [r["active_legal"] for r in rows],
            "No work": [r["no_work"] for r in rows],
            "Over limit": [r["status"].get("BUDGET", 0) for r in rows],
            "Output error": [r["status"].get("ERROR", 0) for r in rows],
        },
        ["#235888", "#a7c5da", "#e2ac54", "#99445a"],
        "Final submissions (projects)",
    )
    paired = [e["sim_vs_code"] for e in (main, control)]
    draw(
        lower,
        ["Model draft", "Given draft"],
        {
            "Closer": [r["improved"] for r in paired],
            "Tied": [r["tied"] for r in paired],
            "Farther": [r["worse"] for r in paired],
            "Unpaired": [100 - r["common_gap_n"] for r in paired],
        },
        ["#11766c", "#c3d3db", "#bf582f", "#e8e7e4"],
        "Distance to targets with simulation vs. Python alone (projects)",
    )
    for ext in ("pdf", "png"):
        fig.savefig(
            dest / ("outcomes." + ext),
            dpi=220,
            metadata={"CreationDate": None} if ext == "pdf" else {},
        )
    plt.close(fig)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dest", type=Path, default=Path("reports/agents100"))
    render(ap.parse_args().dest)
