"""Extract a contiguous gravity reach from each municipal storm GIS snapshot."""

import json
import math
from zipfile import ZipFile

from shapely import Point, STRtree

# Published fields, in millimetres and metres respectively. Keep the row indexes
# so every selected segment can be traced to the pinned GeoJSON.
COLUMNS = """
abbotsford DIAMETER UPSTREAM_INVERT DOWNSTREAM_INVERT
barrie WIDTH INV_UP_ELV INV_DN_ELV
burnaby PIPEDIAM UPSELEV DWNELEV
calgary WIDTH UP_INVERT DN_INVERT
chilliwack PIPE_DIAMETER INVERT INVERT_DOWN
coquitlam INSIDE_DIAMETER UP_ELEVATION DN_ELEVATION
delta PIPE_DIA SUINVUP SUINVDN
kamloops DIAMETER UPSTREAMINVERT DOWNSTREAMINVERT
kelowna DIAMETER INVERT_IN_Z INVERT_OUT_Z
kingston DIAMETER_MM UPSTREAM_INVERT DOWNSTREAM_INVERT
kitchener WIDTH UP_INVERT DN_INVERT
langley Diameter Upstream_Elevation Downstream_Elevation
london Diameter UpstreamInvert DownstreamInvert
moncton DIAMETER UPSELEV DWNELEV
nanaimo PIPESIZE ST_INVERT END_INVERT
newwestminster DIAMETER UPELEV DOWNELEV
northvandistrict AM_SIZE UP_ELEV DN_ELEV
ottawa WIDTH INVERT_UPSTREAM INVERT_DOWNSTREAM
penticton diameter upelev downelev
peterborough DIAMETER UPELEV DOWNELEV
portcoquitlam Diameter_mm From_Elev_m To_Elev_m
regina DIAMETER STARTELEVATION ENDELEVATION
sarnia Diam_m UpStreamIn DownStream
saskatoon DIAMETER UPELEV DOWNELEV
strathcona diameter upinvert downinvert
sudbury WIDTH INVERTUS INVERTDS
surrey MAIN_SIZE UP_ELEVATION DOWN_ELEVATION
toronto DIAMETER UPELEV DOWNELEV
victoria DiameterNumeric UpstreamInvert DownstreamInvert
waterloo WIDTH UPSTREAMINVERT DOWNSTREAMINVERT
whitby DIAM UP_INV DOWN_INV
whiterock Us_Pipe_Si Us_Inv_Ele Ds_Inv_Ele
windsor Pipe_Size Upstream_E Downstre_1
"""
FIELDS = {
    place: fields for place, *fields in (line.split() for line in COLUMNS.strip().splitlines())
}


def reach(city, features):
    fields = FIELDS[city]
    edges = []
    for i, f in enumerate(features):
        p = f["properties"]
        if not f.get("geometry") or f["geometry"]["type"] != "LineString":
            continue
        coords = f["geometry"]["coordinates"]
        if len(coords) < 2:
            continue
        if any(
            str(p.get(k) or "").upper()
            not in ("", "ROUND", "CIRCULAR", "CIR", "R", "CIRC", "C", "UNKNOWN", "NONE", "0", "1")
            for k in [
                "PIPESHP",
                "MAINSHAPE",
                "MAIN_SHAPE",
                "Pipe_Shape",
                "PIPE_SHAPE",
                "CROSSSECTIONSHAPE",
                "pipeshape",
                "PipeShape",
            ]
        ):
            continue
        try:
            diameter, high, low = (float(str(p[k]).replace(" mm", "").strip()) for k in fields)
        except (KeyError, ValueError):
            continue
        if city in ("kelowna", "regina") and high < low:
            high, low = low, high
            coords = coords[::-1]
        if not (150 <= diameter <= 2200 and 0 < low < high < 1350):
            continue
        if city == "regina" and (
            p["STARTELEVATIONDESCRIPTION"] != "INV" or p["ENDELEVATIONDESCRIPTION"] != "INV"
        ):
            continue
        if city == "whiterock" and p.get("Ds_Pipe_Si") != p.get("Us_Pipe_Si"):
            continue
        if p.get("HEIGHT") not in (None, 0, diameter):
            continue

        def distance(a, b):
            return math.hypot(
                111195 * (a[1] - b[1]), 111195 * math.cos(math.radians(a[1])) * (a[0] - b[0])
            )

        length = sum(distance(a, b) for a, b in zip(coords, coords[1:]))
        if not (10 <= length <= 350 and 0.001 <= (high - low) / length <= 0.1):
            continue
        edges.append(
            dict(
                row=i,
                diameter=diameter / 1000,
                up=round(high, 4),
                down=round(low, 4),
                length=round(length, 3),
                start=coords[0][:2],
                end=coords[-1][:2],
            )
        )
    if not edges:
        return [], 0
    lat = edges[0]["start"][1]

    def project(x):
        return Point(x[0] * 111195 * math.cos(math.radians(lat)), x[1] * 111195)

    index = STRtree([project(e["start"]) for e in edges])
    chains = {}
    for i in sorted(range(len(edges)), key=lambda i: edges[i]["up"]):
        e = edges[i]
        near = index.query(project(e["end"]), predicate="dwithin", distance=0.65)
        tails = [
            chains[j]
            for j in sorted(near)
            if 0 <= e["down"] - edges[j]["up"] <= 0.75
            and edges[j]["diameter"] >= 0.75 * e["diameter"]
        ]
        tail = max(tails, key=len, default=[])
        chains[i] = [e] + tail
    best = max(
        chains.values(), key=lambda path: (min(len(path), 20), sum(q["length"] for q in path[:20]))
    )
    return best[:20], len(edges)


def extract(raw):
    sites = []
    stats = {}
    with ZipFile(raw / "canada.zip") as z:
        for name in sorted(z.namelist()):
            if "/backend/tests/fixtures/" not in name:
                continue
            city, filename = name.split("/")[-2:]
            if filename not in (
                "mains.geojson",
                "storm_pipes.geojson",
                "pipes.geojson",
                "storm_mains.geojson",
            ):
                continue
            rows = json.loads(z.read(name))["features"]
            stat = stats[city] = dict(features=len(rows))
            if city not in FIELDS:
                stat["excluded"] = "missing paired invert fields"
                continue
            pipes, usable = reach(city, rows)
            stat.update(usable=usable, path=len(pipes))
            if len(pipes) < 5:
                stat["excluded"] = "fewer than 5 contiguous gravity conduits"
                continue
            source = dict(city=city, member=name, fields=FIELDS[city])
            sites.append(dict(id="CA" + city.upper(), domain="water", source=source, pipes=pipes))
    return sites, stats
