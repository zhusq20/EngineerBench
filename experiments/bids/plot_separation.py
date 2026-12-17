"""Single-column figure of the sensitivity of the paired comparison to bid differences."""

import csv
from pathlib import Path

import matplotlib as mpl

mpl.use("Agg")
import matplotlib.pyplot as plt

REPORT = Path(__file__).resolve().parents[2] / "reports/bids"


def curve(path):
    with path.open() as f:
        rows = list(csv.DictReader(f))
    one_pass = 0
    gaps = []
    for r in rows:
        statuses = (r["first_status"], r["second_status"])
        if not set(statuses) <= {"PASS", "FAIL"}:
            raise ValueError("Figure requires all projects to be scorable")
        if statuses.count("PASS") == 1:
            one_pass += 1
        elif statuses.count("PASS") == 2:
            a, b = int(r["first_bid"]), int(r["second_bid"])
            if a != b:
                gaps.append(100 * abs(a - b) / min(a, b))
    x = sorted({0, 1, 2, 5, *(g for g in gaps if g < 5)})
    y = [100 * (one_pass + sum(g >= v for g in gaps)) / len(rows) for v in x]
    return len(rows), x, y


def plot(dest):
    mpl.rcParams.update({"font.size": 8, "axes.labelsize": 9, "pdf.fonttype": 42})
    fig, ax = plt.subplots(figsize=(3.38, 2.44), layout="constrained")
    for panel, folder, color, style, marker in [
        ("Pilot", REPORT, "#a34d13", "--", "s"),
        ("Follow-up", dest, "#006987", "-", "o"),
    ]:
        n, x, y = curve(folder / "paired.csv")
        indices = [x.index(v) for v in (0, 1, 2, 5)]
        ax.step(
            x,
            y,
            where="pre",
            color=color,
            linestyle=style,
            linewidth=1.55,
            marker=marker,
            markevery=indices,
            markersize=4,
            label=f"{panel} ({n} sites)",
        )
    ax.set(
        xticks=range(6),
        yticks=range(0, 101, 20),
        xlim=(-0.09, 5.09),
        ylim=(-3, 103),
        xlabel="Minimum price gap (%)",
        ylabel="Projects with a winner (%)",
    )
    ax.spines[["top", "right"]].set_visible(False)
    ax.set_axisbelow(True)
    ax.grid(axis="y", color="#d8dfe4", linewidth=0.55)
    ax.tick_params(length=2.5, pad=3)
    ax.legend(
        loc="lower center",
        bbox_to_anchor=(0.5, 1),
        ncols=2,
        frameon=False,
        handlelength=1.8,
        columnspacing=1,
        handletextpad=0.5,
        borderaxespad=0.12,
    )
    for ext in ("png", "pdf"):
        fig.savefig(dest / f"separation.{ext}", dpi=275)
    plt.close(fig)


if __name__ == "__main__":
    plot(REPORT / "reserve21")
