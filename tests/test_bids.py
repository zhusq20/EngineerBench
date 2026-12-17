"""Competitive bids, completely offline. No model calls or execution of submitted code."""

import importlib
import itertools
import json
import random
from pathlib import Path

import pytest

from edf.core import digest, read
from edf.retrofit import audit, facade

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def api(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "experiments/bids"))
    return importlib.import_module("evaluate_bids")


def test_cheaper_only_matters_after_passing(api):
    def result(price=None, status="PASS"):
        return dict(id="FL00040", task_sha256="same", status=status, bid=price)

    a, c, fail, unknown = (
        result(100),
        result(101),
        result(status="FAIL"),
        result(status="UNVERIFIED"),
    )
    assert api.head_to_head(a, c, 1) == "cheaper_win"
    assert api.head_to_head(a, c, 2) == "tie"
    assert api.head_to_head(a, a) == "tie"
    assert api.head_to_head(fail, a) == "only_pass_loss"
    assert api.head_to_head(c, fail) == "only_pass_win"
    assert api.head_to_head(fail, fail) == "both_failed"
    assert api.head_to_head(unknown, fail) == "excluded"
    assert api.paired([(a, c)] * 6 + [(unknown, c), (a, a)])["sign_p"] == 1 / 32
    with pytest.raises(RuntimeError):
        api.head_to_head(result(status="INVALID"), c)
    with pytest.raises(RuntimeError):
        api.head_to_head(dict(a, task_sha256="different"), c)


def test_exact_price_against_brute_force(api):
    optimum = importlib.import_module("frontier").optimum
    rng = random.Random(31)
    for _ in range(25):
        keys = "abcd"
        table = {}
        for k in keys:
            table[k] = {}
            for c in ["none", "am", "pm", "both", "dark"]:
                x, y = (10, 10) if c == "none" else (rng.randrange(11), rng.randrange(11))
                lux = 850 if c == "dark" else 1000
                table[k][c] = dict(
                    am=x, pm=y, sun=x + y, regular=lux, fine=lux, beam_error=rng.randrange(2)
                )
        t = dict(
            domain="light",
            baseline={k: table[k]["none"] for k in keys},
            budget=17,
            options={
                k: {c: dict(cost=0 if c == "none" else rng.randint(1, 9), area=0) for c in table[k]}
                for k in keys
            },
            retain_pct=dict.fromkeys(keys, 92),
            targets=dict(am=rng.randint(8, 42), pm=rng.randint(8, 42)),
        )
        costs = []
        for choices in itertools.product(*t["options"].values()):
            plan = dict(zip(keys, choices))
            cost = sum(t["options"][k][c]["cost"] for k, c in plan.items())
            if cost <= t["budget"] and audit.optical_table(t, plan, table)["status"] == "PASS":
                costs.append(cost)
        if costs:
            value, plan = optimum(t, table)
            assert value == min(costs)
            assert audit.optical_table(t, plan, table)["status"] == "PASS"
        else:
            with pytest.raises(RuntimeError, match="no compliant"):
                optimum(t, table)


def test_no_replacement_of_original_projects(api):
    original = api.collect.catalog()
    tasks = api.b.catalog()
    assert tasks.keys() == original.keys()
    assert len(api.b.SHADES) == 50
    assert all(api.b.SHADES[c] == p for c, p in facade.PRODUCTS.items())
    assert "B30" not in facade.PRODUCTS
    for k, t in tasks.items():
        old = original[k]
        assert dict(t, options=old["options"]) == old
        if t["domain"] == "water":
            assert t == old
            continue
        for window, menu in t["options"].items():
            assert all(menu[c] == p for c, p in old["options"][window].items())
        text = api.b.prompt(t)[1]["content"]
        assert api.b.OBJECTIVE in text and "8 tool calls total" in text
        assert "custom_min" not in text and "stock_min" not in text


def test_fresh_bid_uses_held_back_setting(api, monkeypatch, tmp_path):
    b = api.b
    t = api.collect.catalog()["FL00040"]
    plan = dict.fromkeys(t["rooms"], "none")
    path = tmp_path / "bid.json"
    path.write_text(json.dumps(plan))
    monkeypatch.setattr(b.release, "prepare", lambda *args: None)

    def fake(*args):
        return dict(am=0, pm=0, sun=0, beam_error=0, regular=32850, fine=0)

    monkeypatch.setattr(b, "measure", fake)
    bench = b.Bench(t, tmp_path)
    trial = bench.call(api.w.SIM, dict(plan=plan))
    assert all(set(row) == {"am", "pm", "regular", "beam_error"} for row in trial.values())
    assert b.verify(t, path, tmp_path / "unresolved")["status"] == "UNVERIFIED"
    monkeypatch.setattr(b, "measure", lambda *args: dict(fake(), regular=0))
    r = b.verify(t, path, tmp_path / "fail")
    assert r["status"] == "FAIL" and r["bid"] is None
    path.write_text('{"W1":"none","W1":"none"}')
    assert "duplicate" in b.verify(t, path, tmp_path / "duplicate")["reason"]
    monkeypatch.setattr(b, "measure", lambda *args: 1 / 0)
    path.write_text(json.dumps(plan))
    assert b.verify(t, path, tmp_path / "crash")["status"] == "INVALID"


