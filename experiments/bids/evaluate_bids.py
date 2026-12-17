"""Seal model finals, then independently replay and pair bids. Never execute answer code."""

import argparse
import csv
import hashlib
import json
import math
import statistics
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import bidding as b
import sample_bids as sample
from bidding import collect, w

from edf.core import check, digest, read, save

REPORT = b.ROOT / "reports/bids"


def freeze(tasks, root, path, *, allow_incidents=False, reconnect=None):
    import assess

    spec = read(root / "protocol.json")
    check(spec == dict(sample.config(tasks), client=spec["client"]), "protocol mismatch")
    rows = []
    for k in tasks:
        for model in sample.MODELS:
            folder = root / model / k
            previous = None
            if reconnect and (reconnect / model / k / "issued.json").exists():
                # Preserve the transport failure. Never retry an answer or even a tool call.
                check(
                    not (folder / "answer.json").exists()
                    and (folder / "calls.jsonl").stat().st_size == 0,
                    "cannot replace a started bid",
                )
                previous = dict(
                    issued=read(folder / "issued.json"),
                    incident=read(folder / "incident.json"),
                    calls_sha256=digest(folder / "calls.jsonl"),
                )
                folder = reconnect / model / k
            if (folder / "incident.json").exists():
                check(
                    allow_incidents and not (folder / "answer.json").exists(), "incomplete session"
                )
                r = dict(
                    read(folder / "issued.json"),
                    incident=read(folder / "incident.json"),
                    calls_sha256=digest(folder / "calls.jsonl"),
                )
                r["tools"] = [
                    json.loads(line)["tool"]
                    for line in (folder / "calls.jsonl").read_text().splitlines()
                ]
            else:
                r = read(folder / "answer.json")
            check(all(r[a] == x for a, x in read(folder / "issued.json").items()), "issue drift")
            check((r["id"], r["model"]) == (k, model), "wrong issue")
            if previous:
                r["previous_transport"] = previous
            events = assess.traces(folder, r)
            rows.append(
                dict(
                    r,
                    tools=[e["tool"] for e in events],
                    errors=sum("error" in e["result"] for e in events[: w.LIMIT]),
                    denied=max(0, len(events) - w.LIMIT),
                )
            )
    validate(tasks, rows, allow_incidents=allow_incidents)
    with path.open("x") as f:
        for row in rows:
            print(w.protocol.compact(row), file=f)


def validate(tasks, rows, *, allow_incidents=False):
    check(
        Counter((r["model"], r["id"]) for r in rows)
        == Counter((m, k) for m in sample.MODELS for k in tasks),
        "incomplete or duplicated panel",
    )
    check(len(set(r["session_sha256"] for r in rows)) == len(rows), "session reuse")
    for r in rows:
        t = tasks[r["id"]]
        check(r["prompt_sha256"] == collect.fingerprint(b.prompt(t)), "different objective")
        check(r["tools_sha256"] == collect.fingerprint(w.definitions(t, "physics")), "wrong tools")
        check(r["arm"] == "physics" and r["effort"] == sample.rt.EFFORT, "wrong condition")
        if "previous_transport" in r:
            previous = r["previous_transport"]
            issue = previous["issued"]
            check(
                previous["calls_sha256"] == hashlib.sha256(b"").hexdigest()
                and issue["session_sha256"] != r["session_sha256"]
                and issue["issued_utc"] < r["issued_utc"]
                and all(
                    issue[k] == r[k]
                    for k in ("id", "model", "arm", "effort", "prompt_sha256", "tools_sha256")
                )
                and previous["incident"]["kind"] in ("TimeoutError", "ProcessInterrupted"),
                "invalid transport recovery",
            )
        if "incident" in r:
            check(allow_incidents and "output" not in r and r["incident"]["kind"], "missing answer")
        else:
            check(
                r["turns"] == 1
                and (r["final_messages"] == 1 or (r["final_messages"] == 0 and r["output"] == "")),
                "multiple answers",
            )
        check(
            set(r["tools"]) <= {w.PY, w.SIM} and r["denied"] == max(0, len(r["tools"]) - w.LIMIT),
            "tool accounting",
        )


