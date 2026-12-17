"""Collect one final JSON answer per isolated text-only model session. Never grade here."""

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from edf.core import check, digest, read
from edf.retrofit import release

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent / "agents100"))
import protocol  # noqa: E402

DISABLED = """multi_agent multi_agent_v2 shell_tool unified_exec apps plugins
browser_use computer_use image_generation hooks memories shell_snapshot
daemon_auto_start skill_mcp_dependency_install""".split()
SEED = "EngineerBench-retrofit100-oneshot-v1"


def fingerprint(value):
    return hashlib.sha256(protocol.compact(value).encode()).hexdigest()


def catalog():
    path = ROOT / release.CATALOG / "tasks.jsonl"
    seal = read(path.with_name("manifest.json"))
    check(digest(path) == seal["catalog_sha256"], "changed catalog")
    check(release.signature() == seal["signature"], "changed verifier")
    return {t["id"]: t for t in map(json.loads, path.read_text().splitlines())}


def ordered_ids(tasks):
    # Five blocks, each with a fixed approximately proportional domain mix.
    ids = []
    for domain in ("water", "light"):
        group = [k for k, t in tasks.items() if t["domain"] == domain]
        ids.append(sorted(group, key=lambda k: fingerprint([SEED, k])))
    water, light = ids
    check((len(water), len(light)) == (19, 81), "expected 100 projects")
    order = []
    for i in range(20):
        if i < len(water):
            order.append(water[i])
        order.extend(light[i * 4 : i * 4 + 4])
    return order + light[80:]


def write_once(path, value):
    with path.open("x", encoding="utf8") as f:
        print(protocol.compact(value), file=f)


class Client:
    """Local stdio client. Use only the current authenticated CLI's model provider."""

    def __init__(self, tmp):
        self.tmp = tmp
        cmd = ["codex", "app-server", "--stdio"]
        for cfg in (
            "web_search=disabled",
            "project_doc_max_bytes=0",
            "approval_policy=never",
            "mcp_servers={}",
        ):
            cmd += ["-c", cfg]
        for flag in DISABLED:
            cmd += ["--disable", flag]
        self.proc = subprocess.Popen(
            cmd,
            cwd=tmp,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        self.seq = 0

    def close(self):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=6)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()

    def send(self, method, params, request=True):
        message = dict(method=method, params=params)
        if request:
            self.seq += 1
            message["id"] = self.seq
        self.proc.stdin.write(protocol.compact(message) + "\n")
        self.proc.stdin.flush()

    def receive(self):
        line = self.proc.stdout.readline()
        check(line, "client closed")
        msg = json.loads(line)
        check("method" not in msg or "id" not in msg, "unexpected tool or permission request")
        return msg

    def rpc(self, method, params):
        self.send(method, params)
        while True:
            msg = self.receive()
            if msg.get("id") == self.seq:
                check("result" in msg, f"{method} rejected")
                return msg["result"]

    def start(self, model, effort, prompt):
        self.rpc(
            "initialize",
            dict(
                clientInfo=dict(name="engineerbench", version="0.1.0"),
                capabilities=dict(experimentalApi=True),
            ),
        )
        self.send("initialized", {}, request=False)
        started = self.rpc(
            "thread/start",
            dict(
                ephemeral=True,
                model=model,
                allowProviderModelFallback=False,
                approvalPolicy="never",
                sandbox="read-only",
                cwd=self.tmp,
                environments=[],
                dynamicTools=[],
                baseInstructions=prompt[0]["content"],
                config=dict(model_reasoning_effort=effort, web_search="disabled"),
            ),
        )
        check(
            started["model"] == model and started["reasoningEffort"] == effort,
            "wrong model or effort",
        )
        check(
            started["modelProvider"] == "openai" and not started.get("instructionSources"),
            "unexpected provider or project instructions",
        )
        check(
            started["sandbox"] == dict(type="readOnly", networkAccess=False), "unexpected sandbox"
        )
        return started["thread"]["id"]

    def answer(self, tid, prompt, effort):
        self.send(
            "turn/start",
            dict(
                threadId=tid,
                effort=effort,
                input=[dict(type="text", text=prompt[1]["content"], text_elements=[])],
            ),
        )
        items, finals, usage = [], [], None
        started = 0
        while True:
            msg = self.receive()
            method, p = msg.get("method"), msg.get("params", {})
            if "id" in msg:
                check(msg["id"] == self.seq and "result" in msg, "turn request rejected")
                continue
            if p.get("threadId") not in (None, tid):
                continue
            if method == "model/rerouted":
                raise RuntimeError("model changed")
            if method == "turn/started":
                started += 1
            if method in ("item/started", "item/completed"):
                item = p["item"]
                check(
                    item["type"] in ("userMessage", "agentMessage", "reasoning"),
                    "unexpected non-text activity",
                )
                if method == "item/completed":
                    items.append(item["type"])
                    if item["type"] == "agentMessage" and item.get("phase") == "final_answer":
                        finals.append(item["text"])
            if method == "thread/tokenUsage/updated":
                usage = p["tokenUsage"]["total"]
            if method == "turn/completed":
                check(p["turn"]["status"] == "completed" and started == 1, "turn incomplete")
                check(items.count("userMessage") == 1 and len(finals) <= 1, "ambiguous response")
                return dict(
                    output=finals[0] if finals else "",
                    usage=usage,
                    items=items,
                    turns=started,
                    final_messages=len(finals),
                )


