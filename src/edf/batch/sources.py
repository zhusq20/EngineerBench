"""Frozen public data for the multi-site development suite."""

import shutil
import struct
import zlib
from tempfile import NamedTemporaryFile
from urllib.request import Request, urlopen

from ..core import check, digest

SWISS = "https://huggingface.co/datasets/philippds/modified-swiss-dwellings-enriched/resolve/fcf10091b7f8133a984cd5eb7778d48579f87673/geometries/"
CAN = "https://codeload.github.com/Zhonghao1995/SWMMCanada/zip/70658dada223cab139dbfe33f8ef9c4285a38057"
ASSETS = {
    "light": {
        "train.parquet": (
            SWISS + "train-00000-of-00001.parquet",
            "39e7ef663a8f03642a35dda02210af02cd9673e0e10c663a13aca92f9f150d53",
        ),
        "test.parquet": (
            SWISS + "test-00000-of-00001.parquet",
            "307fb472cf92fe01d15d58141e967117ef6a8a41bf5ec8181614298719a1a67b",
        ),
        "zh.zip": (
            "https://climate.onebuilding.org/WMO_Region_6_Europe/CHE_Switzerland/ZH_Zurich/CHE_ZH_Zurich.Affoltern.066640_TMYx.2009-2023.zip",
            "bea51f1ef7d45d669c4294bf233f88ababa6fff37c6334aff62a5f0197b8f267",
        ),
    },
    "water": {
        "Tuindorp.inp": (
            "https://data.4tu.nl/file/7408b922-3916-4cf2-9fad-afcbabb08bb4/3b660f94-fa95-4e90-889a-0943acf7d6ec",
            "18e105e3ce84adfdde8bbeba8057eb031b6a93de8b52072c8a27d2946a6cf39b",
        ),
        "canada.zip": (CAN, "d0bdd585de9b6c600dc9ed53c7cdb4740029212b686986f54d1ce4f19a8107a9"),
    },
}


def fetch(root, domain):
    raw = root / "data/batch/raw"
    raw.mkdir(parents=True, exist_ok=True)
    for name, (url, sha) in ASSETS[domain].items():
        dest = raw / name
        if not dest.exists():
            with NamedTemporaryFile(dir=raw, delete=False) as tmp:
                from pathlib import Path

                path = Path(tmp.name)
                try:
                    if name == "Tuindorp.inp":
                        # Fetch one deflated member from the published 3.6 GB archive.
                        request = Request(url, headers={"Range": "bytes=2305191518-2305216012"})
                        with urlopen(request, timeout=120) as response:
                            check(response.status == 206, "Tuindorp requires byte range support")
                            buf = response.read()
                        n, m = struct.unpack_from("<HH", buf, 26)
                        check(
                            buf[30 : 30 + n] == b"data/Tuindorp/networks/Tuindorp.inp",
                            "archive changed",
                        )
                        tmp.write(zlib.decompress(buf[30 + n + m : 30 + n + m + 23727], -15))
                    else:
                        with urlopen(url, timeout=180) as stream:
                            shutil.copyfileobj(stream, tmp)
                    tmp.close()
                    check(digest(path) == sha, name + " download checksum")
                    path.replace(dest)
                finally:
                    path.unlink(missing_ok=True)
        check(digest(dest) == sha, name + " checksum")
    return raw