def test_published_panel(api):
    folder = ROOT / "reports/bids"
    spec = read(folder / "protocol.json")
    tasks = api.sample.panel(api.b.catalog())
    assert spec == dict(api.sample.config(tasks), client=spec["client"])
    rows = list(map(json.loads, (folder / "answers.jsonl").read_text().splitlines()))
    missing = any("incident" in r for r in rows)
    api.validate(tasks, rows, allow_incidents=missing)
    if missing:
        with pytest.raises(RuntimeError, match="missing answer"):
            api.validate(tasks, rows)
    for bad in (rows[:-1], rows + [rows[0]], [dict(rows[0], tools=["shell"])] + rows[1:]):
        with pytest.raises(RuntimeError):
            api.validate(tasks, bad, allow_incidents=missing)
    summary = read(folder / "summary.json")
    for name in ("answers", "controls", "certificates"):
        suffix = ".json" if name == "certificates" else ".jsonl"
        assert summary[name + "_sha256"] == digest(folder / (name + suffix))
    assert summary["tasks_sha256"] == api.collect.fingerprint(api.b.catalog())


def test_transport_interruptions_are_not_engineering_failures(api, tmp_path):
    task = api.collect.catalog()["DRTORONTO"]
    record = api.grade(
        (task, dict(incident=dict(kind="TimeoutError"), model="offline"), tmp_path / "lost")
    )
    assert record["status"] == "MISSING" and record["bid"] is None
    other = dict(record, status="PASS", bid=12000)
    summary = api.paired([(record, other)])
    assert summary["details"] == {"missing": 1} and summary["decided"] == 0
    assert not (tmp_path / "lost" / "submission.json").exists()


def test_controls_and_model_replay_share_the_same_minima(api):
    import csv

    folder = ROOT / "reports/bids"
    prices = read(folder / "certificates.json")
    with (folder / "projects.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 321
    refs = {r["id"]: r for r in rows if r["model"] == "reference"}
    assert len(refs) == len(prices) == 81
    for row in rows:
        assert (row["status"] == "PASS") == bool(row["bid"])
        if row["domain"] == "light":
            floor = prices[row["id"]]["custom_min"]
            assert floor <= prices[row["id"]]["stock_min"]
            assert int(refs[row["id"]]["bid"]) == floor == int(row["minimum"])
            if row["bid"]:
                assert int(row["bid"]) >= floor
        else:
            assert row["minimum"] == row["excess_pct"] == ""


def test_followup_excludes_pilot_and_uses_only_controls(api, tmp_path):
    import csv

    reserve = importlib.import_module("reserve")
    tasks = api.b.catalog()
    with (api.REPORT / "projects.csv").open() as f:
        rows = [r for r in csv.DictReader(f) if r["model"] in {"custom7", "calibrated"}]
    path = tmp_path / "controls.csv"
    api.write_csv(path, rows)
    subset = reserve.select(tasks, path)
    assert len(subset) == 21 and not (set(subset) & set(api.sample.panel(tasks)))
    assert reserve.manifest(subset) == read(reserve.MANIFEST)
    assert sum(t["domain"] == "light" for t in subset.values()) == 19


def test_reserve_publication_matches_original_conditions(api):
    import csv

    reserve = importlib.import_module("reserve")
    comparison = importlib.import_module("compare_panels")
    folder = api.REPORT / "reserve21"
    tasks = reserve.panel(api.b.catalog())
    spec = read(folder / "protocol.json")
    assert spec == dict(api.sample.config(tasks), client=spec["client"])
    answers = list(map(json.loads, (folder / "answers.jsonl").read_text().splitlines()))
    api.validate(tasks, answers)
    assert len(answers) == 42
    old = list(map(json.loads, (api.REPORT / "answers.jsonl").read_text().splitlines()))
    assert len({r["session_sha256"] for r in answers + old}) == len(answers) + len(old)
    summary = read(folder / "summary.json")
    assert digest(folder / "answers.jsonl") == summary["answers_sha256"]
    for name, suffix in [("controls", ".jsonl"), ("certificates", ".json")]:
        assert digest(api.REPORT / (name + suffix)) == summary[name + "_sha256"]
    with (folder / "probes.csv").open() as f:
        probes = list(csv.DictReader(f))
    assert len(probes) == len(answers)
    for p, r in zip(probes, answers, strict=True):
        assert (p["model"], p["id"]) == (r["model"], r["id"])
        allowed = r["tools"][: api.w.LIMIT]
        assert int(p["python_calls"]) == allowed.count(api.w.PY)
        assert 0 <= allowed.count(api.w.SIM) - int(p["successful_simulations"]) <= r["errors"]
    comparison_rows = comparison.compare(api.REPORT, folder)
    with (folder / "comparison.csv").open() as f:
        assert list(csv.DictReader(f)) == [
            {k: str(v) if v is not None else "" for k, v in r.items()} for r in comparison_rows
        ]
    for r in comparison_rows:
        assert r["first_wins"] + r["second_wins"] == r["total_decided"]
        assert r["total_decided"] + r["price_ties"] + r["both_fail"] + r["excluded"] == r["sites"]