def take(task, out, model, effort):
    key = task["id"]
    dest = out / key
    if (dest / "issued.json").exists():
        print(key, "already issued", flush=True)
        return
    dest.mkdir(exist_ok=True)
    prompt = protocol.messages(task, "direct", [])
    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="eb-empty-") as tmp:
        c = Client(tmp)
        try:
            tid = c.start(model, effort, prompt)
            issued = dict(
                id=key,
                model=model,
                effort=effort,
                prompt_sha256=fingerprint(prompt),
                session_sha256=fingerprint(tid),
                issued_utc=int(time.time()),
            )
            write_once(dest / "issued.json", issued)
            res = c.answer(tid, prompt, effort)
            record = dict(**issued, **res, seconds=round(time.monotonic() - start, 3))
            write_once(dest / "answer.json", record)
            print(
                key,
                "sealed",
                record["seconds"],
                (res["usage"] or {}).get("outputTokens"),
                flush=True,
            )
        except Exception as e:
            if (dest / "issued.json").exists():
                write_once(dest / "incident.json", dict(error=type(e).__name__, note=str(e)[:100]))
            raise
        finally:
            c.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--effort", default="medium")
    ap.add_argument("--jobs", type=int, default=3, choices=range(1, 9))
    ap.add_argument("--limit", type=int, default=100, choices=range(1, 101))
    args = ap.parse_args()
    tasks = catalog()
    ids = ordered_ids(tasks)
    out = args.out.resolve()
    out.mkdir(exist_ok=True, parents=True)
    spec = dict(
        model=args.model,
        effort=args.effort,
        ids=ids,
        seed=SEED,
        arm="direct",
        catalog_sha256=digest(ROOT / release.CATALOG / "tasks.jsonl"),
        prompt_source=digest(Path(protocol.__file__)),
        collector=digest(Path(__file__)),
        client=subprocess.check_output(["codex", "--version"], text=True).strip(),
    )
    if not (out / "protocol.json").exists():
        write_once(out / "protocol.json", spec)
    check(read(out / "protocol.json") == spec, "run configuration changed")
    ids = [k for k in ids[: args.limit] if not (out / k / "issued.json").exists()]
    for i in range(0, len(ids), args.jobs):
        with ThreadPoolExecutor(args.jobs) as pool:
            list(
                pool.map(
                    lambda k: take(tasks[k], out, args.model, args.effort), ids[i : i + args.jobs]
                )
            )


if __name__ == "__main__":
    main()
