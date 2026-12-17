"""Compare the two sealed panels without combining independent sites or replacing bids."""

import argparse
import csv
import statistics
from pathlib import Path

import evaluate_bids as ev

from edf.core import check, read


def summarize(folder, group):
    spec = read(folder / "protocol.json")
    summary = read(folder / "summary.json")
    first, second = spec["models"]
    check([summary["first"], summary["second"]] == [first, second], "model order")
    with (folder / "paired.csv").open() as f:
        rows = list(csv.DictReader(f))
    check([r["id"] for r in rows] == spec["ids"], "incomplete or reordered panel")
    for domain, suffix in (("all", ""), ("light", "_light"), ("water", "_water")):
        subset = [r for r in rows if domain == "all" or r["domain"] == domain]
        both = [r for r in subset if r["first_status"] == r["second_status"] == "PASS"]
        gaps = []
        for row in both:
            a, b = int(row["first_bid"]), int(row["second_bid"])
            gaps.append(100 * abs(a - b) / min(a, b))
        stats = summary["results"][group + suffix][first + "_vs_" + second]
        for tolerance in ("0", "1", "2", "5"):
            result = stats[tolerance]
            detail = result["details"]
            legal = sum(detail.get("only_pass_" + k, 0) for k in ("win", "loss"))
            priced = sum(g > 0 and g >= int(tolerance) for g in gaps)
            check(
                result["n"] == len(subset) and result["decided"] == legal + priced,
                "incorrect decision count",
            )
            yield dict(
                panel=group,
                domain=domain,
                minimum_price_gap_pct=tolerance,
                sites=len(subset),
                both_pass=len(both),
                median_gap_pct_both_pass=round(statistics.median(gaps), 6) if gaps else None,
                one_pass=legal,
                decided_by_price=priced,
                total_decided=result["decided"],
                first_wins=result["wins"],
                second_wins=result["losses"],
                price_ties=len(both) - priced,
                both_fail=detail.get("both_failed", 0),
                excluded=detail.get("excluded", 0) + detail.get("missing", 0),
                two_sided_sign_p=result["sign_p"] if result["decided"] else None,
            )


def compare(pilot, reserve):
    old, new = (read(f / "protocol.json") for f in (pilot, reserve))
    check(not set(old["ids"]).intersection(new["ids"]), "overlapping projects")
    for key in ("models", "effort", "calls", "seconds", "sources", "client"):
        check(old[key] == new[key], "protocol drift: " + key)
    return [*summarize(pilot, "pilot"), *summarize(reserve, "reserve")]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--reserve", type=Path, default=ev.REPORT / "reserve21")
    ap.add_argument("--dest", type=Path, required=True)
    args = ap.parse_args()
    ev.write_csv(args.dest, compare(ev.REPORT, args.reserve))