def grade(args):
    t, row, root = args
    root.mkdir(parents=True, exist_ok=False)
    if "incident" in row:
        save(root / "incident.json", row["incident"])
        r = dict(
            status="MISSING",
            reason=row["incident"]["kind"],
            bid=None,
            task_sha256=collect.fingerprint(t),
            submission_sha256=None,
        )
    else:
        path = root / "submission.json"
        path.write_text(row["output"])
        r = b.verify(t, path, root / "evidence")
    check(r["status"] != "INVALID", str(r.get("reason")))
    return dict(
        id=t["id"],
        domain=t["domain"],
        model=row["model"],
        status=r["status"],
        reason=r["reason"],
        cost=r.get("resources", {}).get("cost"),
        bid=r["bid"],
        budget=t["budget"],
        calls=row.get("calls", len(row.get("tools", []))),
        task_sha256=r["task_sha256"],
        submission_sha256=r["submission_sha256"],
    )


def head_to_head(a, c, tolerance=0):
    if "MISSING" in (a["status"], c["status"]):
        return "missing"
    result = b.compare(a, c)
    if result in ("win", "loss"):
        if a["bid"] is None or c["bid"] is None:
            return "only_pass_" + result
        if abs(a["bid"] - c["bid"]) * 100 < min(a["bid"], c["bid"]) * tolerance:
            return "tie"
        return "cheaper_" + result
    return result


def paired(pairs, tolerance=0):
    detail = Counter(head_to_head(a, c, tolerance) for a, c in pairs)
    wins = detail["only_pass_win"] + detail["cheaper_win"]
    losses = detail["only_pass_loss"] + detail["cheaper_loss"]
    n = wins + losses
    p = min(1, 2 * sum(math.comb(n, k) for k in range(min(wins, losses) + 1)) / 2**n)
    return dict(n=len(pairs), wins=wins, losses=losses, decided=n, details=dict(detail), sign_p=p)


def summarize(rows):
    excess = [r["excess_pct"] for r in rows if r["excess_pct"] is not None]
    return dict(
        n=len(rows),
        scored=sum(r["status"] in ("PASS", "FAIL") for r in rows),
        missing=sum(r["status"] == "MISSING" for r in rows),
        passed=sum(r["status"] == "PASS" for r in rows),
        unverified=sum(r["status"] == "UNVERIFIED" for r in rows),
        **(
            {}
            if not all(r["domain"] == "light" for r in rows)
            else dict(
                optimal=excess.count(0),
                within_1pct=sum(v <= 1 for v in excess),
                within_2pct=sum(v <= 2 for v in excess),
                within_5pct=sum(v <= 5 for v in excess),
                median_excess_pct_on_pass=statistics.median(excess) if excess else None,
            )
        ),
    )


