"""Annual daylight coefficients and an independent beam visibility test for scaled rooms."""

import math
import os
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path
from zipfile import ZipFile

import numpy as np

from ..core import check, require
from ..light import matrix


def rad(w, args, stdin=None):
    import pyradiance

    p = Path(pyradiance.__path__[0])
    env = dict(
        os.environ, PATH=str(p / "bin") + os.pathsep + os.environ["PATH"], RAYPATH=".:../lib"
    )
    result = subprocess.run(args, cwd=w, env=env, input=stdin, capture_output=True, timeout=45)
    check(result.returncode == 0 and result.stdout, f"{args[0]}: {result.stderr[-400:]}")
    return result.stdout


def setup(raw, work):
    import pyradiance

    (work / "prep").mkdir(parents=True, exist_ok=True)
    w = work / "prep"
    shutil.copytree(Path(pyradiance.__path__[0]) / "lib", work / "lib", dirs_exist_ok=True)
    with ZipFile(raw / "zh.zip") as z:
        (name,) = [n for n in z.namelist() if n.lower().endswith(".epw")]
        (w / "weather.epw").write_bytes(z.read(name))
    # epw2wea writes a file rather than stdout.
    subprocess.run(
        [str(Path(pyradiance.__path__[0]) / "bin/epw2wea"), "weather.epw", "weather.wea"],
        cwd=w,
        check=True,
        capture_output=True,
        timeout=30,
    )
    (w / "year.smx").write_bytes(rad(w, ["gendaymtx", "-m", "1", "-of", "weather.wea"]))
    (w / "sun.smx").write_bytes(
        rad(w, ["gendaymtx", "-D", "suns.rad", "-M", "suns.mod", "-of", "weather.wea"])
    )
    shutil.copyfile(Path(__file__).parents[1] / "sky.rad", w / "sky.rad")


@lru_cache(maxsize=1)
def weather(prep):
    wea = np.loadtxt(prep / "weather.wea", skiprows=6)
    check(wea.shape == (8760, 5), "unexpected weather")
    sun = np.zeros((8760, 3))
    blocks = (prep / "suns.rad").read_text().strip().split("\n\n")
    for j in range(0, len(blocks), 2):
        i = int(blocks[j].split()[2][5:]) // 60
        sun[i] = blocks[j + 1].split()[-4:-1]
    active = (wea[:, 2] >= 8) & (wea[:, 2] < 18)
    select = active & (sun[:, 2] > 0) & (wea[:, 3] >= 120)
    sky = matrix(prep / "year.smx", "sky")[:, active, :].astype(float)
    return (
        np.ascontiguousarray(sky.transpose(0, 2, 1)).reshape(438, -1),
        sun[select],
        wea[select, 2],
    )


def validate(site, plan, rules):
    require(
        type(plan) is dict and set(plan) == {"edge", "count", "depth_cm"},
        "expected edge, count, depth_cm",
    )
    edge, n, d = plan["edge"], plan["count"], plan["depth_cm"]
    require(
        edge in rules["edges"] and type(n) is int and rules["min_count"] <= n <= rules["max_count"],
        "installation zone or count",
    )
    require(
        type(d) is int and 5 <= d <= rules["max_depth_cm"] and d % 5 == 0,
        "projection must be on 5 cm grid",
    )
    g = site["geometry"]
    area = (g["right"] - g["left"] if edge == "top" else g["head"] - g["sill"]) * n * d / 100
    require(area <= rules["max_area_m2"] + 1e-9, "over area limit")
    return {"area_m2": round(area, 5)}


def room(g, p):
    W, D, H, L, R, B, T, X, Y = [
        g[k]
        for k in ("width", "depth", "height", "left", "right", "sill", "head", "axis_x", "axis_y")
    ]
    rot = np.array([[X, Y, 0], [-Y, X, 0], [0, 0, 1]])
    lines = []
    for label, value in [("wall", 0.55), ("floor", 0.25), ("ceiling", 0.78), ("panel", 0.35)]:
        lines.append(f"void plastic {label}\n0\n0\n5 {value} {value} {value} 0 0")
    lines.append("void glass clear\n0\n0\n3 .68 .68 .68")

    def rect(material, a, b, reverse=False):
        axes = [i for i in range(3) if a[i] != b[i]]
        if len(axes) != 2:
            return
        u, v = axes
        c = list(a)
        c[u] = b[u]
        e = list(a)
        e[v] = b[v]
        points = np.array([a, c, b, e]) @ rot
        if reverse:
            points = points[::-1]
        lines.append(
            f"{material} polygon f{len(lines)}\n0\n0\n12 "
            + " ".join(f"{i:.7f}" for i in points.ravel())
        )

    rect("floor", (0, 0, 0), (W, D, 0))
    rect("ceiling", (0, 0, H), (W, D, H), True)
    rect("wall", (0, 0, 0), (0, D, H))
    rect("wall", (W, 0, 0), (W, D, H), True)
    rect("wall", (0, D, 0), (W, D, H))
    for a, b, c, d in ((0, L, 0, H), (R, W, 0, H), (L, R, 0, B), (L, R, T, H)):
        rect("wall", (a, 0, c), (b, 0, d), True)
    rect("clear", (L, 0, B), (R, 0, T), True)
    if p:
        dep = p["depth_cm"] / 100
        if p["edge"] == "top":
            for j in range(p["count"]):
                z = T - (T - B) * j / p["count"]
                rect("panel", (L, -dep, z), (R, 0, z))
        else:
            x = L if p["edge"] == "left" else R
            rect("panel", (x, -dep, B), (x, 0, T))
    pts = np.array([(W * x, D * y, 0.80) for x in (0.2, 0.5, 0.8) for y in (0.2, 0.5, 0.8)])
    return "\n\n".join(lines) + "\n", pts, rot


