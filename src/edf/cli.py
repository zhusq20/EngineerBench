"""Entry point for the two domain adapters."""

import argparse
import os
from pathlib import Path

from .core import fetch
from .factory import DOMAINS, build, verify


def main():
    p = argparse.ArgumentParser(prog="edf")
    p.add_argument(
        "--root", type=Path, default=Path.cwd(), help="project data and output directory"
    )
    subs = p.add_subparsers(dest="action", required=True)
    for name in ("fetch", "build"):
        sub = subs.add_parser(name)
        sub.add_argument("--domain", choices=["all", *DOMAINS], default="all")
        if name == "build":
            sub.add_argument("--jobs", type=int, default=2, choices=range(1, 9))
            sub.add_argument(
                "--fresh", action="store_true", help="recompile the models and rerun all controls"
            )
    b = subs.add_parser("batch", help="Build and replay independent sites")
    b.add_argument("--domain", choices=["all", *DOMAINS], default="all")
    b.add_argument("--jobs", type=int, choices=range(1, 33), default=6)
    e = subs.add_parser("export", help="Export one qualified batch task")
    e.add_argument("task")
    e.add_argument("directory", type=Path)
    v = subs.add_parser("verify")
    v.add_argument("task")
    v.add_argument("design", type=Path)
    a = p.parse_args()
    root = a.root.resolve()
    if a.action in ("batch", "export") or (
        a.action == "verify" and a.task not in sum(DOMAINS.values(), ())
    ):
        os.environ["OPENBLAS_NUM_THREADS"] = "1"
        from .batch import factory as batch

        if a.action == "batch":
            for domain in DOMAINS if a.domain == "all" else [a.domain]:
                batch.build(root, domain, a.jobs)
            return 0
        try:
            if a.task.startswith(("FL", "DR")):
                from .retrofit import release as batch
            else:
                batch.family(a.task)
            if a.action == "export":
                batch.export(root, a.task, a.directory)
                return 0
        except (ValueError, RuntimeError, FileNotFoundError) as e:
            p.error(str(e))
        verifier = batch.verify
    else:
        verifier = verify
    if a.action == "verify":
        r, out = verifier(root, a.task, a.design)
        print(r["status"], r.get("reason", ""), out / "receipt.json")
        return {"PASS": 0, "FAIL": 1, "INVALID": 2, "UNVERIFIED": 3}[r["status"]]
    for domain in DOMAINS if a.domain == "all" else [a.domain]:
        if a.action == "fetch":
            print(domain, fetch(root, domain))
        else:
            build(root, domain, a.jobs, a.fresh)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
