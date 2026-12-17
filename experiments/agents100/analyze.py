"""Compute per-project outcomes from proposals and unchanged physical receipts."""

import argparse
import csv
import json
import math
import statistics as st
from collections import Counter
from pathlib import Path

from protocol import ROUNDS, inspect_plan, messages, source
from run import HERE, fingerprint

from edf.core import check, digest, read, save
from edf.retrofit import baselines, facade, judge, release, storm

ARMS = ("direct", "code", "sim")


def grade(task, r):
    if not r["static"]["legal"]:
        return "ERROR" if "error" in r["static"] else "BUDGET", None, {}
    status = r["physical"]["status"]
    if status not in ("PASS", "FAIL"):
        return status, None, {}
    t = task["targets"]
    m = r["physical"]["metrics"]
    if task["domain"] == "light":
        am, pm = map(sum, zip(*(facade.exposure(row) for row in m.values())))
        ratios = [
            min(row[tag] / task["baseline"][k][tag] for tag in ("regular", "fine"))
            / ((task["retain_pct"][k] + 0.5) / 100)
            for k, row in m.items()
        ]
        gaps = {
            "morning": am / t["am"] - 1,
            "afternoon": pm / t["pm"] - 1,
            "daylight": 1 - min(ratios),
        }
        violation = judge.optical(task, m)
        counts = dict(am=am, pm=pm, failed_rooms=sum(x.endswith("daylight") for x in violation))
    else:
        rows = list(m.values())[-2:]
        violation = judge.hydraulic(task, rows)
        check(violation is not None, "inconclusive routing")
        peak, volume = map(max, zip(*(storm.performance(x) for x in rows)))
        counts = dict(peak=peak, volume=volume)
        gaps = {"peak": peak / t["burst_peak_lps"] - 1, "volume": volume / t["wet_volume_m3"] - 1}
        if not all(storm.safe(row) for row in rows):
            return status, None, counts
    check((status == "PASS") == (not violation), "receipt inconsistent")
    gap = round(100 * max(0, *gaps.values()), 6)
    check((status == "PASS") == (gap == 0), "gap inconsistent")
    return status, gap, counts


def get(root, run):
    config = read(run / "protocol.json")
    seed = config.get("initial") == "area_per_cost"
    for name, sha in config["sources"].items():
        check(digest(HERE / name) == sha, "protocol drift: " + name)
    catalog = root / release.CATALOG / "tasks.jsonl"
    check(config["catalog_sha256"] == digest(catalog), "catalog changed")
    data = {}
    for t in map(json.loads, catalog.read_text().splitlines()):
        tid = t["id"]
        if tid not in config["ids"]:
            continue
        streams = {}
        for arm in ("code", "sim") if seed else ARMS:
            history = []
            for i in range(1, 2 if arm == "direct" else ROUNDS + 1):
                label = ("seed" if seed else "shared") if arm != "direct" and i == 1 else arm
                r = read(run / tid / f"{label}-{i}.json")
                check((tid, label, i) == (r["id"], r["arm"], r["round"]), "incorrect record")
                check(source(r["output"]) == r["source"], "code extraction drift")
                if label == "seed":
                    check(
                        r["plan"] == baselines.greedy(t, lambda k, c, p: p["area"] / p["cost"]),
                        "wrong initial proposal",
                    )
                else:
                    check(
                        r["prompt_sha256"] == fingerprint(messages(t, label, history)),
                        "history drift",
                    )
                if r["plan"] is not None:
                    check(inspect_plan(t, r["plan"], None) == r["static"], "static verdict drift")
                if r["static"]["legal"]:
                    check(r["physical"]["design"] == r["plan"], "design drift")
                    check(r["feedback"]["status"] == r["physical"]["status"], "status drift")
                    if "reused" in r:
                        earlier = history[r["reused"] - 1]
                        check(earlier["physical"] == r["physical"], "cache drift")
                    check(
                        judge.validate(t, r["plan"]) == r["physical"]["resources"],
                        "resource mismatch",
                    )
                status, gap, metrics = grade(t, r)
                history.append(dict(r, status=status, gap=gap, metrics=metrics))
            streams[arm] = history
        check(streams["sim"][0] == streams["code"][0], "unpaired draft")
        data[tid] = (t, streams)
    return data


def metrics(rows):
    counts = Counter(r["status"] for r in rows)
    v = [r["gap"] for r in rows if r["gap"] is not None]
    return dict(
        n=len(rows),
        legal=sum(r["static"]["legal"] for r in rows),
        status=dict(counts),
        no_work=sum(r["static"].get("cost") == 0 for r in rows),
        active_legal=sum(r["static"]["legal"] and r["static"]["cost"] > 0 for r in rows),
        repeated=sum("reused" in r for r in rows),
        passed=counts["PASS"],
        scored_gaps=len(v),
        mean_gap=st.mean(v) if v else None,
        median_gap=st.median(v) if v else None,
        truncated=sum(r["finish"] == "length" for r in rows),
    )


