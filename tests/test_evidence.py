"""Audit local verification receipts independently of the replay runner."""

from pathlib import Path

import numpy as np
import pytest

from edf import grading, light, room, water
from edf.core import digest, read

ROOT = Path(__file__).resolve().parents[1]


def test_packaged_rad_library_is_local(tmp_path):
    version = room.rad(tmp_path, ["rtrace", "-version"])
    assert version.startswith(b"RADIANCE")
    cal = tmp_path / "radiance_lib/reinhartb.cal"
    assert cal.is_file() and cal.resolve().is_relative_to(tmp_path.resolve())


def audit_light(folder, measured, sky):
    # Recompute the occupied points directly from the recorded coefficients.
    for label in ("ambient", "fine"):
        dc = light.matrix(folder / (label + ".dc"), "coeff")[8:]
        lux = np.einsum("dpc,phc,c->dh", dc, sky, [47.4, 119.9, 11.6], optimize=True)
        active = lux.reshape(18, 365, 24)[:, :, 8:18]
        assert (active >= 300).sum(axis=(1, 2)).tolist() == measured[label]["per_desk_hours_300"]
        assert int((active > 2000).sum()) == measured[label]["hours_above_2000"]
    rays = np.load(folder / "direct.npy", allow_pickle=False)
    assert rays.shape == (18, 1936)
    assert [int((rays > t).sum()) for t in (0.20, 0.25, 0.30)] == measured["sun_hours"]
    if "dgp" in measured:
        assert float((folder / "glare.txt").read_text().split()[1]) == measured["dgp"]


def test_local_receipts_match_physical_artifacts():
    report = ROOT / "reports/replay.json"
    if not report.exists() or not (ROOT / "build/runs").exists():
        pytest.skip("run scripts/replay.py first to produce local receipts")
    rows = read(report)["runs"]
    if not any((ROOT / row["receipt"]).is_file() for row in rows):
        pytest.skip("the bundled report is from a different workspace")
    assert len(rows) == 14
    sky = light.matrix(ROOT / "data/prepared/light/annual.smx", "sky")
    for row in rows:
        path = ROOT / row["receipt"]
        assert digest(path) == row["receipt_sha256"]
        r = read(path)
        assert r["id"] == row["id"] and r["submission_sha256"] == row["design_sha256"]
        task_path = ROOT / "build/tasks" / r["id"] / "task.json"
        assert digest(task_path) == r["task_sha256"] == row["task_sha256"]
        task = read(task_path)
        for file, sha in r["artifacts"].items():
            assert digest(path.parent / file) == sha
        if task["domain"] == "water":
            for tag in ("standard", "refined"):
                report_text = (path.parent / (tag + ".rpt")).read_text(errors="replace")
                assert water.parse(report_text) == r["measurements"][tag]
        else:
            audit_light(path.parent, r["measurements"], sky)
        replayed = grading.judge(task, r["measurements"], task["references"])
        assert replayed["status"] == r["status"] == row["expected"]
        assert replayed["checks"] == r["checks"]
