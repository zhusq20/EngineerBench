"""No API keys or provider calls are needed to test the single-submission contract."""

import importlib
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def api(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "experiments/oneshot"))
    return importlib.import_module("collect"), importlib.import_module("score")


def test_fixed_public_prompts(api):
    c, _ = api
    tasks = c.catalog()
    ids = c.ordered_ids(tasks)
    assert ids == c.ordered_ids(dict(reversed(list(tasks.items()))))
    assert len(set(ids)) == len(ids) == 100
    assert sum(k.startswith("DR") for k in ids[:20]) == 4
    for t in tasks.values():
        m = c.protocol.messages(t, "direct", [])
        assert [r["role"] for r in m] == ["system", "user"]
        assert "One final submission. No tools." in m[1]["content"]
        assert "later turns" not in m[1]["content"]


def test_no_reissue_even_after_interruption(api, tmp_path, monkeypatch):
    c, _ = api
    task = c.catalog()["FL00025"]
    folder = tmp_path / task["id"]
    folder.mkdir()
    c.write_once(folder / "issued.json", {})
    monkeypatch.setattr(c, "Client", lambda *a: pytest.fail("called model again"))
    c.take(task, tmp_path, "test", "medium")
    with pytest.raises(FileExistsError):
        c.write_once(folder / "issued.json", {})


def test_client_marks_tools_reroutes_and_multiple_finals(api, monkeypatch):
    c, _ = api
    client = c.Client.__new__(c.Client)
    monkeypatch.setattr(client, "send", lambda *a: None)
    task = c.catalog()["DRTORONTO"]
    prompt = c.protocol.messages(task, "direct", [])
    first = {"method": "turn/started"}
    user = {"method": "item/completed", "params": {"item": {"type": "userMessage"}}}
    answer = {
        "method": "item/completed",
        "params": {"item": {"type": "agentMessage", "phase": "final_answer", "text": "{}"}},
    }
    last = {"method": "turn/completed", "params": {"turn": {"status": "completed"}}}
    for extra in (
        [],
        [answer],
        [{"method": "model/rerouted"}],
        [{"method": "item/started", "params": {"item": {"type": "commandExecution"}}}],
    ):
        messages = iter([first, user, *extra, answer, last])
        monkeypatch.setattr(client, "receive", lambda: next(messages))
        if extra:
            with pytest.raises(RuntimeError):
                client.answer("id", prompt, "medium")
        else:
            assert client.answer("id", prompt, "medium")["output"] == "{}"


def test_paired_and_no_repair(api, tmp_path):
    c, s = api
    tasks = c.catalog()
    tid = c.ordered_ids(tasks)[0]
    task = tasks[tid]
    row = dict(
        model=s.QWEN,
        id=tid,
        output='{"S0":"G1","S0":"G2"}',
        turns=1,
        prompt_sha256=c.fingerprint(c.protocol.messages(task, "direct", [])),
    )
    path = tmp_path / "answers.jsonl"
    path.write_text((json.dumps(row) + "\n") * 2)
    with pytest.raises(RuntimeError, match="unpaired"):
        s.read_answers(path, tasks)
    with pytest.raises(RuntimeError, match="wrong direct"):
        s.validate_answer(task, row | {"prompt_sha256": "wrong"})
    (tmp_path / "benchmarks").symlink_to(ROOT / "benchmarks")
    record, _ = s.grade((tmp_path, task, row, 0))
    assert record["status"] == "FORMAT" and "duplicate JSON key" in record["reason"]
    extra = row | {"output": 'Example\n{"S0":"G1"}'}
    assert s.grade((tmp_path, task, extra, 1))[0]["status"] == "FORMAT"


def test_water_panel_uses_original_four_once(api):
    c, s = api
    tasks = c.catalog()
    pilot = c.ordered_ids(tasks)[:20]
    extra = s.water.remaining(tasks)
    assert len(extra) == 15 and set(pilot).isdisjoint(extra)
    rows = [dict(model="one", id=tid, cost=10, status="PASS") for tid in pilot + extra]
    panels = s.summarize(rows, tasks)["one"]
    assert {k: v["PASS"] for k, v in panels.items()} == {
        "pilot20": 20,
        "additional_water": 15,
        "water": 19,
        "light": 16,
    }
