import copy
from pathlib import Path

import pytest

from edf import factory, light, water
from edf.core import Rejected, submission
from edf.grading import judge


@pytest.mark.parametrize("text", ['{"n": 1,"n":2}', "[NaN]", "[Infinity]", "!", " " * 65537])
def test_submission_fails_closed(tmp_path, text):
    p = tmp_path / "plan.json"
    p.write_text(text)
    with pytest.raises(Rejected):
        submission(p)


def test_water_allowed_inventory_and_no_double_count(tmp_path):
    (tmp_path / "eligible.csv").write_text(
        "site,facility,footprint_m2,from_impervious_pct\na,bio,5.1,50\na,pave,3.0,25\nb,bio,4.9,60\n"
    )
    a = {"site": "a", "facility": "bio"}
    b = {"site": "b", "facility": "bio"}
    rules = dict(limit=2, area_m2=10)
    assert water.validate(tmp_path, [b, a], rules)["area_m2"] == 10
    for items, extra in [
        ([a, dict(a, facility="pave")], {}),
        ([dict(a, score=1)], {}),
        ([a], dict(banned=["a"])),
        ([a, b], dict(area_m2=9)),
        ([a], dict(previous=[b], min_keep=1)),
        ([a, b], dict(limit=1)),
        ([dict(b, facility="x")], {}),
    ]:
        with pytest.raises(Rejected):
            water.validate(tmp_path, items, rules | extra)


def test_light_constraints():
    rules = dict(banks=["side"], area_m2=12, max_rows=6, max_depth_cm=40)
    p = dict(bank="side", n=5, depth_cm=40)
    assert light.validate(None, p, rules) == {"area_m2": 12}
    assert light.panels(p).count("canopy polygon") == 5
    for change in [
        dict(n=True),
        dict(n=0),
        dict(n=6),
        dict(depth_cm=39),
        dict(depth_cm=45),
        dict(bank="front"),
        dict(metrics={}),
        dict(n=1.0),
    ]:
        with pytest.raises(Rejected):
            light.validate(None, p | change, rules)


def test_water_uncertainty_is_not_scored():
    task = dict(domain="water", goal=dict(relative_to="base", reduction_pct=20))

    def measurement(total):
        return dict(
            cso_m3=total,
            outlets={"40003": total - 20, "40004": 20},
            flood_m3=1,
            stored_m3=2,
            nonconverging_pct=0,
            errors_pct=[0.3, -0.1],
            warnings=[],
        )

    base = {s: measurement(100) for s in ("standard", "refined")}
    design = {s: measurement(70) for s in base}

    def grade(x):
        return judge(task, x, {"base": base})

    assert grade(design)["reward"] == 1
    assert grade(base)["reward"] == 0
    for changed in (
        measurement(90),
        measurement(81),
        dict(design["refined"], warnings=["new"]),
        dict(design["refined"], errors_pct=[2, 0]),
    ):
        result = grade(dict(design, refined=changed))
        assert result["status"] == "UNVERIFIED" and result["reward"] is None
    for side_effect in ("stored_m3", "flood_m3"):
        worse = copy.deepcopy(design)
        for x in worse.values():
            x[side_effect] += 1
        assert grade(worse)["status"] == "FAIL"


def test_no_glare_evidence_and_unstable_sun():
    task = dict(domain="light", goal=dict(max_dgp=0.35, retain_pct=80))
    desk = dict(per_desk_hours_300=[10] * 18, hours_300=180)
    base = dict(sun_hours=[30] * 3, ambient=desk, fine=desk)
    refs = dict(base=base, top=base)

    def grade(**plan):
        return judge(task, base | plan, refs)["status"]

    assert grade() == "UNVERIFIED"
    assert grade(dgp=0.3, sun_hours=[31, 30, 30]) == "UNVERIFIED"
    assert grade(dgp=0.28) == "PASS"
    assert grade(dgp=0.51) == "FAIL"


def test_invalid_infrastructure_is_not_failure(tmp_path):
    result, out = factory.verify(tmp_path, "R1", Path("unreadable"))
    assert result["status"] == "INVALID" and result["reward"] is None
    assert (out / "receipt.json").is_file()
