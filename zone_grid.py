"""UTM grids for Lithuanian sheets straddling the 24°E meridian."""

from functools import lru_cache
from math import ceil, floor
from pyproj import Transformer
from reportlab.lib.colors import HexColor, white
from reportlab.lib.units import mm
from shapely import LineString, Polygon, box, transform as project
from mgrs_lt import COLS, ROWS, transform

# Short chords approximate projected curves without rasterising the PDF grid.
STEP = 250


def crosses(zone, bounds):
    x0, y0, x1, y1 = bounds
    inverse = transform(zone, True)
    longitudes = [inverse.transform(x, y)[0] for x in (x0, x1) for y in (y0, y1)]
    return min(longitudes) < 24 < max(longitudes)


@lru_cache(maxsize=2)
def between(source, target):
    return Transformer.from_crs(32600 + source, 32600 + target, always_xy=True)


def reproject(shape, source, target):
    if source == target:
        return shape
    return project(
        shape.segmentize(STEP), between(source, target).transform, interleaved=False
    )


def regions(zone, bounds):
    """Split the actual page footprint, including corner-only crossings."""
    west, south, east, north = bounds
    frame = box(*bounds)
    low, high = transform(zone, True).transform_bounds(*bounds)[1::2]
    count = ceil((high - low + 0.02) * 112000 / STEP)
    curve = [
        transform(zone).transform(24, low - 0.01 + (high - low + 0.02) * i / count)
        for i in range(count + 1)
    ]
    cut = LineString(curve)
    left = min(west, *(x for x, y in curve)) - 100
    west_side = Polygon([(left, curve[0][1]), *curve, (left, curve[-1][1])])
    return cut.intersection(frame), {
        34: frame.intersection(west_side),
        35: frame.difference(west_side),
    }


def squares(zone, footprint):
    """Only list 100 km cells with positive area inside this zone."""
    west, south, east, north = footprint.bounds
    size = 100000
    codes = []
    for row in reversed(range(floor(south / size), ceil(north / size))):
        for col in range(floor(west / size), ceil(east / size)):
            cell = footprint.intersection(
                box(col * size, row * size, (col + 1) * size, (row + 1) * size)
            )
            if cell.area <= 0:
                continue
            _, lo, _, hi = project(
                cell.segmentize(STEP),
                transform(zone, True).transform,
                interleaved=False,
            ).bounds
            letters = (
                COLS[(zone - 1) % 3][col - 1]
                + ROWS[(row + (5 if zone % 2 == 0 else 0)) % 20]
            )
            if hi > 56:
                codes.append(f"{zone}V{letters}")
            if lo < 56:
                codes.append(f"{zone}U{letters}")
    return codes


def grid_parts(zone, bounds):
    seam, areas = regions(zone, bounds)
    lines = []
    codes = {}
    for z, area in areas.items():
        native = reproject(area, zone, z)
        codes[z] = squares(z, native)
        x0, y0, x1, y1 = native.bounds
        for axis, lo, hi in [("E", x0, x1), ("N", y0, y1)]:
            for k in range(ceil(lo / 1000), floor(hi / 1000) + 1):
                m = k * 1000
                ends = (
                    [(m, y0 - 10), (m, y1 + 10)]
                    if axis == "E"
                    else [(x0 - 10, m), (x1 + 10, m)]
                )
                clipped = reproject(LineString(ends), z, zone).intersection(area)
                for line in getattr(clipped, "geoms", [clipped]):
                    if line.length > 1e-5:
                        lines.append((z, axis, k, line))
    return seam, lines, codes


def draw_raster(draw, zone, bounds, width, height, color):
    west, south, east, north = bounds

    def pixels(line):
        return [
            ((x - west) * width / (east - west), (north - y) * height / (north - south))
            for x, y in line.coords
        ]

    seam, lines, _ = grid_parts(zone, bounds)
    for _, _, _, line in lines:
        draw.line(pixels(line), fill=color)
    draw.line(pixels(seam), fill="white", width=4)
    draw.line(pixels(seam), fill="#b31337", width=2)


def draw_pdf(c, zone, bounds, X, Y):
    seam, lines, codes = grid_parts(zone, bounds)
    west, south, east, north = bounds

    def stroke(line):
        path = c.beginPath()
        for i, (x, y) in enumerate(line.coords):
            (path.lineTo if i else path.moveTo)(X(x), Y(y))
        c.drawPath(path)

    c.saveState()
    labels = {side: [] for side in ("top", "bottom", "left", "right")}
    for z, axis, k, line in lines:
        stroke(line)
        for x, y in (line.coords[0], line.coords[-1]):
            side = None
            if abs(y - north) < 1e-5:
                side = "top"
            elif abs(y - south) < 1e-5:
                side = "bottom"
            elif abs(x - west) < 1e-5:
                side = "left"
            elif abs(x - east) < 1e-5:
                side = "right"
            if not side:
                continue
            horizontal = side in ("top", "bottom")
            label = f"{k % 100:02d}"
            if horizontal != (axis == "E"):
                label = axis + label
            labels[side].append((X(x) if horizontal else Y(y), label))
    c.setStrokeAlpha(1)
    red = HexColor("#ac1235")
    c.setStrokeColor(white)
    c.setLineWidth(2.4)
    stroke(seam)
    c.setStrokeColor(red)
    c.setLineWidth(1.3)
    c.setDash(5, 2)
    stroke(seam)
    c.setDash()
    c.setFillColor(HexColor("#152335"))
    c.setStrokeColor(HexColor("#152335"))
    c.setLineWidth(0.3)
    c.setFont("Helvetica", 6)
    for side, items in labels.items():
        horizontal = side in ("top", "bottom")
        last = -1e6
        for pos, label in sorted(items):
            anchor = max(last + (12 if horizontal else 7), pos)
            last = anchor
            if horizontal:
                edge, sign = (Y(north), 1) if side == "top" else (Y(south), -1)
                if anchor != pos:
                    c.line(pos, edge, anchor, edge + sign * 2)
                c.drawCentredString(
                    anchor, edge + (3 if sign == 1 else -2.4 * mm), label
                )
            else:
                edge, sign = (X(west), -1) if side == "left" else (X(east), 1)
                if anchor != pos:
                    c.line(edge, pos, edge + sign * 2, anchor)
                fn = c.drawString if sign == 1 else c.drawRightString
                fn(edge + sign * 3, anchor - 2, label)
    c.setFillColor(red)
    c.setFont("Helvetica-Bold", 7)
    c.drawString(X(west), Y(north) + 5 * mm, "West: " + " / ".join(codes[34]))
    c.drawRightString(X(east), Y(north) + 5 * mm, "East: " + " / ".join(codes[35]))
    c.drawCentredString(
        (X(west) + X(east)) / 2,
        Y(north) + 5 * mm,
        f"24°E zone boundary  |  North diagram: zone {zone}",
    )
    c.restoreState()
