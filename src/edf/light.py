"""Parameterized external sunshades for the Toronto classroom."""

import io
import math
import shutil

import numpy as np

from .core import check, require
from .room import LOCAL, rad


def validate(folder, plan, rules):
    require(
        type(plan) is dict and set(plan) == {"bank", "n", "depth_cm"}, "expected bank, n, depth_cm"
    )
    face, n, d = plan["bank"], plan["n"], plan["depth_cm"]
    require(face in rules["banks"], "invalid mounting wall")
    require(type(n) is int and 1 <= n <= rules["max_rows"], "invalid panel count")
    require(
        type(d) is int and 10 <= d <= rules["max_depth_cm"] and d % 5 == 0,
        "depth must be in range on 5 cm grid",
    )
    area = (6 if face == "side" else 8) * d * n
    require(area <= rules["area_m2"] * 100, "area budget exceeded")
    return {"area_m2": area / 100}


def panels(plan):
    if plan is None:
        return "# no added shade\n"
    n, d = plan["n"], plan["depth_cm"] / 100
    geom = "void plastic canopy\n0\n0\n5 .45 .45 .45 0 0\n"
    for i in range(n):
        if plan["bank"] == "front":
            z = 21.78 - i * 5.84 / n
            x, y = -13.95, 11.95
            points = [[x, y, z], [x + d, y, z], [x + d, y + 8, z], [x, y + 8, z]]
        else:
            z = 17.90 - i * 1.96 / n
            points = [
                [-21.85, 10.15, z],
                [-21.85, 10.15 - d, z],
                [-15.85, 10.15 - d, z],
                [-15.85, 10.15, z],
            ]
        values = (np.asarray(points) @ LOCAL).flatten()
        geom += f"canopy polygon panel{i}\n0\n0\n12 " + " ".join(f"{v:.6f}" for v in values) + "\n"
    return geom


def matrix(path, components):
    head, data = path.read_bytes().split(b"\n\n", 1)
    if components == "sky":
        check(b"FORMAT=float" in head and b"BigEndian=0" in head, "unsupported sky file")
        return np.frombuffer(data, "<f4").reshape(146, 8760, 3)
    return np.loadtxt(io.BytesIO(data)).reshape(26, 146, 3)


def annual(w, folder, options):
    sky = matrix(folder / "annual.smx", "sky")
    result = {}
    for label, bounces, samples, weight in [
        ("ambient", "4", "8192", "1e-5"),
        ("fine", "5", "24576", "3e-6"),
    ]:
        fn = label + ".dc"
        rad(
            w,
            [
                "rfluxmtx",
                "-u-",
                "-I+",
                "-ab",
                bounces,
                "-ad",
                samples,
                "-lw",
                weight,
                "-y",
                "26",
                "-",
                "sky.rad",
                "-i",
                "room.oct",
                *options,
            ],
            stdin=(folder / "points.pts").read_bytes(),
            output=fn,
        )
        coeff = matrix(w / fn, "coeff")
        v = sum(c * (coeff[:, :, i] @ sky[:, :, i]) for i, c in enumerate([47.4, 119.9, 11.6]))
        check(np.isfinite(v).all() and v.min() >= 0 and v.max() > 0, "invalid annual illuminance")
        work = v[8:].reshape(18, 365, 24)[:, :, 8:18]
        result[label] = dict(
            hours_300=int((work >= 300).sum()),
            hours_above_2000=int((work > 2000).sum()),
            per_desk_hours_300=(work >= 300).sum((1, 2)).tolist(),
        )
    return result


def direct(w, folder, options):
    blocks = (folder / "suns.rad").read_text().strip().split("\n\n")
    sun = np.zeros((8760, 3))
    for j in range(0, len(blocks), 2):
        h = int(blocks[j].split()[2][5:]) // 60
        sun[h] = [float(s) for s in blocks[j + 1].split()[-4:-1]]
    weather = np.loadtxt(folder / "t.wea", skiprows=6)
    valid = (sun[:, 2] > 0) & (weather[:, 3] >= 120) & (weather[:, 2] >= 8) & (weather[:, 2] < 18)
    sel = sun[valid]
    check(len(sel) == 1936, "unexpected Toronto weather")
    pos = np.loadtxt(folder / "points.pts")[:, :3]
    rays = np.column_stack([np.repeat(pos, len(sel), axis=0), np.tile(sel, (len(pos), 1))])
    (w / "unit.rad").write_text(
        "void glow white\n0\n0\n4 1 1 1 0\nwhite source hemi\n0\n0\n4 0 0 1 180\n"
    )
    rad(w, ["oconv", "-i", "room.oct", "unit.rad", *options], output="direct.oct")
    data = rad(
        w,
        [
            "rtrace",
            "-u-",
            "-h",
            "-fff",
            "-ab",
            "0",
            "-st",
            "0",
            "-lr",
            "6",
            "-lw",
            "1e-5",
            "direct.oct",
        ],
        stdin=rays.astype("f").tobytes(),
    )
    v = np.frombuffer(data, dtype="f").reshape(26, len(sel), 3)[8:, :, 1]
    check(np.isfinite(v).all(), "invalid ray output")
    np.save(w / "direct.npy", v)
    return [int((v > x).sum()) for x in (0.2, 0.25, 0.30)]


def glare_at_g(w, folder, options):
    weather = np.loadtxt(folder / "t.wea", skiprows=6)
    row = weather[(weather[:, :3] == [10, 12, 8.5]).all(axis=1)]
    check(row.shape == (1, 5), "missing complaint hour")
    sun = rad(
        w,
        [
            "gendaylit",
            "10",
            "12",
            "8.5",
            "-W",
            *map(str, row[0, 3:]),
            "-a",
            "43.67",
            "-o",
            "79.63",
            "-m",
            "75",
        ],
    )
    (w / "sunny.rad").write_text(
        sun.decode()
        + """
skyfunc glow ambient_sky
0
0
4 1 1 1 0
ambient_sky source sky
0
0
4 0 0 1 180
skyfunc glow ambient_ground
0
0
4 1 1 1 0
ambient_ground source ground
0
0
4 0 0 -1 180
"""
    )
    rad(w, ["oconv", "-i", "room.oct", "sunny.rad", *options], output="glare.oct")
    point = (folder / "points.pts").read_text().splitlines()[4].split()
    rad(
        w,
        [
            "rpict",
            "-vta",
            "-vh",
            "180",
            "-vv",
            "180",
            "-vp",
            *point[:3],
            "-vd",
            *point[3:],
            *"-vu 0 0 1 -x 800 -y 800 -ab 2 -ad 512 -as 64 -aa .16 -ar 128 -lw 0.0001 -ps 1 -pj 0 -dj 0 -dt 0".split(),
            "glare.oct",
        ],
        output="view.hdr",
    )
    data = rad(w, ["evalglare", "view.hdr"]).decode()
    (w / "glare.txt").write_text(data)
    check(data.strip().startswith("dgp,"), "unexpected evalglare output")
    value = float(data.split()[1])
    check(math.isfinite(value) and 0 <= value <= 1, "invalid DGP")
    return value


def simulate(folder, plan, work, glare):
    for f in ("room.oct", "sky.rad"):
        shutil.copyfile(folder / f, work / f)
    (work / "panels.rad").write_text(panels(plan))
    options = ["panels.rad"] if plan else []
    measured = annual(work, folder, options)
    measured["sun_hours"] = direct(work, folder, options)
    if glare:
        measured["dgp"] = glare_at_g(work, folder, options)
    return measured
