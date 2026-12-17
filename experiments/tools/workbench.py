"""Interactive pre-submission tools. Neither tool has a path to the grading API."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "oneshot"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agents100"))
import sandbox
from collect import ROOT, protocol

from edf.retrofit import facade, release, storm

LIMIT = 8
PY = "python_calc"
SIM = "simulate"
# Keep all user code inside the existing resource-limited, unprivileged subprocess.
WRAP = """
import io, contextlib
log = io.StringIO()
with contextlib.redirect_stdout(log):
    exec(program, globals())
globals().pop("solve", None)
answer = dict(stdout=log.getvalue()[:3000], value=globals().get("answer"))
"""


def schema(name, desc, arg, value):
    return dict(
        type="function",
        name=name,
        description=desc,
        deferLoading=False,
        inputSchema=dict(
            type="object", properties={arg: value}, required=[arg], additionalProperties=False
        ),
    )


def definitions(task, arm):
    desc = (
        "Run offline Python 3.10 in a fresh process. Use print or set answer to a JSON value. "
        "O[k][code]=[cost, area_m2], X[k]=dict of the listed measurements, B, A, T as in "
        "the brief. P lists your prior Python results (stdout and value). "
        "Preloaded math, itertools, collections, statistics, json, random, functools. "
        "No files, network, numpy or pip. 4 CPU seconds, 512 MiB, 3000 printed characters, "
        "4096 bytes total result. Variables do not persist."
    )
    if arm == "physics":
        desc += " M is a list of your prior simulator runs, each a dict with plan and readings."
    tools = [schema(PY, desc, "code", dict(type="string"))]
    if arm == "physics":
        raw = (
            "Radiance for each independent window gives annual am/pm direct sun counts, "
            "beam_error and regular daylight hours (sensor-hours; 3 reflections, 3072 samples). "
            "Fine daylight counts are not returned."
            if task["domain"] == "light"
            else "SWMM with maximum step 1 s gives peak L/s, volume m3, flood and final storage "
            "for the burst and wet storms."
        )
        tools.append(
            schema(
                SIM,
                "Run an offline engineering simulation on one proposed configuration. "
                "Choose one listed code per location, including none. No grading, "
                "budget check or diagnoses. " + raw,
                "plan",
                dict(
                    type="object",
                    properties={
                        k: dict(type="string", enum=list(menu))
                        for k, menu in task["options"].items()
                    },
                    required=list(task["options"]),
                    additionalProperties=False,
                ),
            )
        )
    return tools


def prompt(task, arm):
    names = "python_calc" if arm == "python" else "python_calc and simulate"
    text = protocol.brief(task) + (
        f"\nYou can use {names} while working. You have up to {LIMIT} tool calls total. "
        "Use tools as you see fit. No grader access. One final submission. "
        "Output ONLY a JSON object mapping every location to its chosen code."
    )
    return [dict(role="system", content=protocol.SYSTEM), dict(role="user", content=text)]


class Workbench:
    def __init__(self, task, arm, folder):
        self.t, self.arm, self.folder = task, arm, Path(folder)
        self.python, self.sims, self.cache = [], [], {}
        self.calls = 0

    def measure(self, plan):
        t = self.t
        if t["domain"] == "water":
            rows = storm.simulate(t["site"], t["options"], plan, "1", self.folder)
            return {
                ev: {k: r[k] for k in ("peak", "volume", "flood", "storage")}
                for ev, r in rows.items()
            }
        if not self.cache:
            release.prepare(ROOT, self.folder)
        measurements = {}
        for k, c in plan.items():
            if (k, c) not in self.cache:
                row = facade.measure(t["rooms"][k], c, self.folder)
                self.cache[k, c] = {key: row[key] for key in ("am", "pm", "beam_error", "regular")}
            measurements[k] = self.cache[k, c]
        return measurements

    def call(self, name, args):
        self.calls += 1
        if self.calls > LIMIT:
            return dict(error="Tool allowance exhausted. Submit your final JSON.")
        if name == PY and isinstance(args.get("code"), str):
            variables = protocol.inputs(self.t) | dict(P=self.python, program=args["code"])
            if self.arm == "physics":
                variables["M"] = self.sims
            out = sandbox.execute(WRAP, variables)
            result = out.get("answer", out)
            if not isinstance(result, dict):
                return dict(error="Invalid tool output")
            self.python.append(result)
            return result
        if name == SIM and self.arm == "physics":
            plan = args.get("plan")
            choices = self.t["options"]
            if (
                not isinstance(plan, dict)
                or plan.keys() != choices.keys()
                or any(not isinstance(v, str) or v not in choices[k] for k, v in plan.items())
            ):
                return dict(error="Expected one listed product per location")
            result = self.measure(plan)
            self.sims.append(dict(plan=plan, readings=result))
            return result
        return dict(error="Invalid tool call")
