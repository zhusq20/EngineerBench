"""Run the frozen paired evaluation. The server accepts only text, no tools or mounts."""

import argparse
import concurrent.futures as cf
import hashlib
import json
import os
import queue
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

os.environ["OPENBLAS_NUM_THREADS"] = "1"

import protocol as p
import sandbox

from edf.core import check, digest, read
from edf.retrofit import facade, judge, release, storm

MODEL = "qwen36-35b"
WEIGHTS = "d1a395809f65a43a13ad119eb4e7acdef1ac6d68120f39902c8ab96e72794a59"
HERE = Path(__file__).resolve().parent


def fingerprint(obj):
    return hashlib.sha256(p.compact(obj).encode()).hexdigest()


def request(slot, messages):
    payload = {
        "messages": messages,
        "model": MODEL,
        "temperature": 0,
        "max_tokens": p.LIMIT,
        "seed": 42,
        "stream": False,
    }
    if "Implement just the function solve" in messages[-1]["content"]:
        payload["grammar"] = (
            r'''root ::= "```python\ndef solve(O, X, B, A, T, H):\n" [^`#]+ "```"'''
        )
    url = f"http://127.0.0.1:{28730 + slot}/v1/chat/completions"
    req = urllib.request.Request(
        url, data=p.compact(payload).encode(), headers={"Content-Type": "application/json"}
    )
    for attempt in range(4):
        begin = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=420) as r:
                response = json.load(r)
            choice = response["choices"][0]
            return dict(
                prompt_sha256=fingerprint(messages),
                output=choice["message"]["content"] or "",
                finish=choice["finish_reason"],
                usage=response["usage"],
                slot=slot,
                elapsed_s=round(time.monotonic() - begin, 3),
            )
        except urllib.error.HTTPError as err:
            if err.code < 500:
                raise RuntimeError(err.read()[:400]) from err
        except (TimeoutError, urllib.error.URLError, ConnectionError):
            pass
        time.sleep(2**attempt)
    raise RuntimeError(f"Model request failed on {slot}")


def assess(t, plan, folder):
    r = judge.evaluate(t, plan, folder)
    if r["status"] == "UNVERIFIED":
        return r, dict(status=r["status"], reason=r["reason"])
    check("resources" in r, "static validation drift")
    info = dict(status=r["status"], reason=r["reason"])
    if t["domain"] == "light":
        m = r["metrics"]
        am, pm = map(sum, zip(*(facade.exposure(row) for row in m.values())))
        info.update(
            am=am,
            pm=pm,
            rooms={
                k: [
                    row["am"],
                    row["pm"],
                    round(min(row[z] * 100 / t["baseline"][k][z] for z in ("regular", "fine")), 3),
                    row["beam_error"],
                ]
                for k, row in m.items()
            },
        )
    else:
        rows = list(r["metrics"].values())[-2:]
        peak, volume = map(max, zip(*(storm.performance(x) for x in rows)))
        info.update(
            peak=peak,
            wet_volume=volume,
            flood=max(x["flood"] for row in rows for x in row.values()),
            storage=max(x["storage"] for row in rows for x in row.values()),
        )
    return r, info


def atomic(path, data):
    tmp = path.with_suffix(".pending")
    tmp.write_text(p.compact(data) + "\n", encoding="utf8")
    tmp.replace(path)


def direct_output(text):
    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError("duplicate location")
        return dict(pairs)

    try:
        return dict(
            answer=json.loads(
                text,
                object_pairs_hook=unique,
                parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)),
            )
        )
    except (ValueError, RecursionError):
        return dict(error="Expected a JSON object")


def decision(t, arm, records, r):
    code = p.source(r["output"])
    if arm == "direct":
        result = direct_output(code)
    else:
        result = sandbox.execute(code, p.inputs(t) | dict(H=p.history(records, arm)))
    plan = result.get("answer")
    static = p.inspect_plan(t, plan, result.get("error"))
    if (
        not isinstance(plan, dict)
        or any(type(v) is not str for v in plan.values())
        or len(p.compact(plan)) > 512
    ):
        plan = None
    return dict(r, source=code, plan=plan, static=static)