def write_csv(path, rows):
    with path.open("x", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def replay(
    tasks, answers, controls, certificates, dest, jobs, *, allow_incidents=False, selected=None
):
    pilot = sample.panel(tasks) if selected is None else selected
    group = "pilot" if selected is None else "reserve"
    rows = list(map(json.loads, answers.read_text().splitlines()))
    validate(pilot, rows, allow_incidents=allow_incidents)
    fixed = list(map(json.loads, controls.read_text().splitlines()))
    light = [k for k, t in tasks.items() if t["domain"] == "light"]
    water = [k for k in tasks if k not in light]
    expected = [(name, k) for k in light for name in ("stock6", "custom7")]
    expected += [(name, k) for k in water for name in ("storage", "calibrated")]
    check(Counter((r["model"], r["id"]) for r in fixed) == Counter(expected), "control coverage")
    cert = read(certificates)
    check(set(cert) == set(light), "incomplete references")
    refs = [
        dict(id=k, model="reference", output=w.protocol.compact(cert[k]["design"]), calls=None)
        for k in light
    ]
    dest.mkdir(parents=True, exist_ok=False)
    with ProcessPoolExecutor(jobs) as pool:
        results = list(
            pool.map(
                grade,
                [(tasks[r["id"]], r, dest / r["model"] / r["id"]) for r in rows + fixed + refs],
            )
        )
    table = {}
    for r in results:
        k = r["id"]
        price = cert[k]["custom_min"] if k in light else None
        r["minimum"] = price
        r["excess_pct"] = None
        if price is not None and r["bid"] is not None:
            check(r["bid"] >= price, "bid below certified minimum")
            r["excess_pct"] = round(100 * (r["bid"] - price) / price, 6)
        if r["model"] == "reference":
            check(r["bid"] == price, "failed witness")
        table[r["model"], k] = r
    write_csv(dest / "projects.csv", results)
    a, c = sample.MODELS
    matchups = []
    for k, t in pilot.items():
        x, y = table[a, k], table[c, k]
        matchups.append(
            dict(
                id=k,
                domain=t["domain"],
                first_status=x["status"],
                second_status=y["status"],
                first_bid=x["bid"],
                second_bid=y["bid"],
                first_vs_second=head_to_head(x, y),
                min_light=x["minimum"],
                first_vs_second_1pct=head_to_head(x, y, 1),
                first_vs_second_2pct=head_to_head(x, y, 2),
            )
        )
    write_csv(dest / "paired.csv", matchups)
    stock = []
    for k in light:
        r = table["stock6", k]
        cost = cert[k]["stock_min"]
        check(r["bid"] is None or r["bid"] >= cost, "stock reference mismatch")
        stock.append(
            dict(
                r, excess_pct=None if r["bid"] is None else round(100 * (r["bid"] - cost) / cost, 6)
            )
        )
    summary = {"stock6_original_catalog": summarize(stock)}
    for name, ids in [
        (group, list(pilot)),
        (group + "_light", [k for k in pilot if k in light]),
        (group + "_water", [k for k in pilot if k in water]),
        ("light", light),
        ("water", water),
    ]:
        stats = {}
        methods = (
            [a, c, "control"]
            if name.startswith(group)
            else (["stock6", "custom7"] if name == "light" else ["storage", "calibrated"])
        )

        def get(m, k):
            return table[("custom7" if k in light else "calibrated") if m == "control" else m, k]

        for m in methods:
            stats[m] = summarize([get(m, k) for k in ids])
        if len(methods) > 1:
            for i, m in enumerate(methods):
                for other in methods[i + 1 :]:
                    pairs = [(get(m, k), get(other, k)) for k in ids]
                    stats[m + "_vs_" + other] = {str(p): paired(pairs, p) for p in (0, 1, 2, 5)}
        summary[name] = stats
    save(
        dest / "summary.json",
        dict(
            first=a,
            second=c,
            answers_sha256=digest(answers),
            controls_sha256=digest(controls),
            certificates_sha256=digest(certificates),
            tasks_sha256=collect.fingerprint(tasks),
            results=summary,
        ),
    )
    print(summary[group])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--allow-incidents",
        action="store_true",
        help="Report interrupted sessions as missing and exclude them from pairs",
    )
    ap.add_argument("--run", type=Path)
    ap.add_argument(
        "--reconnect", type=Path, help="Alternate transport after a zero-call interruption only"
    )
    ap.add_argument("--answers", type=Path, default=REPORT / "answers.jsonl")
    ap.add_argument("--controls", type=Path, default=REPORT / "controls.jsonl")
    ap.add_argument("--certificates", type=Path, default=REPORT / "certificates.json")
    ap.add_argument("--dest", type=Path, required=True)
    ap.add_argument("--jobs", type=int, default=8)
    args = ap.parse_args()
    tasks = b.catalog()
    if args.run:
        freeze(
            sample.panel(tasks),
            args.run,
            args.answers,
            allow_incidents=args.allow_incidents,
            reconnect=args.reconnect,
        )
    replay(
        tasks,
        args.answers,
        args.controls,
        args.certificates,
        args.dest,
        args.jobs,
        allow_incidents=args.allow_incidents,
    )
