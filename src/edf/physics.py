"""Trusted simulation workers. Only build-time controls can reuse measured data."""

import hashlib
import importlib.metadata
import json
import shutil
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .core import check, digest, read, save


def adapter(domain):
    if domain == "water":
        from . import water

        return water
    from . import light

    return light


def fingerprint(folder):
    files = sorted(folder.iterdir())
    check(all(p.is_file() and not p.is_symlink() for p in files), f"unexpected entry in {folder}")
    return {p.name: digest(p) for p in files}


def signature(domain, assets):
    pkg = "swmm-toolkit" if domain == "water" else "pyradiance"
    return {
        "domain": domain,
        "files": assets,
        "adapter": digest(Path(adapter(domain).__file__)),
        "worker": digest(Path(__file__)),
        "room": digest(Path(__file__).with_name("room.py")) if domain == "light" else None,
        "numpy": importlib.metadata.version("numpy") if domain == "light" else None,
        "engine": f"{pkg}=={importlib.metadata.version(pkg)}",
    }


def run(folder, domain, design, out, *, glare=False):
    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="edf-") as tmp:
        w = Path(tmp)
        if domain == "water":
            result = adapter(domain).simulate(folder, design, w)
            files = ["standard.inp", "refined.inp", "standard.rpt", "refined.rpt"]
        else:
            result = adapter(domain).simulate(folder, design, w, glare)
            files = ["panels.rad", "ambient.dc", "fine.dc", "direct.npy"]
            if glare:
                files.extend(["view.hdr", "glare.txt"])
        out.mkdir(parents=True, exist_ok=True)
        for f in files:
            shutil.copyfile(w / f, out / f)
    return {"design": design, "measurements": result, "seconds": round(time.monotonic() - start, 2)}


def controls(root, domain, plans, jobs, force=False):
    folder = root / "data" / "prepared" / domain
    sig = signature(domain, fingerprint(folder))

    def measure(item):
        key, (plan, glare) = item
        token = hashlib.sha256(json.dumps([sig, plan, glare], sort_keys=True).encode()).hexdigest()
        out = root / "data" / "controls" / domain / token
        receipt = out / "receipt.json"
        checksum = out / "receipt.sha256"
        if not force and receipt.is_file() and checksum.is_file():
            check(
                digest(receipt) == checksum.read_text().strip(),
                "corrupt control. Run build --fresh",
            )
            old = read(receipt)
            check(
                old["design"] == plan and old["signature"] == sig and old["glare"] == glare,
                "inconsistent control",
            )
            check(
                all(digest(out / name) == sha for name, sha in old["artifacts"].items()),
                "corrupt replay evidence. Run build --fresh",
            )
            return key, old
        print("measuring", domain, key, flush=True)
        result = run(folder, domain, plan, out, glare=glare)
        result.update(signature=sig, glare=glare)
        result["artifacts"] = {
            f.name: digest(f) for f in out.iterdir() if f not in (receipt, checksum)
        }
        save(receipt, result)
        checksum.write_text(digest(receipt) + "\n")
        print("done", domain, key, result["seconds"], flush=True)
        return key, result

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        return dict(pool.map(measure, plans.items()))
