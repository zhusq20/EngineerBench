"""Regression tests for the public suite, solver guards and exact counting routines."""

import csv
import json
import shutil
from collections import Counter
from itertools import product
from pathlib import Path

import pytest

from edf.core import Rejected, Uncertain, digest, read
from edf.retrofit import audit, baselines, facade, judge, release, storm

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / release.CATALOG
TASKS = {t["id"]: t for t in map(json.loads, (CATALOG / "tasks.jsonl").read_text().splitlines())}


def test_catalog_and_provenance():
    seal = read(CATALOG / "manifest.json")
    assert digest(CATALOG / "tasks.jsonl") == seal["catalog_sha256"]
    assert seal["signature"] == release.signature()
    assert Counter(t["domain"] for t in TASKS.values()) == {"light": 81, "water": 19}
    sites = set()
    for tid, t in TASKS.items():
        assert set(t).isdisjoint({"solution", "witness", "controls", "replay", "private"})
        assert release.PROJECT.fullmatch(tid)
        judge.validate(t, dict.fromkeys(t["options"], "none"))
        if t["domain"] == "light":
            assert len(t["rooms"]) == 8
            sources = [r["source"] for r in t["rooms"].values()]
            assert len({s["id"] for s in sources}) == 1
            assert len({s["window_wkt"] for s in sources}) == 8
            sites.add(sources[0]["site_id"])
            for k, row in t["options"].items():
                assert len(row) >= 6
                assert all(facade.product(t["rooms"][k], c) == p for c, p in row.items())
        else:
            assert storm.options(t["site"]) == t["options"]
            assert len(t["site"]["pipes"]) >= 8
            sites.add(t["site"]["source"]["city"])
    assert len(sites) == seal["count"] == 100


