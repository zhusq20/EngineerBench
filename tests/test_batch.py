import json
from pathlib import Path

import pytest

from edf.batch import drainage, factory, solar
from edf.core import Rejected, read

ROOT = Path(__file__).resolve().parents[1]


def test_ids_cannot_escape_catalog():
    for s in ("../CH00017-H", "NLTUINDORP-V/../", "CAABBOTSFORD-T", "ch17-H", ""):
        with pytest.raises(ValueError):
            factory.family(s)


def test_side_shading_and_area():
    g = dict(width=4, depth=4, height=2.6, left=1, right=3, sill=0.5, head=2.4, axis_x=1, axis_y=0)
    site = dict(geometry=g)
    rule = dict(edges=["left", "right"], min_count=1, max_count=1, max_depth_cm=90, max_area_m2=1.6)
    p = dict(edge="left", count=1, depth_cm=80)
    assert solar.validate(site, p, rule)["area_m2"] == 1.52
    for change in [
        dict(count=True),
        dict(edge="top"),
        dict(depth_cm=90),
        dict(depth_cm=1),
        dict(score=1),
    ]:
        with pytest.raises(Rejected):
            solar.validate(site, p | change, rule)


def test_drainage_constraints():
    site = dict(plots={"A": 60, "B": 80, "C": 50})
    rule = dict(limit=2, area_m2=130, banned=["A"], keep=["C"])
    assert drainage.validate(site, ["C", "B"], rule) == {"count": 2, "area_m2": 130}
    for plan in [["D"], ["C", "C"], ["B"], ["C", "A"], [1]]:
        with pytest.raises(Rejected):
            drainage.validate(site, plan, rule)


def test_solar_ambiguity_is_not_wrong_answer():
    b = dict(am=500, pm=500, sun=1000, regular=5000, fine=5000, beam_error=0)
    task = dict(baseline=b, goal=dict(metric="sun", reduction_pct=30, retain_pct=80))
    x = dict(b, am=230, pm=250, sun=480)
    assert solar.score(task, x)[0] == "PASS"
    for change in [dict(beam_error=25), dict(regular=3100), dict(sun=699, am=449, beam_error=1)]:
        assert solar.score(task, x | change)[0] == "UNVERIFIED"


@pytest.mark.parametrize("domain,example", [("light", "CH00017-H"), ("water", "CAABBOTSFORD-V")])
def test_released_tasks(domain, example, tmp_path):
    folder = ROOT / "build/batch" / domain
    if not (folder / "manifest.json").exists():
        pytest.skip("run edf batch first")
    tasks = [json.loads(line) for line in (folder / "tasks.jsonl").read_text().splitlines()]
    manifest = read(folder / "manifest.json")
    assert len(tasks) == len({t["id"] for t in tasks}) == manifest["tasks"]
    assert len({t["site"]["id"] for t in tasks}) == manifest["accepted_sites"]
    assert all(
        factory.family(t["id"]) == domain and "tests" not in t and "controls" not in t
        for t in tasks
    )
    assert not manifest["errors"]
    dest = tmp_path / "brief"
    factory.export(ROOT, example, dest)
    assert read(dest / "task.json")["id"] == example
    assert (dest / "RULES.md").exists()
    assert not (dest / "private").exists()
    designs = read(ROOT / "examples" / (example + ".json"))
    records = map(json.loads, (folder / "private/qualifications.jsonl").read_text().splitlines())
    assert designs not in [a["design"] for r in records if r["id"] == example for a in r["tests"]]
    with pytest.raises(RuntimeError):
        factory.export(ROOT, example, dest)