def compare(rows):
    both = sum(a["status"] == b["status"] == "PASS" for a, b in rows)
    win = sum(a["status"] == "PASS" and b["status"] != "PASS" for a, b in rows)
    loss = sum(a["status"] != "PASS" and b["status"] == "PASS" for a, b in rows)
    legal = [(a["gap"], b["gap"]) for a, b in rows if a["gap"] is not None and b["gap"] is not None]
    improved = sum(a < b for a, b in legal)
    worse = sum(a > b for a, b in legal)

    def exact(a, b):
        n = a + b
        return min(1, 2 * sum(math.comb(n, i) for i in range(min(a, b) + 1)) / 2**n)

    return dict(
        both_pass=both,
        first_only=win,
        second_only=loss,
        neither=len(rows) - both - win - loss,
        mcnemar_p=exact(win, loss) if win + loss else None,
        first_legal_only=sum(a["static"]["legal"] and not b["static"]["legal"] for a, b in rows),
        second_legal_only=sum(b["static"]["legal"] and not a["static"]["legal"] for a, b in rows),
        identical_legal=sum(a["static"]["legal"] and a["plan"] == b["plan"] for a, b in rows),
        common_gap_n=len(legal),
        improved=improved,
        tied=len(legal) - improved - worse,
        worse=worse,
        sign_p=exact(improved, worse) if improved + worse else None,
        mean_first=st.mean(a for a, b in legal) if legal else None,
        mean_second=st.mean(b for a, b in legal) if legal else None,
        median_change=st.median(a - b for a, b in legal) if legal else None,
    )


def transitions(histories):
    """Count each opportunity immediately following a known failed design."""
    pairs = [(a, b) for h in histories for a, b in zip(h, h[1:]) if a["status"] == "FAIL"]
    return dict(
        n=len(pairs),
        same=sum(a["plan"] == b["plan"] for a, b in pairs),
        invalid=sum(not b["static"]["legal"] for a, b in pairs),
        other_valid=sum(b["static"]["legal"] and b["plan"] != a["plan"] for a, b in pairs),
        # Repeated turns within a project are dependent, so use only counts here.
        **{
            k: v
            for k, v in compare([(b, a) for a, b in pairs]).items()
            if k in ("improved", "worse", "tied")
        },
    )


def progress(histories):
    eligible = [h for h in histories if h[0]["gap"] is not None]
    improved = [
        h for h in eligible if any(r["gap"] is not None and r["gap"] < h[0]["gap"] for r in h[1:])
    ]
    kept = [h for h in improved if h[-1]["gap"] is not None and h[-1]["gap"] < h[0]["gap"]]
    return dict(
        scored_drafts=len(eligible),
        ever_beats_draft=len(improved),
        final_beats_draft=len(kept),
        final_matches_best_improvement=sum(
            h[-1]["gap"] == min(r["gap"] for r in h if r["gap"] is not None) for h in kept
        ),
        improved_then_invalid=sum(not h[-1]["static"]["legal"] for h in improved),
        improved_then_lost=sum(
            h[-1]["gap"] is not None and h[-1]["gap"] >= h[0]["gap"] for h in improved
        ),
        final_same_as_legal_draft=sum(h[-1]["plan"] == h[0]["plan"] for h in eligible),
    )


