"""Measure four inset PDF points using printed grid labels, independent of app coordinates."""

from itertools import product
from pathlib import Path
import math
import json
import argparse
import httpx
import mgrs
import pymupdf
from validate_local_print import verify

# Sites near Latvia, Belarus, Poland, Kaliningrad and the Baltic coast.
CASES = [
    ("latvia", 56.36, 23.61, "A4", True, 50000),
    ("belarus", 54.315, 25.58, "A3", False, 50000),
    ("poland", 54.11701, 23.49262, "A4", False, 25000),
    ("kaliningrad", 55.08, 21.95, "A3", True, 25000),
    ("palanga", 55.92, 21.07, "A4", True, 50000),
    ("nida", 55.305, 21.00, "A3", False, 50000),
]
for paper, land, scale in product(("A4", "A3"), (True, False), (25000, 50000)):
    CASES.append(("four-squares", 55.9349761186, 22.6007820594, paper, land, scale))


def measure(page, lat, lon, scale):
    ref = mgrs.MGRS()
    zone, _, east, north = ref.MGRSToUTM(ref.toMGRS(lat, lon))
    rect = pymupdf.Rect(page.get_image_info()[0]["bbox"])
    words = page.get_text("words")
    labels = [w for w in words if len(w[4]) == 2 and w[4].isdigit()]
    prefixes = {w[4] for w in words if len(w[4]) == 5 and w[4][:2] in ("34", "35")}
    lines = [
        it[1:] for path in page.get_drawings() for it in path["items"] if it[0] == "l"
    ]
    vertical = [
        a.x
        for a, b in lines
        if abs(a.x - b.x) < 0.01 and abs(abs(a.y - b.y) - rect.height) < 0.02
    ]
    horizontal = [
        a.y
        for a, b in lines
        if abs(a.y - b.y) < 0.01 and abs(abs(a.x - b.x) - rect.width) < 0.02
    ]
    metres = scale * 0.0254 / 72
    errors = []
    for sx, sy in product((-1, 1), repeat=2):
        # 2 mm in from both map edges, including any fractional outer cells.
        dx = sx * (rect.width / 2 - 2 * 72 / 25.4)
        dy = sy * (rect.height / 2 - 2 * 72 / 25.4)
        x, y = (rect.x0 + rect.x1) / 2 + dx, (rect.y0 + rect.y1) / 2 + dy
        e, n = east + dx * metres, north - dy * metres
        expected = ref.UTMToMGRS(zone, "N", e, n)
        assert expected[:5] in prefixes, (expected, prefixes)
        vx = min(vertical, key=lambda a: abs(a - x))
        hy = min(horizontal, key=lambda a: abs(a - y))

        def label(tx, ty):
            def distance(w):
                return math.hypot((w[0] + w[2]) / 2 - tx, (w[1] + w[3]) / 2 - ty)

            word = min(labels, key=distance)
            assert distance(word) < 10
            return int(word[4]) * 1000

        read_e = label(vx, rect.y0 - 5 if sy < 0 else rect.y1 + 5) + (x - vx) * metres
        read_n = label(rect.x0 - 6 if sx < 0 else rect.x1 + 6, hy) + (hy - y) * metres

        def delta(a, b):
            return (a - b + 50000) % 100000 - 50000

        error = math.hypot(delta(read_e, e), delta(read_n, n))
        assert error < 1, (expected, error)
        errors.append(error)
    return prefixes, max(errors)


def run(port, folder):
    folder.mkdir(exist_ok=True, parents=True)
    with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=150) as client:
        for name, lat, lon, paper, land, scale in CASES:
            settings = dict(
                lat=lat, lon=lon, paper=paper, landscape=land, scale=scale, base="osm"
            )
            path = (
                folder / f"{name}-{paper}-{'land' if land else 'portrait'}-{scale}.pdf"
            )
            warnings = (
                client.get("/coverage", params={"settings": json.dumps(settings)})
                .raise_for_status()
                .json()["warnings"]
            )
            assert any("border or the coast" in w for w in warnings) == (
                name != "four-squares"
            ), (name, warnings)
            if not path.exists():
                content = client.post("/pdf", json=settings).raise_for_status().content
                path.write_bytes(content)
            with pymupdf.open(path) as doc:
                verify(doc, paper, land, scale)
                codes, error = measure(doc[0], lat, lon, scale)
                if name == "four-squares":
                    assert len(codes) >= 4
                print(path.name, sorted(codes), round(error, 3), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18769)
    parser.add_argument("--folder", type=Path, default=Path("validation/edge-checks"))
    args = parser.parse_args()
    run(args.port, args.folder)
