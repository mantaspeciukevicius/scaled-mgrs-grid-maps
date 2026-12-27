"""Read each measured PDF point using adjacent vector lines and printed labels."""

import argparse
import csv
import math
import mgrs
import pymupdf as fitz
import fiona
from pathlib import Path

m = mgrs.MGRS()
centres = {
    "aerial": (54.689, 25.277),
    "vilnius": (54.689, 25.277),
    "klaipeda": (55.704, 21.146),
}
mm = 25.4 / 72


def grid(p, scale, city):
    rect = fitz.Rect(p.get_image_info()[0]["bbox"])
    words = [w for w in p.get_text("words") if len(w[4]) == 2 and w[4].isdigit()]
    lines = [a[1:] for path in p.get_drawings() for a in path["items"] if a[0] == "l"]
    vs = sorted(
        a.x
        for a, b in lines
        if abs(a.x - b.x) < 0.01 and abs(abs(a.y - b.y) - rect.height) < 0.02
    )
    hs = sorted(
        a.y
        for a, b in lines
        if abs(a.y - b.y) < 0.01 and abs(abs(a.x - b.x) - rect.width) < 0.02
    )

    def label(edge, distance):
        word = min(filter(edge, words), key=distance)
        assert distance(word) < 4
        return int(word[4])

    def east(x):
        top, bottom = [
            label(edge, lambda w: abs((w[0] + w[2]) / 2 - x))
            for edge in [lambda w: w[3] < rect.y0 + 2, lambda w: w[1] > rect.y1 - 2]
        ]
        assert top == bottom
        return top

    def north(y):
        left, right = [
            label(edge, lambda w: abs((w[1] + w[3]) / 2 - y))
            for edge in [lambda w: w[2] < rect.x0, lambda w: w[0] > rect.x1]
        ]
        assert left == right
        return left

    v = {x: east(x) for x in vs}
    h = {y: north(y) for y in hs}
    code = m.toMGRS(*centres[city])
    _, _, ce, cn = m.MGRSToUTM(code)
    prefix = p.get_text().split("100 km MGRS squares\n")[1].splitlines()[0]
    assert prefix == code[:5]
    factor = scale * mm / 1000
    for seq in (vs, hs):
        assert all(abs((b - a) * factor - 1000) < 0.1 for a, b in zip(seq, seq[1:]))
    checks = []
    for x in vs:
        for y in hs:
            dx = ce + (x - (rect.x0 + rect.x1) / 2) * factor
            dy = cn + ((rect.y0 + rect.y1) / 2 - y) * factor
            checks.append(
                math.hypot(dx % 100000 - v[x] * 1000, dy % 100000 - h[y] * 1000)
            )
    assert max(checks) < 0.8
    print(city, scale, len(checks), round(max(checks), 3))
    return v, h, prefix, factor


def verify_roads(path, rows):
    # Check named road centreline vertices directly against the local Geofabrik extract.
    with fiona.open(path, layer="gis_osm_roads_free") as roads:
        for row in rows:
            x, y = float(row["lon"]), float(row["lat"])
            ways = set()
            names = set()
            for road in roads.filter(
                bbox=(x - 0.00001, y - 0.00001, x + 0.00001, y + 0.00001)
            ):
                if (x, y) in road.geometry.coordinates and road.properties[
                    "osm_id"
                ] in row["ways"].split():
                    ways.add(road.properties["osm_id"])
                    names.add(road.properties["name"])
            assert ways == set(row["ways"].split()) and names == set(
                row["junction"].split(" / ")
            ), row


def verify(folder, osm):
    with Path(__file__).with_name("junctions.csv").open(encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    if osm:
        verify_roads(osm, rows)
    results = []
    for city in centres:
        for scale in [25000] if city == "aerial" else [25000, 50000]:
            with fitz.open(folder / f"{city}-{scale}.pdf") as d:
                v, h, prefix, factor = grid(d[0], scale, city)
                for row in rows:
                    if row["city"] != city:
                        continue
                    x, y = [float(row[k + str(scale // 1000)]) for k in "xy"]
                    left = min(v, key=lambda z: abs(z - x))
                    bottom = min(h, key=lambda z: abs(z - y))
                    e = v[left] * 1000 + (x - left) * factor
                    n = h[bottom] * 1000 + (bottom - y) * factor
                    ref = m.toMGRS(float(row["lat"]), float(row["lon"]))
                    assert ref[:5] == prefix
                    de = e - int(ref[5:10]) - 0.5
                    dn = n - int(ref[10:]) - 0.5
                    results.append(
                        dict(
                            **row,
                            scale=scale,
                            reference=ref,
                            read=prefix + f"{int(e):05}{int(n):05}",
                            east=round(de, 1),
                            north=round(dn, 1),
                            metres=round(math.hypot(de, dn), 1),
                        )
                    )
    assert len(results) == 36
    with (folder / "results.csv").open("w", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=results[0])
        w.writeheader()
        w.writerows(results)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--osm", type=Path)
    args = parser.parse_args()
    for s in verify(args.folder, args.osm):
        print(s["scale"], s["junction"], s["east"], s["north"], s["metres"])