def visibility(g, p, pts, dirs):
    # Intersect the forward ray with the window, then test finite horizontal or vertical panels.
    dx, dy, dz = dirs.T[:, None, :]
    x, y, z = pts.T[:, :, None]
    L, R, B, T = [g[k] for k in ("left", "right", "sill", "head")]
    with np.errstate(divide="ignore", invalid="ignore"):
        t = -y / dy
        u = x + t * dx
        v = z + t * dz
        visible = (dy < 0) & (u > L) & (u < R) & (v > B) & (v < T)
        if p:
            depth = p["depth_cm"] / 100
            if p["edge"] == "top":
                for j in range(p["count"]):
                    step = (T - (T - B) * j / p["count"] - v) / dz
                    visible &= ~(
                        (step >= 0)
                        & (-dy * step <= depth)
                        & (u + step * dx >= L)
                        & (u + step * dx <= R)
                    )
            else:
                step = ((L if p["edge"] == "left" else R) - u) / dx
                visible &= ~((step >= 0) & (-dy * step <= depth) & (v + step * dz <= T))
    return visible


def simulate(site, plan, w, *, sampling=((2, 768), (3, 2048))):
    g = site["geometry"]
    scene, pts, rot = room(g, plan)
    prep = w.parent / "prep"
    sky, suns, hours = weather(prep)
    lit = visibility(g, plan, pts, suns @ rot.T)
    result = dict(
        sun=int(lit.sum()), am=int(lit[:, hours < 13].sum()), pm=int(lit[:, hours >= 13].sum())
    )
    world = pts @ rot
    points = "".join(f"{x:.8f} {y:.8f} {z} 0 0 1\n" for x, y, z in world).encode()
    (w / "room.rad").write_text(scene)
    (w / "points.pts").write_bytes(points)
    # Compare analytic occlusion to an independent ray through the actual compiled polygons.
    (w / "beam.rad").write_text(
        "void glow white\n0\n0\n4 1 1 1 0\nwhite source sky\n0\n0\n4 0 0 1 180\n"
    )
    (w / "beam.oct").write_bytes(rad(w, ["oconv", "room.rad", "beam.rad"]))
    rays = np.column_stack([np.repeat(world, len(suns), axis=0), np.tile(suns, (len(pts), 1))])
    beams = rad(
        w,
        ["rtrace", "-u-", "-h", "-fff", "-ab", "0", "-st", "0", "-lw", "1e-5", "beam.oct"],
        rays.astype("<f4").tobytes(),
    )
    flux = np.frombuffer(beams, "<f4").reshape(*lit.shape, 3)[:, :, 1]
    check(np.isfinite(flux).all(), "invalid beam trace")
    result["beam_error"] = int(np.count_nonzero(lit != (flux > 0.02)))
    (w / "visibility.bin").write_bytes(np.packbits(lit).tobytes())
    (w / "rays.bin").write_bytes(np.packbits(flux > 0.02).tobytes())
    for tag, (ab, ad) in zip(("regular", "fine"), sampling, strict=True):
        data = rad(
            w,
            [
                "rfluxmtx",
                "-u-",
                "-I+",
                "-ab",
                str(ab),
                "-ad",
                str(ad),
                "-lw",
                "1e-5",
                "-y",
                "9",
                "-",
                str(prep / "sky.rad"),
                "room.rad",
            ],
            points,
        )
        dc = np.fromstring(data.split(b"\n\n", 1)[1].decode(), sep=" ").reshape(9, 146, 3)
        lux = (dc * [47.4, 119.9, 11.6]).reshape(9, -1) @ sky
        check(
            lux.shape == (9, 3650) and np.isfinite(lux).all() and lux.min() >= 0,
            "invalid daylight coefficients",
        )
        result[tag] = int((lux >= 300).sum())
        (w / (tag + ".dc")).write_bytes(data)
    return result


