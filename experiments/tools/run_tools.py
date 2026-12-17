"""One independent client turn with dynamic tool calls. The verifier runs only offline."""

import argparse
import json
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "oneshot"))

import collect
import workbench as w
from collect import fingerprint, write_once

from edf.core import check, digest, read

MODEL = "gpt-6.2-astra"
EFFORT = "medium"
SECONDS = 900


class ToolClient(collect.Client):
    def __init__(self, folder, tools):
        super().__init__(folder)
        self.tools = tools

    def rpc(self, method, params):
        if method == "thread/start":
            params["dynamicTools"] = self.tools
        return super().rpc(method, params)

    def respond(self, req, result):
        text = w.protocol.compact(result)
        reply = dict(
            id=req["id"],
            result=dict(
                success="error" not in result, contentItems=[dict(type="inputText", text=text)]
            ),
        )
        self.proc.stdin.write(w.protocol.compact(reply) + "\n")
        self.proc.stdin.flush()

    def solve(self, tid, prompt, bench, log):
        self.send(
            "turn/start",
            dict(
                threadId=tid,
                effort=EFFORT,
                input=[dict(type="text", text=prompt[1]["content"], text_elements=[])],
            ),
        )
        turns, types, finals, ids, tool_names, usage = 0, [], [], set(), [], None
        while line := self.proc.stdout.readline():
            msg = json.loads(line)
            method, p = msg.get("method"), msg.get("params", {})
            if "id" in msg and method:
                check(
                    method == "item/tool/call" and p["threadId"] == tid and not finals,
                    "unexpected server request",
                )
                check(
                    p["tool"] in {t["name"] for t in self.tools} and p["callId"] not in ids,
                    "unexpected or duplicate tool",
                )
                ids.add(p["callId"])
                args = p["arguments"]
                result = bench.call(p["tool"], args)
                trace = dict(tool=p["tool"], arguments=args, result=result, index=bench.calls)
                print(w.protocol.compact(trace), file=log, flush=True)
                self.respond(msg, result)
                continue
            if "id" in msg:
                check(msg["id"] == self.seq and "result" in msg, "turn rejected")
                continue
            if p.get("threadId") not in (tid, None):
                continue
            check(method != "model/rerouted", "model switched")
            if method == "turn/started":
                turns += 1
            if method in ("item/started", "item/completed"):
                item = p["item"]
                check(
                    item["type"] in {"userMessage", "agentMessage", "reasoning", "dynamicToolCall"},
                    "unapproved tool activity",
                )
                if method == "item/completed":
                    types.append(item["type"])
                    if item["type"] == "dynamicToolCall":
                        tool_names.append(item["tool"])
                    if item["type"] == "agentMessage" and item.get("phase") == "final_answer":
                        finals.append(item["text"])
            if method == "thread/tokenUsage/updated":
                usage = p["tokenUsage"]["total"]
            if method == "turn/completed":
                check(p["turn"]["status"] == "completed" and turns == 1, "turn incomplete")
                check(types.count("userMessage") == 1 and len(finals) <= 1, "multiple submissions")
                check(len(tool_names) == len(ids), "incomplete tool log")
                return dict(
                    output=finals[0] if finals else "",
                    turns=turns,
                    usage=usage,
                    final_messages=len(finals),
                    tools=tool_names,
                )
        raise RuntimeError("connection closed")


def timeout(signum, frame):
    raise TimeoutError("time limit")


def trial(args):
    task, arm, dest = args
    key = task["id"]
    folder = dest / arm / key
    folder.mkdir(exist_ok=True, parents=True)
    if (folder / "issued.json").exists():
        return
    prompt = w.prompt(task, arm)
    tools = w.definitions(task, arm)
    signal.signal(signal.SIGALRM, timeout)
    with tempfile.TemporaryDirectory() as blank, tempfile.TemporaryDirectory() as sim:
        bench = w.Workbench(task, arm, sim)
        client = ToolClient(blank, tools)
        try:
            tid = client.start(MODEL, EFFORT, prompt)
            issued = dict(
                id=key,
                model=MODEL,
                arm=arm,
                effort=EFFORT,
                prompt_sha256=fingerprint(prompt),
                tools_sha256=fingerprint(tools),
                session_sha256=fingerprint(tid),
                issued_utc=int(time.time()),
            )
            write_once(folder / "issued.json", issued)
            begin = time.monotonic()
            signal.alarm(SECONDS)
            with (folder / "calls.jsonl").open("x") as log:
                answer = client.solve(tid, prompt, bench, log)
            signal.alarm(0)
            row = dict(
                **issued,
                **answer,
                calls_sha256=digest(folder / "calls.jsonl"),
                seconds=round(time.monotonic() - begin, 3),
            )
            write_once(folder / "answer.json", row)
            print(arm, key, len(row["tools"]), row["seconds"], "sealed", flush=True)
        except Exception as e:
            signal.alarm(0)
            if (folder / "issued.json").exists():
                write_once(
                    folder / "incident.json", dict(kind=type(e).__name__, message=str(e)[:120])
                )
            print(arm, key, "incident", type(e).__name__, str(e)[:120], flush=True)
            raise
        finally:
            client.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--jobs", type=int, default=3, choices=range(1, 17))
    ap.add_argument("--limit", type=int, default=20, choices=range(1, 21))
    args = ap.parse_args()
    tasks = collect.catalog()
    ids = collect.ordered_ids(tasks)[:20]
    root = args.out.resolve()
    root.mkdir(exist_ok=True, parents=True)
    files = [
        __file__,
        w.__file__,
        collect.__file__,
        w.protocol.__file__,
        w.sandbox.__file__,
        Path(w.sandbox.__file__).with_name("python_tool.py"),
    ]
    cfg = dict(
        ids=ids,
        model=MODEL,
        effort=EFFORT,
        arms=["python", "physics"],
        calls=w.LIMIT,
        seconds=SECONDS,
        sources={Path(p).name: digest(Path(p)) for p in files},
        client=subprocess.check_output(["codex", "--version"], text=True).strip(),
        catalog=digest(w.ROOT / w.release.CATALOG / "tasks.jsonl"),
    )
    spec = root / "protocol.json"
    if not spec.exists():
        write_once(spec, cfg)
    check(read(spec) == cfg, "protocol changed")
    items = [
        (tasks[k], arm, root)
        for k in ids[: args.limit]
        for arm in cfg["arms"]
        if not (root / arm / k / "issued.json").exists()
    ]
    with ProcessPoolExecutor(args.jobs) as pool:
        list(pool.map(trial, items))


if __name__ == "__main__":
    main()