def summary(streams):
    results = {}
    for arm in streams[0]:
        histories = [s[arm] for s in streams]
        gained = [j for j, h in enumerate(histories) if any(r["status"] == "PASS" for r in h)]
        rounds = [metrics(rs) for rs in zip(*histories)]
        totals = [r for h in histories for r in h]
        results[arm] = dict(
            rounds=rounds,
            ever=len(gained),
            lost=len(gained) - rounds[-1]["passed"],
            trials=len(totals),
            prompts=sum(r["usage"]["prompt_tokens"] for r in totals),
            generated=sum(r["usage"]["completion_tokens"] for r in totals),
            legal_calls=sum(r["static"]["legal"] for r in totals),
            fresh_calls=sum(r["static"]["legal"] and "reused" not in r for r in totals),
            changed=sum(h[-1]["plan"] != h[0]["plan"] for h in histories),
            legal_before_last=sum(any(r["static"]["legal"] for r in h[:-1]) for h in histories),
            distinct_valid_counts=dict(
                Counter(
                    sum(r["static"]["legal"] and "reused" not in r for r in h) for h in histories
                )
            ),
            after_failure=transitions(histories),
            progress=progress(histories) if arm != "direct" else None,
        )

    def select(s, k):
        return s["code"][0] if k == "draft" else s[k][-1]

    for a, b in [
        ("sim", "code"),
        ("sim", "draft"),
        ("code", "draft"),
        ("draft", "direct"),
        ("code", "direct"),
        ("sim", "direct"),
    ]:
        if b == "direct" and b not in streams[0]:
            continue
        results[a + "_vs_" + b] = compare([(select(s, a), select(s, b)) for s in streams])
    for cohort, keep in [
        ("common_draft_and_finals", lambda s: True),
        (
            "active_draft_and_finals",
            lambda s: all(
                r["static"].get("cost", 0) > 0 for r in (s["code"][0], s["code"][-1], s["sim"][-1])
            ),
        ),
    ]:
        matched = [
            s
            for s in streams
            if all(r["gap"] is not None for r in (s["code"][0], s["code"][-1], s["sim"][-1]))
            and keep(s)
        ]
        results[cohort] = {"n": len(matched)}
        for a, b in [("sim", "code"), ("sim", "draft"), ("code", "draft")]:
            results[cohort][a + "_vs_" + b] = compare(
                [(select(s, a), select(s, b)) for s in matched]
            )
    complete = [
        s for s in streams if all(r["gap"] is not None for arm in ("code", "sim") for r in s[arm])
    ]
    results["all_rounds_legal"] = {
        arm: [metrics(rs) for rs in zip(*(s[arm] for s in complete))] for arm in ("code", "sim")
    }
    return results


def write_csv(path, rows):
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="", encoding="utf8") as f:
        writer = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def report(root, run, dest):
    data = get(root, run)
    check(len(data) == 100, "partial evaluation")
    results = {}
    for domain in ("all", "water", "light"):
        results[domain] = summary(
            [s for t, s in data.values() if domain == "all" or t["domain"] == domain]
        )
    dest.mkdir(parents=True, exist_ok=True)
    trials = []
    projects = []
    for tid, (t, streams) in data.items():
        one = dict(id=tid, domain=t["domain"])
        for arm, h in streams.items():
            for r in h:
                if arm == "sim" and r["round"] == 1:
                    continue
                trials.append(
                    dict(
                        id=tid,
                        domain=t["domain"],
                        arm=r["arm"],
                        round=r["round"],
                        status=r["status"],
                        gap_pct=r["gap"],
                        **r["metrics"],
                        cost=r["static"].get("cost"),
                        budget=t["budget"],
                        area_m2=r["static"].get("area"),
                        land_m2=t.get("land_m2"),
                        reason=r["feedback"]["reason"]
                        if r["feedback"]
                        else r["static"].get("error", "over budget or land"),
                        finish=r["finish"],
                        reused=r.get("reused"),
                        **{k: r["usage"][k] for k in ("prompt_tokens", "completion_tokens")},
                        design=json.dumps(r["plan"], separators=(",", ":")),
                    )
                )
            one[arm + "_final"] = h[-1]["status"]
            one[arm + "_gap_pct"] = h[-1]["gap"]
            if arm != "direct":
                one[arm + "_first_pass"] = next(
                    (r["round"] for r in h if r["status"] == "PASS"), None
                )
                one[arm + "_trajectory"] = " / ".join(r["status"] for r in h)
        one.update(draft=streams["sim"][0]["status"], draft_gap_pct=streams["sim"][0]["gap"])
        projects.append(one)
    check(len(trials) == (1000 if "direct_final" in projects[0] else 900), "call count")
    results["accounting"] = dict(
        decisions=len(trials),
        model_calls=sum(x["finish"] != "given" for x in trials),
        prompt_tokens=sum(x["prompt_tokens"] for x in trials),
        completion_tokens=sum(x["completion_tokens"] for x in trials),
        truncated=sum(x["finish"] == "length" for x in trials),
        status=dict(Counter(x["status"] for x in trials)),
        fresh_calls=sum(
            x["status"] in ("PASS", "FAIL", "UNVERIFIED") and x["reused"] is None for x in trials
        ),
        reused=sum(x["reused"] is not None for x in trials),
    )
    save(dest / "summary.json", results)
    write_csv(dest / "trials.csv", trials)
    write_csv(dest / "projects.csv", projects)
    return results


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=Path.cwd())
    ap.add_argument("--run", type=Path, required=True)
    ap.add_argument("--dest", type=Path, required=True)
    args = ap.parse_args()
    results = report(args.root, args.run, args.dest)
    for d, r in results.items():
        if d == "accounting":
            print(d, r)
            continue
        print(d, [r[a]["rounds"][-1]["passed"] for a in ARMS if a in r], r["sim_vs_code"])