def plans(site):
    g = site["geometry"]

    def board(n, d, edge="top"):
        return dict(edge=edge, count=n, depth_cm=d)

    full = max(40, min(120, 5 * round(30 * (g["right"] - g["left"]) / 5)))
    # Test more rows on rooms with a larger glazed fraction. A deep room
    # receives a shallower candidate so that the rear workplane still sees sky.
    ratio = (g["right"] - g["left"]) / g["width"]
    n = 2 + int(ratio > 0.45) + int(ratio > 0.65)
    length = max(20, min(35, 5 * round(22 / g["depth"])))
    jamb = max(30, min(80, 5 * round(7 * (g["right"] - g["left"]))))
    return dict(
        base=None,
        short=board(1, 15),
        hood=board(1, full),
        left=board(1, jamb, "left"),
        right=board(1, jamb, "right"),
        slats=board(n, length),
        thin=board(2, 10),
    )


def proposals(site, records):
    base = records["base"]
    g = site["geometry"]
    w = g["right"] - g["left"]
    h = g["head"] - g["sill"]
    designs = plans(site)

    def rules(edges, m, n, d, area):
        return dict(
            edges=edges,
            min_count=m,
            max_count=n,
            max_depth_cm=d,
            max_area_m2=math.ceil(10 * area) / 10,
        )

    top = rules(["top"], 1, 1, 135, max(1.05, w * designs["hood"]["depth_cm"] * 0.0115))
    fin = rules(["left", "right"], 1, 1, 85, h * min(0.85, designs["left"]["depth_cm"] * 0.012))
    slats = designs["slats"]
    rows = rules(
        ["top"],
        2,
        5,
        min(40, slats["depth_cm"] + 5),
        w * slats["count"] * slats["depth_cm"] * 0.0115,
    )
    # Pick the half-day with the largest absolute difference between the two possible jambs.
    period = max(("am", "pm"), key=lambda t: abs(records["left"][t] - records["right"][t]))
    best, worst = sorted(("left", "right"), key=lambda name: records[name][period])
    for kind, title, rule, key, good, bad, minimum in [
        ("H", "单排水平遮阳改造", top, "sun", "hood", "short", 10),
        ("F", "选择侧翼安装方向", fin, period, best, worst, 8),
        ("L", "净空受限的多排遮阳", rows, "sun", "slats", "thin", 12),
    ]:
        if base[key] < 100 or min(base["regular"], base["fine"]) < 1500:
            continue
        v = records[good]
        u = records[bad]
        cut = math.floor(100 * (1 - (0.67 * v[key] + 0.33 * u[key]) / base[key]))
        retained = math.floor(min(v[k] / base[k] for k in ("regular", "fine")) * 100) - 2
        if cut < minimum or retained < 70 or u[key] - v[key] < 20:
            continue
        yield (
            kind,
            title,
            rule,
            dict(metric=key, reduction_pct=cut, retain_pct=min(95, retained)),
            good,
            bad,
        )


def score(task, x):
    goal = task["goal"]
    b = task["baseline"]
    key = goal["metric"]
    for v in (b, x):
        check(v["am"] + v["pm"] == v["sun"] and 0 <= v["sun"] <= 32850, "sun evidence")
        check(all(0 <= v[k] <= 32850 for k in ("regular", "fine")), "illuminance range")
        if v["beam_error"] > max(3, 0.005 * v["sun"]):
            return "UNVERIFIED", "beam disagreement"
    edge = b[key] * (1 - goal["reduction_pct"] / 100)
    if abs(edge - x[key]) <= x["beam_error"] + b["beam_error"]:
        return "UNVERIFIED", "near ray threshold"
    both = [x[k] * 100 >= b[k] * goal["retain_pct"] for k in ("regular", "fine")]
    if both[0] != both[1]:
        return "UNVERIFIED", "illumination settings disagree"
    if x[key] > edge:
        return "FAIL", "direct exposure"
    if not both[0]:
        return "FAIL", "daylight retention"
    return "PASS", ""


def brief(task):
    g = task["goal"]
    window = {"am": "08:00–13:00", "pm": "13:00–18:00", "sun": "08:00–18:00"}[g["metric"]]
    return (
        f"相对无板基准，全年 {window} 的直晒测点小时降低至少 {g['reduction_pct']}%，"
        f"全天达到 300 lx 的测点小时保留至少 {g['retain_pct']}%。"
        "按 rules 提交 JSON 对象，edge 为 top、left 或 right，count 为整数排数，depth_cm 为 5 的正整数倍。"
        "水平板与窗等宽，首排位于窗顶，后续各排依次降低窗高除以排数。侧翼与窗等高，left 和 right 分别在局部 x 较小和较大端。"
        "场景为瑞士住宅图纸的单室近似，Y 轴假设为北，统一使用苏黎世典型年，忽略邻楼。"
    )
