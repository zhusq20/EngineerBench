"""Contract tests for public-only prompts, paired outcomes and the optional Python runner."""

import importlib
import json
import os
from pathlib import Path

import pytest

from edf.retrofit import judge, release

ROOT = Path(__file__).resolve().parents[1]
TASKS = {
    t["id"]: t
    for t in map(json.loads, (ROOT / release.CATALOG / "tasks.jsonl").read_text().splitlines())
}


@pytest.fixture
def agent(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "experiments" / "agents100"))
    return tuple(importlib.import_module(name) for name in ("protocol", "run", "analyze"))


def test_feedback_isolation(agent):
    p, run, _ = agent
    task = TASKS["DRABBOTSFORD"]
    plan = dict.fromkeys(task["options"], "none")
    first = dict(
        plan=plan,
        static=p.inspect_plan(task, plan, None),
        source="return result",
        feedback={"reason": "HIDDEN_OUTCOME"},
        physical={"flag": "RAW_DATA"},
    )
    prompts = {a: p.messages(task, a, [first])[-1]["content"] for a in ("code", "sim")}
    assert all(msg.startswith(p.brief(task)) and "RAW_DATA" not in msg for msg in prompts.values())
    assert "HIDDEN_OUTCOME" in prompts["sim"] and "HIDDEN_OUTCOME" not in prompts["code"]
    assert p.history([first], "code")[0].keys() == {"legal", "cost", "area", "plan"}
    first["static"] = dict(legal=False, error="failed")
    assert p.history([first], "code") == p.history([first], "sim")
    assert "error" in run.direct_output('{"S0":"none","S0":"G1"}')
    assert "error" in run.direct_output('{"S0":NaN}')


def test_inputs_and_static_judge_agree(agent):
    p, _, _ = agent
    for task in TASKS.values():
        args = p.inputs(task)
        assert args["O"].keys() == args["X"].keys() == task["options"].keys()
        plan = dict.fromkeys(args["O"], "none")
        assert p.inspect_plan(task, plan, None)["legal"]
        assert judge.validate(task, plan)["cost"] == 0
        assert not p.inspect_plan(task, {}, None)["legal"]
        plan[next(iter(plan))] = "UNKNOWN"
        assert not p.inspect_plan(task, plan, None)["legal"]


def test_paired_denominators(agent):
    _, _, a = agent

    def row(gap):
        return dict(
            static={"legal": gap is not None},
            gap=gap,
            plan={"k": str(gap)},
            status="ERROR" if gap is None else "FAIL" if gap else "PASS",
        )

    result = a.compare([(row(0), row(2)), (row(None), row(1)), (row(1), row(1)), (row(2), row(1))])
    assert (result["first_only"], result["neither"], result["second_legal_only"]) == (1, 3, 1)
    assert (result["common_gap_n"], result["improved"], result["tied"], result["worse"]) == (
        3,
        1,
        1,
        1,
    )
    assert a.compare([(row(1), row(1))])["sign_p"] is None
    tr = a.transitions([[row(1), row(1), row(0), row(0), row(None)]])
    assert (tr["n"], tr["same"], tr["other_valid"]) == (2, 1, 1)


def test_daylight_gap_includes_reserve(agent):
    _, _, a = agent
    task = TASKS["FL00025"]
    base = task["baseline"]
    rec = dict(static=dict(legal=True), physical=dict(status="FAIL", metrics=base))
    status, gap, stats = a.grade(task, rec)
    assert status == "FAIL" and gap > 0 and stats["failed_rooms"] == 0
    # Remove the direct-sun constraint and impose an artificial 90% floor for this unit test.
    task = dict(task, targets={"am": 10**6, "pm": 10**6}, retain_pct=dict.fromkeys(base, 90))
    room = next(iter(base))
    m = {k: dict(v) for k, v in base.items()}
    for key in ("regular", "fine"):
        m[room][key] = base[room][key] // 2
    rec["physical"]["metrics"] = m
    _, gap, stats = a.grade(task, rec)
    assert stats["failed_rooms"] == 1
    assert gap == pytest.approx(
        100 * (1 - min(m[room][k] / base[room][k] for k in ("regular", "fine")) / 0.905)
    )


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() != 0, reason="requires Linux chroot")
def test_seeded_plan_and_python_tool(agent):
    _, run, _ = agent
    seeded = importlib.import_module("seeded")
    for tid in ["FL00025", "DRABBOTSFORD"]:
        rec = seeded.initial(TASKS[tid])
        assert rec["static"]["legal"] and rec["static"]["cost"] > 0
    assert run.sandbox.execute("answer=2+B", {"B": 4}) == {"answer": 6}
    assert "error" in run.sandbox.execute("answer=open('/etc/hosts').read()", {})
