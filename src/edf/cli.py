"""Entry point for the two domain adapters."""

import argparse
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
    v = subs.add_parser("verify")
    v.add_argument("task", choices=sum(DOMAINS.values(), ()))
    v.add_argument("design", type=Path)
    a = p.parse_args()
    root = a.root.resolve()
    if a.action == "verify":
        r, out = verify(root, a.task, a.design)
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
