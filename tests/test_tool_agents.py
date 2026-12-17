"""Contract tests with no live model calls."""

import importlib
import io
import json
import os
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def api(monkeypatch):
    for folder in ("agents100", "oneshot", "tools"):
        monkeypatch.syspath_prepend(str(ROOT / "experiments" / folder))
    return importlib.import_module("assess")


def test_same_input_and_public_tools(api):
    w = api.w
    for task in api.collect.catalog().values():
        direct = w.protocol.messages(task, "direct", [])
        for arm in ("python", "physics"):
            prompt = w.prompt(task, arm)
            assert prompt[0] == direct[0]
            assert (
                prompt[1]["content"].split("\nYou can use")[0]
                == direct[1]["content"].split("\nOne final")[0]
            )
            assert "One final submission." in prompt[1]["content"]
            names = [t["name"] for t in w.definitions(task, arm)]
            assert names == ([w.PY] if arm == "python" else [w.PY, w.SIM])


def test_budget_and_simulation_boundary(api, tmp_path, monkeypatch):
    w = api.w
    t = api.collect.catalog()["DRTORONTO"]
    call_count = []

    def fake(site, options, plan, step, folder):
        call_count.append(step)
        return t["baseline"]["1"]

    monkeypatch.setattr(w.storm, "simulate", fake)

    def forbidden(*args):
        pytest.fail("formal evaluator called")

    monkeypatch.setattr(w.release, "verify", forbidden)
    dry = w.Workbench(t, "python", tmp_path)
    both = w.Workbench(t, "physics", tmp_path)
    plan = dict.fromkeys(t["options"], "none")
    assert "error" in dry.call(w.SIM, {"plan": plan})
    assert "error" in both.call(w.SIM, {"plan": {}})
    for _ in range(w.LIMIT - 1):
        r = both.call(w.SIM, {"plan": plan})
        assert set(r) == {"burst", "wet"}
        assert set(r["burst"]) == {"peak", "volume", "flood", "storage"}
    assert both.call(w.SIM, {"plan": plan})["error"].startswith("Tool allowance exhausted")
    assert call_count == ["1"] * (w.LIMIT - 1)


def test_light_tool_exposes_only_one_resolution(api, tmp_path, monkeypatch):
    w = api.w
    t = api.collect.catalog()["FL00040"]
    fake = {id(room): t["baseline"][k] for k, room in t["rooms"].items()}
    monkeypatch.setattr(w.release, "prepare", lambda *args: None)
    monkeypatch.setattr(w.facade, "measure", lambda room, c, f: fake[id(room)])
    bench = w.Workbench(t, "physics", tmp_path)
    r = bench.call(w.SIM, {"plan": dict.fromkeys(t["options"], "none")})
    assert len(r) == 8
    assert all(set(o) == {"am", "pm", "regular", "beam_error"} for o in r.values())


@pytest.mark.skipif(
    os.geteuid() != 0 or not Path("/proc").exists(),
    reason="requires Linux privileged isolation worker",
)
def test_actual_python_only_sees_scratch_inputs(api):
    w = api.w
    task = api.collect.catalog()["DRTORONTO"]
    with tempfile.TemporaryDirectory() as d:
        calc = w.Workbench(task, "python", d)
        assert calc.call(w.PY, {"code": "answer = B"})["value"] == task["budget"]
        assert calc.call(w.PY, {"code": "print(P[0]['value'])"})["stdout"] == f"{task['budget']}\n"
        for cmd in ("print(M)", "open('/etc/passwd')", "import socket; socket.socket()"):
            assert "error" in calc.call(w.PY, {"code": cmd})


def test_no_output_until_final(api, tmp_path, monkeypatch):
    w = api.w
    c = api.rt.ToolClient.__new__(api.rt.ToolClient)
    t = api.collect.catalog()["DRTORONTO"]
    c.tools = w.definitions(t, "python")
    first = {"method": "turn/started"}
    user = {"method": "item/completed", "params": {"item": {"type": "userMessage"}}}
    last = {"method": "turn/completed", "params": {"turn": {"status": "completed"}}}
    final = {
        "method": "item/completed",
        "params": {"item": {"type": "agentMessage", "text": "{}", "phase": "final_answer"}},
    }
    monkeypatch.setattr(c, "send", lambda *args: None)
    for extra in (
        [],
        [final],
        [{"method": "model/rerouted"}],
        [{"method": "item/started", "params": {"item": {"type": "commandExecution"}}}],
    ):
        messages = [first, user, *extra, final, last]
        c.proc = type(
            "Proc", (), {"stdout": io.StringIO("".join(json.dumps(x) + "\n" for x in messages))}
        )
        args = ("abc", w.prompt(t, "python"), w.Workbench(t, "python", tmp_path), io.StringIO())
        if extra:
            with pytest.raises(RuntimeError):
                c.solve(*args)
        else:
            assert c.solve(*args)["output"] == "{}"


def test_pair_counts_do_not_drop_unused_tools_or_failures(api):
    r = []
    for i, (a, b) in enumerate(
        [
            ("PASS", "PASS"),
            ("PASS", "FAIL"),
            ("FORMAT", "PASS"),
            ("FAIL", "BUDGET"),
            ("UNVERIFIED", "PASS"),
        ]
    ):
        r.extend([dict(arm="a", id=i, status=a), dict(arm="b", id=i, status=b)])
    assert api.paired(r, "a", "b") == dict(both=1, new_only=1, old_only=1, neither=1, excluded=1)


def test_recombination_needs_same_location(api):
    compare = importlib.import_module("design_use").classify
    a = {"a": "H35", "b": "H35"}
    b = {"a": "B15", "b": "B15"}
    t = dict(domain="light", options=a)
    assert compare(t, a, [a, b]) == "whole_design"
    c = {"a": "H35", "b": "B15"}
    assert compare(t, c, [a, b]) == "known_window_options"
    assert compare(t, c, [a, {"a": "B15", "b": "none"}]) == "new_window_option"
    assert compare(dict(domain="water"), c, [a, b]) == "new_network"


def test_control_uses_just_readings_and_budget(api):
    control = importlib.import_module("window_control")
    # Either window can be treated. Only the second improves both periods.
    base = dict(am=10, pm=10, regular=1000, retain=90)
    env = dict(
        O={k: {"H35": [1, 2]} for k in ("a", "b")},
        X={"a": base, "b": base},
        T=dict(am=15, pm=15),
        B=1,
        M=[
            dict(
                plan={"a": "H35", "b": "H35"},
                readings={
                    "a": dict(am=0, pm=10, regular=950, beam_error=0),
                    "b": dict(am=4, pm=4, regular=950, beam_error=0),
                },
            )
        ],
    )
    exec(control.SEARCH, env)
    assert env["answer"] == {"a": "none", "b": "H35"}