def run(args):
    root = args.root.resolve()
    catalog = root / release.CATALOG / "tasks.jsonl"
    seal = read(catalog.with_name("manifest.json"))
    check(
        digest(catalog) == seal["catalog_sha256"] and seal["signature"] == release.signature(),
        "judge changed",
    )
    tasks = list(map(json.loads, catalog.read_text().splitlines()))
    check(len(tasks) == len({t["id"] for t in tasks}) == 100, "expected 100 projects")
    if args.ids:
        tasks = [t for t in tasks if t["id"] in args.ids]
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    design = dict(
        model="Qwen3.6-35B-A3B-Q8_0",
        weights_sha256=WEIGHTS,
        alias=MODEL,
        server="llama.cpp 0f8f3d7",
        reasoning=False,
        temperature=0,
        seed=42,
        max_new_tokens=p.LIMIT,
        turns=p.ROUNDS,
        direct_turns=1,
        sim_feedback_opportunities=p.ROUNDS - 1,
        catalog_sha256=digest(catalog),
        ids=[t["id"] for t in tasks],
        sources={
            k: digest(HERE / k)
            for k in ("protocol.py", "sandbox.py", "python_tool.py", "run.py", "serve.sh")
        },
    )
    if (out / "protocol.json").exists():
        check(read(out / "protocol.json") == design, "run configuration changed")
    else:
        atomic(out / "protocol.json", design)
    check(sandbox.execute("answer=B", {"B": 123}) == dict(answer=123), "Python runner")
    slots = queue.Queue()
    for _ in range(args.parallel):
        for i in range(args.replicas):
            slots.put(i)
    with (
        tempfile.TemporaryDirectory(prefix="edf-eval-") as tmp,
        cf.ProcessPoolExecutor(args.jobs) as pool,
    ):
        folder = Path(tmp)
        release.prepare(root, folder)
        pool.submit(os.getpid).result()  # fork before creating the model client threads

        def trial(t, arm, records):
            path = out / t["id"] / f"{arm}-{len(records) + 1}.json"
            path.parent.mkdir(exist_ok=True)
            msgs = p.messages(t, arm, records)
            if path.exists():
                r = read(path)
                check(r["prompt_sha256"] == fingerprint(msgs), "prompt changed")
                return r
            i = slots.get()
            try:
                raw = request(i, msgs)
            finally:
                slots.put(i)
            r = decision(t, arm, records, raw)
            if r["static"]["legal"]:
                same = next((old for old in records if old["plan"] == r["plan"]), None)
                if same:
                    r.update(
                        physical=same["physical"], feedback=same["feedback"], reused=same["round"]
                    )
                else:
                    physical, feedback = pool.submit(assess, t, r["plan"], folder).result()
                    r.update(physical=physical, feedback=feedback)
            else:
                r.update(physical=None, feedback=None)
            r.update(id=t["id"], arm=arm, round=len(records) + 1)
            atomic(path, r)
            print(
                t["id"],
                arm,
                r["round"],
                r["feedback"]["status"] if r["feedback"] else "ILLEGAL",
                r["usage"]["completion_tokens"],
                flush=True,
            )
            return r

        def branch(t, arm):
            records = [read(out / t["id"] / "shared-1.json")]
            for _ in range(1, p.ROUNDS):
                records.append(trial(t, arm, records))

        with cf.ThreadPoolExecutor(max_workers=args.replicas * args.parallel + 32) as clients:
            work = [
                clients.submit(trial, t, arm, []) for t in tasks for arm in ("direct", "shared")
            ]
            for f in cf.as_completed(work):
                f.result()
            print("Common proposals frozen", flush=True)
            work = [clients.submit(branch, t, arm) for t in tasks for arm in ("code", "sim")]
            for f in cf.as_completed(work):
                f.result()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=Path.cwd())
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--replicas", type=int, default=8)
    ap.add_argument("--parallel", type=int, default=13)
    ap.add_argument("--jobs", type=int, default=16)
    ap.add_argument("--ids", nargs="+")
    run(ap.parse_args())
