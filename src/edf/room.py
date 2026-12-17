"""Toronto DA 200: compile native geometry, select real desktops, and build year matrices."""

import io
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZipFile

import numpy as np

from .core import check

LOCAL = np.array([[0.950997, 0.309201, 0], [-0.309201, 0.950997, 0], [0, 0, 1]])


def rad(w, args, *, output=None, stdin=None):
    import pyradiance

    p = Path(pyradiance.__path__[0])
    # Keep the packaged function library and geometry on the same local filesystem.
    # rcontrib's sample sequence changed when .cal files were read directly over NFS.
    library = w / "radiance_lib"
    if not library.exists():
        shutil.copytree(p / "lib", library)
    env = dict(
        os.environ,
        PATH=str(p / "bin") + os.pathsep + os.environ["PATH"],
        RAYPATH="." + os.pathsep + library.name,
    )
    handle = (w / output).open("wb") if output else None
    try:
        proc = subprocess.run(
            args,
            cwd=w,
            env=env,
            stdout=handle or subprocess.PIPE,
            stderr=subprocess.PIPE,
            input=stdin,
            timeout=300,
        )
        check(
            proc.returncode == 0, f"{args[0]} failed: {proc.stderr.decode(errors='replace')[-900:]}"
        )
        if output:
            check(handle.tell() > 0 or (w / output).stat().st_size > 0, "empty " + output)
        return proc.stdout
    finally:
        if handle:
            handle.close()


def materials(z, base, room):
    lines = []
    for name, mat in room.items():
        if not isinstance(mat, dict) or "smat" not in mat:
            continue
        src = mat["smat"].lstrip("/")
        if name == "window_glazing":
            src = "material/window_material_multiplication/window_pos_7.txt"
        dat = np.loadtxt(io.BytesIO(z.read(base + src)))
        coeff = np.interp([610, 550, 460], dat[:, 0], dat[:, 1])
        c = " ".join(f"{i:.6f}" for i in coeff)
        if mat["type"] == "opaque":
            lines.append(
                f"void plastic {name}\n0\n0\n5 {c} {mat['specularity']} {mat['roughness']}\n"
            )
        else:
            lines.append(f"void glass {name}\n0\n0\n3 {c}\n")
    return "\n".join(lines) + "\n"


def points(w, room):
    grid = (
        np.array(
            [[x, y, 16.25] for x in np.arange(-31, -15.5, 0.35) for y in np.arange(11, 21, 0.35)]
        )
        @ LOCAL
    )
    rays = "".join(f"{x} {y} {z} 0 0 -1\n" for x, y, z in grid)
    hits = rad(w, ["rtrace", "-h", "-omp", "room.oct"], stdin=rays.encode()).decode().splitlines()
    desks = np.array([[float(x) for x in r.split()[1:]] for r in hits if r.split()[0] == "desk"])
    xy = desks @ LOCAL.T
    indices = []
    for x in range(-30, -16, 2):
        for y in (13, 16, 19):
            j = np.argmin((xy[:, 0] - x) ** 2 + (xy[:, 1] - y) ** 2)
            if j not in indices:
                indices.append(j)
    pts = desks[indices]
    pts[:, 2] += 0.035
    # Preserve the original ray order (including two lower hits) for sampling reproducibility.
    check(
        len(pts) == 20 and np.all(pts[:2, 2] < 15.9) and np.all(pts[2:, 2] > 15.9),
        "unexpected desk layout",
    )
    with (w / "points.pts").open("w") as f:
        check(list(room["sensors"])[4] == "nPC_G" and len(room["sensors"]) == 6, "camera index")
        for v in room["sensors"].values():
            f.write(" ".join(map(str, v)) + "\n")
        np.savetxt(f, np.column_stack([pts, np.zeros((20, 2)), np.ones(20)]), fmt="%.5f")


def prepare(raw, folder):
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="edf-room-") as tmp:
        w = Path(tmp)
        base = "4TU_repository/data/room_info/"
        with ZipFile(raw / "toronto.zip") as z:
            room = json.loads(z.read(base + "DA_200_baseline.json"))
            (w / "materials.rad").write_text(materials(z, base, room))
            with z.open(base + "DA_200.obj") as src, (w / "room.obj").open("wb") as dst:
                shutil.copyfileobj(src, dst)
        rad(w, ["obj2rad", "room.obj"], output="room.rad")
        rad(w, ["oconv", "-f", "materials.rad", "room.rad"], output="room.oct")
        points(w, room)
        shutil.copyfile(raw / "toronto.epw", w / "t.epw")
        rad(w, ["epw2wea", "t.epw", "t.wea"])
        rad(w, ["gendaymtx", "-m", "1", "-of", "t.wea"], output="annual.smx")
        rad(w, ["gendaymtx", "-n", "-D", "suns.rad", "-M", "suns.mod", "t.wea"])
        for name in ["materials.rad", "room.oct", "points.pts", "annual.smx", "suns.rad", "t.wea"]:
            shutil.copyfile(w / name, folder / name)
        shutil.copyfile(Path(__file__).with_name("sky.rad"), folder / "sky.rad")
