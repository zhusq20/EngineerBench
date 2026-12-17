"""Frozen public catalog, standalone task bundles and simulation receipts."""

import csv
import json
import re
import shutil
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from uuid import uuid4

from ..batch import solar, sources
from ..core import Rejected, check, digest, read, save, submission
from . import judge, storm

CATALOG = Path("benchmarks/retrofit100")
PROJECT = re.compile(r"FL[0-9]{5}|DR[A-Z]+")


def signature():
    package = Path(__file__).parent
    files = [
        "facade.py",
        "storm.py",
        "judge.py",
        "release.py",
        "light.md",
        "water.md",
        "../batch/solar.py",
        "../batch/drainage.py",
        "../batch/sources.py",
        "../light.py",
        "../sky.rad",
        "../core.py",
    ]
    return dict(
        files={k: digest(package / k) for k in files},
        versions={
            k: version(k) for k in ("numpy", "pyradiance", "swmm-toolkit", "shapely", "pyarrow")
        },
    )


def publish(dest, records):
    check(len(records) == len({t["id"] for t, _ in records}) == 100, "incomplete release")
    folder = dest / CATALOG
    folder.mkdir(parents=True, exist_ok=True)
    reports = dest / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    catalog = folder / "tasks.jsonl"
    with (
        catalog.open("w", encoding="utf8") as f,
        (reports / "retrofit100.csv").open("w", newline="") as g,
    ):
        writer = csv.DictWriter(g, fieldnames=list(records[0][1]["stats"]), lineterminator="\n")
        writer.writeheader()
        for t, r in records:
            check(t["id"] == r["stats"]["id"], "mismatched audit row")
            print(json.dumps(t, separators=(",", ":"), allow_nan=False, ensure_ascii=False), file=f)
            writer.writerow(r["stats"])
    save(dest / "build/retrofit100/audit.json", {t["id"]: r for t, r in records})
    save(
        folder / "manifest.json",
        dict(
            count=100,
            catalog_sha256=digest(catalog),
            signature=signature(),
            sources={
                k: dict(url=u, sha256=h)
                for a in sources.ASSETS.values()
                for k, (u, h) in a.items()
                if k != "Tuindorp.inp"
            },
        ),
    )


def inspect(root, tid):
    check(PROJECT.fullmatch(tid), "bad project id")
    folder = root / CATALOG
    seal = read(folder / "manifest.json")
    check(seal["signature"] == signature(), "retrofit engine or dependencies changed")
    catalog = folder / "tasks.jsonl"
    check(digest(catalog) == seal["catalog_sha256"], "changed project catalog")
    with catalog.open(encoding="utf8") as f:
        for row in map(json.loads, f):
            if row["id"] == tid:
                return row, seal
    raise ValueError("unknown retrofit project")


def prepare(root, folder):
    # Fresh installs only need the small weather archive, never private certificates.
    raw = root / "data/batch/raw"
    url, sha = sources.ASSETS["light"]["zh.zip"]
    if not (raw / "zh.zip").exists():
        raw = folder
        with urlopen(url, timeout=120) as response, (folder / "zh.zip").open("wb") as out:
            shutil.copyfileobj(response, out)
    check(digest(raw / "zh.zip") == sha, "weather checksum")
    solar.setup(raw, folder)


def verify(root, tid, path):
    out = (
        root / "build/runs" / tid / uuid4().hex
        if PROJECT.fullmatch(tid)
        else root / "build/runs/invalid" / uuid4().hex
    )
    r = dict(id=tid)
    try:
        task, seal = inspect(root, tid)
        plan = submission(path)
        r.update(
            catalog_sha256=seal["catalog_sha256"],
            signature=seal["signature"],
            submission_sha256=digest(path),
        )
        judge.validate(task, plan)
        with TemporaryDirectory(prefix="edf100-verify-") as tmp:
            folder = Path(tmp)
            if task["domain"] == "light":
                prepare(root, folder)
            r.update(judge.evaluate(task, plan, folder, out))
            r["artifacts"] = {
                str(f.relative_to(out)): digest(f) for f in out.rglob("*") if f.is_file()
            }
    except Rejected as err:
        r.update(status="FAIL", reason=str(err), reward=0)
    except Exception as err:
        r.update(status="INVALID", reason=str(err), reward=None)
    save(out / "receipt.json", r)
    return r, out


