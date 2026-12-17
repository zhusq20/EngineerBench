"""Select one measured, nearly rectangular, exterior-window room per Swiss site."""

from collections import Counter, defaultdict

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import shapely as sh


def candidates(raw):
    t = pa.concat_tables(
        [
            pq.read_table(
                raw / f"{split}.parquet",
                columns=[
                    "id",
                    "site_id",
                    "building_id",
                    "plan_id",
                    "unit_id",
                    "area_id",
                    "entity_type",
                    "roomtype",
                    "entity_subtype",
                    "geom",
                    "height",
                    "elevation",
                ],
            )
            for split in ("train", "test")
        ]
    )
    t = t.combine_chunks()
    ids = {k: t[k].to_numpy() for k in ("id", "site_id", "building_id", "plan_id")}
    stats = {k: len(np.unique(v)) for k, v in ids.items()}
    keys = np.argsort(ids["id"], kind="stable")
    by_site = defaultdict(list)
    counts = Counter()
    for group in np.split(keys, np.flatnonzero(np.diff(ids["id"][keys])) + 1):
        rows = t.take(group).to_pylist()
        win = [r for r in rows if r["entity_subtype"] == "WINDOW"]
        areas = [
            r
            for r in rows
            if r["entity_type"] == "area" and r["roomtype"] not in ("Balcony", "Structure")
        ]
        if not win or not areas:
            continue
        ws = sh.from_wkt([w["geom"] for w in win])
        gs = sh.from_wkt([a["geom"] for a in areas])
        tree = sh.STRtree(ws)
        others = sh.STRtree(gs)
        for i, (r, g) in enumerate(zip(areas, gs)):
            if (
                r["roomtype"] not in ("Livingroom", "Bedroom", "Dining")
                or not g.is_valid
                or not 7 <= g.area <= 63
            ):
                continue
            counts["eligible_use"] += 1
            near = tree.query(g, predicate="dwithin", distance=0.10)
            if len(near) != 1:
                continue
            j = near[0]
            w, poly = win[j], ws[j]
            if r["unit_id"] != w["unit_id"] or not poly.is_valid:
                continue
            height = r["height"]
            sill = w["elevation"] - r["elevation"]
            head = sill + w["height"]
            if not (0 <= sill < 1.45 and sill + 0.7 < head < height - 0.02 and 2.2 < height < 4.0):
                continue
            hit = others.query(poly, predicate="dwithin", distance=0.04)
            if any(k != i and gs[k].intersection(poly.buffer(0.04)).area > 0.02 for k in hit):
                continue
            counts["one_external_window"] += 1
            coords = sh.get_coordinates(poly.minimum_rotated_rectangle)
            segs = np.diff(coords, axis=0)
            v = segs[np.argmax((segs**2).sum(axis=1))]
            v = v / np.linalg.norm(v)
            normal = np.array([-v[1], v[0]])
            origin = sh.get_coordinates(poly.centroid)[0]
            if (sh.get_coordinates(g.centroid)[0] - origin) @ normal < 0:
                normal = -normal
                v = -v
            proj = np.stack([v, normal], axis=1)
            bounds = (sh.get_coordinates(g) - origin) @ proj
            (a, b), (c, d) = bounds.min(axis=0), bounds.max(axis=0)
            width, depth = c - a, d - b
            fill = g.area / (width * depth)
            if fill < 0.97 or min(width, depth) < 2 or max(width, depth) > 10:
                continue
            projected = (sh.get_coordinates(poly) - origin) @ proj
            (p, q), (u, y) = projected.min(axis=0), projected.max(axis=0)
            if not (
                -0.1 <= b <= 0.55
                and abs(y - b) < 0.11
                and q < b
                and 0.65 <= u - p <= 5.5
                and p - a >= 0.02
                and c - u >= 0.02
            ):
                continue
            if poly.area < 0.94 * (u - p) * (y - q):
                continue
            counts["rectangular"] += 1
            # Assume +Y north. Prefer rooms with substantial solar exposure.
            score = (
                normal[1]
                + 0.25 * (u - p) / width
                + 0.06 * (r["roomtype"] == "Livingroom")
                + 0.05 * fill
            )
            site = r["site_id"]
            values = dict(
                width=width,
                depth=depth,
                height=height,
                left=p - a,
                right=u - a,
                sill=sill,
                head=head,
                axis_x=v[0],
                axis_y=v[1],
            )
            by_site[site].append(
                (
                    score,
                    dict(
                        id=f"CH{site:05d}",
                        domain="light",
                        source={
                            k: r[k]
                            for k in [
                                "site_id",
                                "building_id",
                                "plan_id",
                                "id",
                                "roomtype",
                                "area_id",
                                "unit_id",
                                "elevation",
                            ]
                        }
                        | dict(
                            room_wkt=r["geom"],
                            window_wkt=w["geom"],
                            window_elevation=w["elevation"],
                            window_height=w["height"],
                            fill=round(fill, 6),
                        ),
                        geometry={k: round(float(val), 6) for k, val in values.items()},
                    ),
                )
            )
    counts["sites_with_room"] = len(by_site)
    stats.update(counts)
    return by_site, stats


def extract(raw):
    by_site, stats = candidates(raw)
    selected = []
    seen = set()
    for site, examples in sorted(by_site.items()):
        for _, candidate in sorted(examples, key=lambda a: -a[0]):
            g = candidate["geometry"]
            key = tuple(round(v, 2) for v in g.values())
            if key not in seen:
                selected.append(candidate)
                seen.add(key)
                break
    return selected, stats
