"""Common files, input contract and provenance."""

import hashlib
import json
import os
import shutil
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

SOURCES = {
    "water": {
        "loenen.zip": (
            "https://data.4tu.nl/file/0562e37c-5af7-41d1-9679-61880878eb46/21bcd920-2e33-4ebb-aa43-c196c1215bea",
            "f904209b27bc46814622d19123b3b4f177d1aa1c0671b9888052d3097c2b98ca",
        )
    },
    "light": {
        "toronto.zip": (
            "https://data.4tu.nl/file/88f4eefd-cac9-4a0d-8b04-2c0e471b4128/515a8933-2174-4344-ada0-6e332dd53bca",
            "29b264d3e5144095afc99e0becdf7fd06377ba60c882d1ea44adce4593a122b5",
        ),
        "toronto.epw": (
            "https://energyplus-weather.s3.amazonaws.com/north_and_central_america_wmo_region_4/CAN/ON/CAN_ON_Toronto.716240_CWEC/CAN_ON_Toronto.716240_CWEC.epw",
            "2958ee26d1adc3cb86644bd0b784fb9a7c11c9be759397db6b8885a8cb1a5524",
        ),
    },
}


class Rejected(ValueError):
    """The submitted design violates an explicit constraint."""


class Uncertain(RuntimeError):
    """Numerical evidence is insufficient."""


def check(ok, why):
    if not ok:
        raise RuntimeError(why)


def require(ok, why):
    if not ok:
        raise Rejected(why)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def fetch(root, domain):
    raw = root / "data" / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    for name, (url, sha) in SOURCES[domain].items():
        path = raw / name
        if not path.exists():
            with NamedTemporaryFile(dir=raw, delete=False) as tmp:
                temp = Path(tmp.name)
                try:
                    with urlopen(url, timeout=180) as response:
                        shutil.copyfileobj(response, tmp)
                    tmp.close()
                    check(digest(temp) == sha, f"SHA256 mismatch for {name}")
                    os.replace(temp, path)
                finally:
                    temp.unlink(missing_ok=True)
        check(digest(path) == sha, f"SHA256 mismatch for {path}")
    return raw


def submission(path):
    def unique(pairs):
        require(len(dict(pairs)) == len(pairs), "duplicate JSON key")
        return dict(pairs)

    def bad(value):
        raise Rejected(f"nonfinite number: {value}")

    require(path.is_file() and path.stat().st_size <= 65536, "expected a JSON file <=64 KiB")
    try:
        return json.loads(
            path.read_text(encoding="utf8"), object_pairs_hook=unique, parse_constant=bad
        )
    except (ValueError, RecursionError) as e:
        raise Rejected(f"invalid submission: {e}") from e
