"""One independent bid per model/project, with the unchanged 8-call allowance."""

import argparse
import signal
import subprocess
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import bidding as b
import run_tools as rt
from bidding import collect, w

from edf.core import check, digest, read

MODELS = ("gpt-6.2-astra", "gpt-6.3-astra")


def panel(tasks):
    return {k: tasks[k] for k in collect.ordered_ids(tasks)[:20]}


def config(tasks):
    sources = [
        __file__,
        b.__file__,
        Path(__file__).with_name("sweep.py"),
        rt.__file__,
        w.__file__,
        collect.__file__,
        w.protocol.__file__,
        w.sandbox.__file__,
        Path(w.sandbox.__file__).with_name("python_tool.py"),
    ]
    return dict(
        ids=list(tasks),
        models=list(MODELS),
        effort=rt.EFFORT,
        calls=w.LIMIT,
        seconds=rt.SECONDS,
        panel_sha256=collect.fingerprint(tasks),
        sources={Path(p).name: digest(Path(p)) for p in sources},
    )


def trial(args):
    t, model, folder = args
    folder.mkdir(parents=True, exist_ok=True)
    if (folder / "issued.json").exists():
        return
    prompt = b.prompt(t)
    tools = w.definitions(t, "physics")
    signal.signal(signal.SIGALRM, rt.timeout)
    with tempfile.TemporaryDirectory() as blank, tempfile.TemporaryDirectory() as sim:
        bench = b.Bench(t, sim)
        client = rt.ToolClient(blank, tools)
        try:
            tid = client.start(model, rt.EFFORT, prompt)
            issued = dict(
                id=t["id"],
                model=model,
                arm="physics",
                effort=rt.EFFORT,
                prompt_sha256=collect.fingerprint(prompt),
                tools_sha256=collect.fingerprint(tools),
                session_sha256=collect.fingerprint(tid),
                issued_utc=int(time.time()),
            )
            collect.write_once(folder / "issued.json", issued)
            start = time.monotonic()
            signal.alarm(rt.SECONDS)
            with (folder / "calls.jsonl").open("x") as log:
                answer = client.solve(tid, prompt, bench, log)
            signal.alarm(0)
            row = dict(
                **issued,
                **answer,
                calls_sha256=digest(folder / "calls.jsonl"),
                seconds=round(time.monotonic() - start, 3),
            )
            collect.write_once(folder / "answer.json", row)
            print(model, t["id"], len(row["tools"]), row["seconds"], "sealed", flush=True)
        except Exception as e:
            signal.alarm(0)
            collect.write_once(
                folder / "incident.json", dict(kind=type(e).__name__, message=str(e)[:120])
            )
            print(model, t["id"], "incident", type(e).__name__, str(e)[:120], flush=True)
            raise
        finally:
            client.close()


def run(tasks, root, jobs):
    root.mkdir(exist_ok=True, parents=True)
    cfg = dict(
        config(tasks), client=subprocess.check_output(["codex", "--version"], text=True).strip()
    )
    p = root / "protocol.json"
    if not p.exists():
        collect.write_once(p, cfg)
    check(read(p) == cfg, "sampling protocol changed")
    items = [(t, m, root / m / k) for k, t in tasks.items() for m in MODELS]
    with ProcessPoolExecutor(jobs) as pool:
        list(pool.map(trial, items))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--jobs", type=int, choices=range(1, 17), default=4)
    opts = ap.parse_args()
    run(panel(b.catalog()), opts.out.resolve(), opts.jobs)
