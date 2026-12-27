"""Measure the actual PDF paths against the independent GEOTRANS conversion."""

from itertools import product
import math
import mgrs
import pymupdf
import pytest
from fastapi.testclient import TestClient
from PIL import Image

import api
from render import geometry, pdf
from zone_grid import crosses, grid_parts

reference = mgrs.MGRS()


def check_pdf(page, lat, lon, scale):
    zone, _, east, north = reference.MGRSToUTM(reference.toMGRS(lat, lon))
    centre = pymupdf.Rect(page.get_image_info()[0]["bbox"])
    factor = 25.4 * scale / 72000
    text = page.get_text()
    assert f"North diagram: zone {zone}" in text
    assert "West: 34" in text and "East: 35" in text
    labels = [
        word
        for word in page.get_text("words")
        if word[4][-2:].isdigit() and len(word[4]) in (2, 3)
    ]

    def at(x, y):
        e = east + (x - (centre.x0 + centre.x1) / 2) * factor
        n = north + ((centre.y0 + centre.y1) / 2 - y) * factor
        # GEOTRANS re-zones coordinates beyond the native meridian.
        code = reference.UTMToMGRS(zone, "N", e, n)
        return code, reference.MGRSToUTM(code)

    seen = set()
    errors = []
    seam = 0
    for path in page.get_drawings():
        if abs((path["width"] or 0) - 1.3) < 0.001:
            for _, a, b in path["items"]:
                lat0, lon0 = reference.toLatLon(at(a.x, a.y)[0])
                assert abs(lon0 - 24) < 0.00004
                seam += 1
        if path["width"] != 0.5 or path["items"][0][0] != "l":
            continue
        first = path["items"][0][1]
        if first.y > centre.y1 + 0.01:
            continue  # Calibration ruler
        last = path["items"][-1][2]
        axis = "E" if abs(last.y - first.y) > abs(last.x - first.x) else "N"
        middle = (first + last) / 2
        code, (native, _, e, n) = at(*middle)
        seen.add(native)
        assert code[:5] in text
        value = e if axis == "E" else n
        label = f"{round(value / 1000) % 100:02d}"
        for pt in (first, last):
            if (
                min(
                    abs(pt.y - centre.y0),
                    abs(pt.y - centre.y1),
                    abs(pt.x - centre.x0),
                    abs(pt.x - centre.x1),
                )
                < 0.01
            ):
                assert any(
                    w[4].endswith(label)
                    and math.hypot((w[0] + w[2]) / 2 - pt.x, (w[1] + w[3]) / 2 - pt.y)
                    < 18
                    for w in labels
                ), (pt, label, code, page.get_text()[:220])
        for _, a, b in path["items"]:
            code, (z, _, e, n) = at(*((a + b) / 2))
            assert z == native
            errors.append(abs((e if axis == "E" else n) - round(value / 1000) * 1000))
    assert seam and seen == {34, 35}
    assert max(errors) <= 1.5
    return len(errors), max(errors)


@pytest.mark.parametrize(
    "paper,land,scale,lon",
    list(product(["A4", "A3"], [False, True], [25000, 50000], [23.995, 24, 24.005])),
)
def test_printed_zone_grid(tmp_path, paper, land, scale, lon):
    lat = 54.85545
    g = geometry(lat, lon, paper, land, scale)
    path = tmp_path / "dual.pdf"
    pdf(path, g, scale, lat, lon, "osm", Image.new("RGB", (16, 16), "white"))
    with pymupdf.open(path) as doc:
        check_pdf(doc[0], lat, lon, scale)


def test_corner_and_band_crossings():
    for lon in (23.89, 24.11):
        g = geometry(54.85545, lon, "A4", True, 50000)
        zone, b = g[4] - 32600, g[5]
        assert crosses(zone, b)
        seam, lines, codes = grid_parts(zone, b)
        assert 0 < seam.length < b[3] - b[1]
        assert all(codes.values())
    g = geometry(56, 24, "A3", True, 50000)
    _, _, codes = grid_parts(35, g[5])
    assert {s[:3] for seq in codes.values() for s in seq} == {
        "34U",
        "34V",
        "35U",
        "35V",
    }


def test_kaunas_grid_toggle():
    client = TestClient(api.app)
    settings = dict(
        lat=54.85545,
        lon=23.94803,
        paper="A4",
        scale=50000,
        landscape=True,
        base="blank",
    )
    assert client.post("/sheet", json=settings).json()["grid_zones"] == [34, 35]
    for grid in [True, False]:
        response = client.post("/pdf", json={**settings, "grid": grid})
        assert response.status_code == 200
        with pymupdf.open(stream=response.content, filetype="pdf") as doc:
            assert ("24°E zone boundary" in doc[0].get_text()) == grid