def test_report_coverage():
    with (ROOT / "reports/retrofit100.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == len(TASKS)
    assert {r["id"] for r in rows} == TASKS.keys()
    for r in rows:
        assert int(r["legal"]) > 100000
        if r["domain"] == "light":
            assert 1 < int(r["solutions"]) < int(r["legal"])
        assert int(r["stress_pass"]) + int(r["stress_fail"]) == 16
        assert int(r["stress_unverified"]) == 0
    assert sum(r["largest_area"] == "PASS" for r in rows) == 1
    assert sum(r["max_area"] == "PASS" for r in rows) == 1


@pytest.mark.parametrize("tid", ["FL00025", "DRABBOTSFORD"])
def test_requires_complete_and_affordable_plan(tid):
    task = TASKS[tid]
    opts = task["options"]
    first = next(iter(opts))
    blank = dict.fromkeys(opts, "none")
    expensive = {k: max(r, key=lambda c: r[c]["cost"]) for k, r in opts.items()}
    for invalid in [
        [],
        {},
        blank | {"X": "none"},
        blank | {first: True},
        blank | {first: []},
        expensive,
    ]:
        with pytest.raises(Rejected):
            judge.validate(task, invalid)
    if tid.startswith("DR"):
        with pytest.raises(Rejected, match="land"):
            judge.validate(task | {"land_m2": 0}, blank | {first: "C1"})


def test_light_margins_and_uncertainty():
    a = dict(regular=10000, fine=10000, sun=100, am=40, pm=60, beam_error=1)
    t = dict(baseline={"A": a}, retain_pct={"A": 92}, targets={"am": 41, "pm": 61})

    def check(r, f, err=1):
        return judge.optical(t, {"A": dict(a, regular=r, fine=f, beam_error=err)})

    assert check(9250, 9250) == []
    assert check(9150, 9150) == ["A daylight"]
    assert check(9500, 9500, 2) == ["am direct sun", "pm direct sun"]
    for inputs in [(9250, 9150), (9249, 9249), (9151, 9151), (9800, 9900, 4)]:
        with pytest.raises(Uncertain):
            check(*inputs)


def test_hydraulic_refinement_and_failure(monkeypatch, tmp_path):
    task = TASKS["DRABBOTSFORD"]
    plan = dict.fromkeys(task["options"], "none")
    row = task["baseline"]["1"]
    bad = dict(row, burst=dict(row["burst"], errors=[1.01, 0.0]))
    disagree = dict(row, burst=dict(row["burst"], peak=0))
    assert judge.hydraulic(task, [row, bad]) is None
    assert judge.hydraulic(task, [row, disagree]) is None
    assert judge.hydraulic(task, [row, dict(row, wet=dict(row["wet"], volume=5000))]) is None
    for fine, expected in [(row, "FAIL"), (bad, "UNVERIFIED")]:
        values = iter([row, bad, row, fine])
        monkeypatch.setattr(storm, "simulate", lambda *args: next(values))
        r = judge.evaluate(task, plan, tmp_path)
        assert len(r["metrics"]) == 4 and r["status"] == expected
        assert (r["reward"] is None) == (expected == "UNVERIFIED")


def test_exact_light_count_by_enumeration():
    def reading(x, y, z=1000):
        return dict(am=x, pm=y, sun=x + y, beam_error=0, regular=z, fine=z)

    table = {
        k: dict(
            none=reading(100, 100),
            left=reading(40, 80),
            right=reading(90, 30),
            dark=reading(5, 5, 500),
        )
        for k in "abc"
    }
    t = dict(
        options={
            k: {c: dict(cost=fee, area=fee) for c, fee in zip(row, [0, 1, 2, 3])}
            for k, row in table.items()
        },
        budget=4,
        retain_pct=dict.fromkeys(table, 92),
        baseline={k: r["none"] for k, r in table.items()},
        targets=dict(am=200, pm=230),
    )
    statuses = []
    for seq in product(*table.values()):
        try:
            statuses.append(audit.optical_table(t, dict(zip(table, seq)), table)["status"])
        except Rejected:
            pass
    assert statuses.count("PASS") > 0
    assert audit.light_count(t, table) == (len(statuses), statuses.count("PASS"))


def test_water_count_and_max_area_by_enumeration():
    t = TASKS["DRABBOTSFORD"].copy()
    t.update(options=dict(list(t["options"].items())[:4]), budget=25000, land_m2=120)
    areas = []
    for seq in product(*t["options"].values()):
        try:
            areas.append(judge.validate(t, dict(zip(t["options"], seq)))["area_m2"])
        except Rejected:
            pass
    assert audit.water_count(t) == len(areas)
    assert judge.validate(t, baselines.max_area(t))["area_m2"] == max(areas)


def test_export_and_tamper(tmp_path):
    shutil.copytree(CATALOG, tmp_path / release.CATALOG)
    dest = tmp_path / "task"
    tid = "DRABBOTSFORD"
    release.export(tmp_path, tid, dest)
    assert set(p.name for p in dest.iterdir()) == {
        "TASK.md",
        "RULES.md",
        "blank.json",
        "task.json",
        "sources.json",
        "burst.inp",
        "wet.inp",
    }
    assert read(dest / "task.json") == TASKS[tid]
    assert "Storm 1:55" in (dest / "wet.inp").read_text()
    assert "Storm 1:55" not in (dest / "burst.inp").read_text()
    with pytest.raises(RuntimeError):
        release.export(tmp_path, tid, dest)
    with pytest.raises(RuntimeError):
        release.inspect(tmp_path, "DR../../etc")
    (tmp_path / release.CATALOG / "tasks.jsonl").write_text("[]")
    r, _ = release.verify(tmp_path, tid, dest / "blank.json")
    assert r["status"] == "INVALID" and r["reward"] is None


def test_water_fresh_verify_without_private_files(tmp_path):
    shutil.copytree(CATALOG, tmp_path / release.CATALOG)
    tid = "DRABBOTSFORD"
    path = tmp_path / "design.json"
    path.write_text(json.dumps(dict.fromkeys(TASKS[tid]["options"], "none")))
    r, folder = release.verify(tmp_path, tid, path)
    assert r["status"] == "FAIL"
    assert r["metrics"] == TASKS[tid]["baseline"]
    assert digest(folder / "1/burst.rpt") == r["artifacts"]["1/burst.rpt"]
