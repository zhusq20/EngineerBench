"""Offline integration checks. Run edf build first to enable them."""

import shutil
from pathlib import Path

import pytest

from edf import factory, generate, physics
from edf.core import read

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("domain", ["water", "light"])
def test_generated_tasks(domain):
    path = ROOT / "build" / "private" / f"{domain}.json"
    if not path.exists():
        pytest.skip("run edf build to test generated bundles")
    folder = ROOT / "data" / "prepared" / domain
    controls = read(path)
    cases = list(generate.qualify(domain, folder, controls))
    assert [t["id"] for t, _ in cases] == list(factory.DOMAINS[domain])
    for generated, evidence in cases:
        tid = generated["id"]
        card, prepared = factory.inspect(ROOT, tid)
        assert prepared == folder
        assert all(card[k] == v for k, v in generated.items())
        bundle = ROOT / "build" / "tasks" / tid
        assert {f.name for f in bundle.iterdir()} == {"task.json", "TASK.md", *card["inputs"]}
        assert set(v["status"] for v in evidence["tests"].values()) == {"PASS", "FAIL"}
        for name in ("witness", "counterexample"):
            plan = read(ROOT / "build" / "private" / tid / (name + ".json"))
            assert plan == evidence[name]
            physics.adapter(domain).validate(folder, plan, card["rules"])


def test_modified_public_input_stops_verification(tmp_path):
    if not (ROOT / "build/tasks/R1").exists():
        pytest.skip("run edf build first")
    for name in ["tasks/R1", "private/R1"]:
        shutil.copytree(ROOT / "build" / name, tmp_path / "build" / name)
    (tmp_path / "build/tasks/R1/eligible.csv").write_text("changed")
    result, _ = factory.verify(tmp_path, "R1", ROOT / "examples/rain.json")
    assert result["status"] == "INVALID" and "qualified inputs" in result["reason"]
