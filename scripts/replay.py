"""Run each control and two extra proposals through the production verification path."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from edf.core import check, digest, read, save
from edf.factory import DOMAINS, verify

ROOT = Path(__file__).resolve().parents[1]


def cases():
    # Schedule the two expensive HDR renders early.
    for tid in ("D2", "R1", "D1", "R2", "D3", "R3"):
        for name, expected in [("witness", "PASS"), ("counterexample", "FAIL")]:
            yield tid, name, ROOT / "build/private" / tid / (name + ".json"), expected
    yield "R1", "extra", ROOT / "examples/rain.json", "PASS"
    yield "D1", "extra", ROOT / "examples/shade.json", "PASS"


def replay(case):
    tid, kind, path, expected = case
    domain = next(k for k, v in DOMAINS.items() if tid in v)
    controls = read(ROOT / "build/private" / (domain + ".json"))
    design = read(path)
    same = [v for v in controls.values() if v["design"] == design]
    check(len(same) == (0 if kind == "extra" else 1), "unexpected match with generated controls")
    r, out = verify(ROOT, tid, path)
    measured = r.get("measurements", {})
    match = None
    if same:
        ref = same[0]["measurements"]
        # D1 and D3 do not request the glare simulation.
        keys = set(ref)
        if tid != "D2":
            keys.discard("dgp")
        match = measured == {k: ref[k] for k in keys}
    valid = bool(measured and r.get("artifacts") and r["status"] == expected and match is not False)
    if domain == "water":
        summary = {k: val["cso_m3"] for k, val in measured.items()}
    else:
        summary = {k: (v["hours_300"] if isinstance(v, dict) else v) for k, v in measured.items()}
    print(
        tid, kind, r["status"], summary, r.get("reason", ""), "OK" if valid else "ERROR", flush=True
    )
    return dict(
        id=tid,
        case=kind,
        expected=expected,
        status=r["status"],
        ok=valid,
        matches_control=match,
        seconds=r.get("seconds"),
        metrics=summary,
        task_sha256=r.get("task_sha256"),
        design_sha256=digest(path),
        receipt=str((out / "receipt.json").relative_to(ROOT)),
        receipt_sha256=digest(out / "receipt.json"),
    )


def write_summary(report):
    rows = report["runs"]
    n = sum(r["ok"] for r in rows)
    header = [
        "# 物理复算记录",
        "",
        f"本次 {len(rows)} 次独立复算中，{n} 次符合预期。生成时间为 {report['time']}。",
        "每道题都用两个合法方案重跑。正例应达标，反例应未达标。还要求每项测量结果与出题对照一致。两份额外方案未参与出题。",
        "",
        "雨洪列给出 1 s 和 0.5 s 两档的合流溢流量。采光列给出两档采样达到 300 lx 的桌面点时。直晒列取 0.25 阈值。仅 D2 测量指定视点的眩光。本地回执路径见 [replay.json](replay.json) 中的 `receipt` 字段。",
        "",
        "| 题号 | 提交 | 判定 | 符合预期 | 溢流量 (m³) | 采光 (点时) | 直晒 (点时) | DGP | 模拟用时 (s) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    names = {"witness": "正例", "counterexample": "反例", "extra": "额外方案"}
    for row in sorted(rows, key=lambda r: (r["id"][0] == "D", r["id"])):
        m = row["metrics"]
        cs = f"{m['standard']} / {m['refined']}" if "standard" in m else "—"
        lux = f"{m['ambient']} / {m['fine']}" if "ambient" in m else "—"
        sun = m["sun_hours"][1] if "sun_hours" in m else "—"
        ok = "是" if row["ok"] else "否"
        header.append(
            f"| {row['id']} | {names[row['case']]} | {row['status']} | {ok} | {cs} | {lux} | {sun} | {m.get('dgp', '—')} | {row['seconds']} |"
        )
    header.extend(
        [
            "",
            "完整摘要和 SHA-256 见 [replay.json](replay.json)。以上为软件验收测试，未运行答题模型。",
        ]
    )
    (ROOT / "reports/replay.md").write_text("\n".join(header) + "\n", encoding="utf8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, choices=range(1, 9), default=2)
    args = parser.parse_args()
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        runs = list(pool.map(replay, cases()))
    ok = all(r["ok"] for r in runs)
    save(
        ROOT / "reports/replay.json",
        dict(
            time=datetime.now(timezone.utc).isoformat(),
            ok=ok,
            units={
                "water": "CSO m3 (standard and refined)",
                "light": "desk-hours >=300 lx (ambient and fine); sun_hours at three thresholds; DGP if required",
            },
            runs=runs,
        ),
    )
    write_summary(read(ROOT / "reports/replay.json"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