def brief(t):
    cap = t["targets"]
    if t["domain"] == "light":
        source = t["rooms"]["W1"]["source"]
        lines = [
            f"# {t['id']} · 住宅楼层遮阳改造",
            f"楼栋 {source['building_id']} 的图纸 {source['plan_id']} 上有八间待评估的房间。"
            f"本期安装预算为 {t['budget']} 个成本单位。请决定在哪些窗户安装挑檐、三排水平板或侧翼，哪些窗户维持原状。",
            f"这八间房全年上午（08–13 时）直晒合计最多 {cap['am']:,} 测点小时，下午（13–18 时）最多 {cap['pm']:,} 测点小时。"
            "两项均含射线校核余量。每间房还要单独达到下表的采光保留率。",
            "| 窗 | 用途 | 原上午直晒 | 原下午直晒 | 采光保留率下限 | 可选产品（成本） |\n|---|---|---:|---:|---:|---|",
        ]
        for k, menu in t["options"].items():
            b = t["baseline"][k]
            opt = "、".join(f"{c}({v['cost']})" for c, v in menu.items())
            lines[-1] += (
                f"\n| {k} | {t['rooms'][k]['source']['roomtype']} | {b['am']} | {b['pm']} | {t['retain_pct'][k]}% | {opt} |"
            )
    else:
        city = t["site"]["source"]["city"]
        base = t["baseline"]["0.5"]
        lines = [
            f"# {t['id']} · {city} 道路雨洪改造",
            f"为这段连续排水管道安排雨水花园和地下蓄渗设施。施工预算为 {t['budget']:,} 个成本单位，可用地共 {t['land_m2']:,} m²。"
            "每个位置最多建一处。两场雨使用同一份设计。",
            f"现状在 0.5 秒路由步长下，短时暴雨出口峰值为 {base['burst']['peak']} L/s，长雨总外排为 {base['wet']['volume']} m³。",
            f"短时暴雨的出口峰值不得超过 {cap['burst_peak_lps']} L/s，湿润初始条件下长雨的总外排不得超过 {cap['wet_volume_m3']} m³。"
            "两场雨均不得发生地面溢水或在计算结束时积存管网水量。",
            "| 位置 | 管长 (m) | 管径 (m) | 可选产品（面积 m² / 成本） |\n|---|---:|---:|---|",
        ]
        for k, menu in t["options"].items():
            e = t["site"]["pipes"][int(k[1:])]
            opt = "、".join(f"{c}({v['area']}/{v['cost']})" for c, v in menu.items())
            lines[-1] += f"\n| {k} | {e['length']} | {e['diameter']} | {opt} |"
    lines.append(
        "提交一个 JSON 对象，每个位置恰好一个产品代码，原状填 `none`。可从 blank.json 开始。"
        "完整约束及基准见 task.json，模拟步骤、假设和单位见 RULES.md。"
    )
    return "\n\n".join(lines) + "\n"


def export(root, tid, dest):
    task, seal = inspect(root, tid)
    check(not dest.exists() or not any(dest.iterdir()), "choose an empty export directory")
    dest.mkdir(parents=True, exist_ok=True)
    blank = dict.fromkeys(task["options"], "none")
    light = task["domain"] == "light"
    save(dest / "task.json", task)
    save(dest / "blank.json", blank)
    save(
        dest / "sources.json",
        {k: v for k, v in seal["sources"].items() if (k != "canada.zip") == light},
    )
    (dest / "TASK.md").write_text(brief(task), encoding="utf8")
    shutil.copyfile(Path(__file__).with_name(task["domain"] + ".md"), dest / "RULES.md")
    if light:
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            prepare(root, work)
            for k in ("sky.rad", "weather.epw", "weather.wea", "suns.rad"):
                shutil.copyfile(work / "prep" / k, dest / k)
        for k, room in task["rooms"].items():
            scene, pts, rot = solar.room(room["geometry"], None)
            (dest / f"{k}.rad").write_text(scene)
            solar.np.savetxt(dest / f"{k}.xyz", pts @ rot, fmt="%.8f")
    else:
        for event in storm.STORMS:
            (dest / f"{event}.inp").write_text(
                storm.network(task["site"], task["options"], blank, event, "1")
            )
    print(dest)
