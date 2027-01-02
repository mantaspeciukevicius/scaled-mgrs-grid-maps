"""Read local GIS layers using bounding-box filters; explicit schema mapping."""
from collections import defaultdict
from math import floor
import fiona
from functools import lru_cache
from threading import local
from pyproj import Transformer
from shapely.geometry import shape, box
from shapely import transform, intersection, is_empty, is_valid
from PIL import Image, ImageDraw, ImageFont
import numpy as np
import contourpy
from render import check_render_cancelled
from local_layers import elevation

@lru_cache(maxsize=64)
def coordinate_transformer(source, target):
    return Transformer.from_crs(source,target,always_xy=True)


_font_local = local()

def label_font(size, bold=False):
    # FreeType font objects stay in their owning render thread.
    if not hasattr(_font_local, 'load'):
        _font_local.load = lru_cache(maxsize=32)(_load_label_font)
    return _font_local.load(size, bold)


def _load_label_font(size, bold=False):
    family = 'DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf'
    try:
        return ImageFont.truetype(family, size)
    except OSError:
        return ImageFont.load_default(size=size)


def layers(path):
    return fiona.listlayers(path)

def _project_batch(batch, to_map, clip):
    """Keep feature order and exact clipping while sharing one PROJ call."""
    check_render_cancelled()
    geometries, styles = zip(*batch)
    projected = transform(list(geometries), to_map.transform, interleaved=False)
    for i in np.flatnonzero(~is_valid(projected)):
        projected[i] = projected[i].buffer(0)
    clipped = intersection(projected, clip)
    for i in np.flatnonzero(~is_empty(clipped)):
        yield clipped[i], *styles[i]


def features(g,path,layer,kind, name_field=None, class_field=None, include_classes=None, exclude_classes=None):
    *_,sr,b,w,h=g
    with fiona.open(path,layer=layer) as src:
        if not src.crs: raise ValueError('Missing source CRS')
        to_src=coordinate_transformer(sr,src.crs.to_wkt())
        to_map=coordinate_transformer(src.crs.to_wkt(),sr)
        bounds=to_src.transform_bounds(*b,densify_pts=21)
        clip=box(*b)
        batch=[]
        for index, f in enumerate(src.filter(bbox=bounds)):
            if index % 256 == 0:
                check_render_cancelled()
            if not f.geometry: continue
            p=f.properties
            cls=p.get(class_field) if class_field else None
            if include_classes is not None and cls not in include_classes: continue
            if exclude_classes is not None and cls in exclude_classes: continue
            name=str(p.get(name_field) or '') if name_field else ''
            if kind=='name' and not name:
                continue
            k=kind
            if kind=='road' and class_field and cls in ('track','path','footway','bridleway','cycleway','steps'):
                k='track'
            batch.append((shape(f.geometry), (k, name)))
            if len(batch) == 128:
                yield from _project_batch(batch, to_map, clip)
                batch.clear()
        if batch:
            yield from _project_batch(batch, to_map, clip)


class LabelIndex:
    """Uniform spatial grid; retain the original strict overlap predicate."""
    def __init__(self, cell_size):
        self.cell_size = max(1, cell_size)
        self.cells = defaultdict(list)

    def keys(self, bounds):
        l,t,r,b = bounds
        for x in range(floor(l/self.cell_size), floor(r/self.cell_size)+1):
            for y in range(floor(t/self.cell_size), floor(b/self.cell_size)+1):
                yield x,y

    def add(self, bounds):
        for key in self.keys(bounds):
            self.cells[key].append(bounds)

    def overlaps(self, bounds, padding):
        l,t,r,b = bounds
        l,t,r,b = l-padding,t-padding,r+padding,b+padding
        return any(l < right and r > left and t < bottom and b > top
                   for key in self.keys((l,t,r,b))
                   for left,top,right,bottom in self.cells.get(key, ()))


def draw_vectors(g,sources):
    *_,sr,b,w,h=g
    im=Image.new('RGBA',(w,h))
    pixels_per_mm=w/g[2] if g[2] else 4
    def stroke(mm):
        return max(1, round(mm * pixels_per_mm))

    street_font = label_font(max(9, stroke(2.2)))
    place_font = label_font(max(10, stroke(2.8)), bold=True)
    halo = stroke(.29)
    padding = stroke(.8)

    def px(x,y):
        return ((x-b[0])*w/(b[2]-b[0]), (b[3]-y)*h/(b[3]-b[1]))

    labels = []
    line_styles = {
        'road': ('#fff0bb', .42),
        'track': ('#765137', .26),
        'water': ('#397cab', .28),
        'parcel_boundary': ('#9b2860', .20),
        'forest_line': ('#476843', .22),
    }
    for spec in sources:
        # Draw one layer at a time so polygon holes reveal the earlier layers.
        layer=Image.new('RGBA',(w,h))
        d=ImageDraw.Draw(layer)

        def draw(geom,k,name):
            if hasattr(geom,'geoms'):
                for part in geom.geoms:
                    draw(part,k,name)
            elif geom.geom_type=='LineString':
                if k == 'name':
                    if name and geom.length > (b[2]-b[0])*15*pixels_per_mm/w:
                        point = geom.interpolate(.5, normalized=True)
                        labels.append((False, geom.length, name, px(point.x, point.y)))
                    return
                pts = [px(*p[:2]) for p in geom.coords]
                color, width = line_styles.get(k, ('#756d63', .25))
                if k == 'road':
                    d.line(pts, fill='#816c55', width=max(stroke(.68), stroke(width)+2))
                if k == 'parcel_boundary':
                    d.line(pts, fill='#fff4f8', width=stroke(.40))
                d.line(pts, fill=color, width=stroke(width))
            elif geom.geom_type == 'Point' and name:
                labels.append((True, 0, name, px(geom.x, geom.y)))
            elif geom.geom_type=='Polygon':
                colors={
                    'water':('#a9d6ec','#64a6cc'),
                    'building':('#c5b6aa','#9b8779'),
                    'forest':('#cde2bd','#97bc87'),
                    'forest_boundary':(None,'#547849'),
                    'wetlands':('#c2ded8','#79a6a0'),
                    'compartment':(None,'#687c58'),
                }
                fill,outline=colors.get(k,(None,'#83bb83'))
                exterior=[px(*p[:2]) for p in geom.exterior.coords]
                d.polygon(exterior,fill=fill,outline=outline)
                for hole in geom.interiors:
                    ring=[px(*p[:2]) for p in hole.coords]
                    d.polygon(ring,fill=(0,0,0,0) if fill else None,outline=outline)

        for geom,k,name in features(g,**spec):
            draw(geom,k,name)
        im=Image.alpha_composite(im,layer)
    d = ImageDraw.Draw(im)
    placed = LabelIndex(stroke(12))
    names = {}
    for is_place, _, name, (x, y) in sorted(labels, key=lambda label: label[:2], reverse=True):
        check_render_cancelled()
        font = place_font if is_place else street_font
        if any(abs(x-px_) < stroke(35) and abs(y-py_) < stroke(35) for px_, py_ in names.get(name, ())):
            continue
        gap = stroke(1.1)
        for offset_x, offset_y, anchor in (
            (gap, 0, 'lm'), (-gap, 0, 'rm'), (0, -gap, 'mb'), (0, gap, 'mt')
        ):
            position = (x + offset_x, y + offset_y)
            left, top, right, bottom = d.textbbox(position, name, font=font, anchor=anchor, stroke_width=halo)
            if not (padding <= left and padding <= top and right <= w-padding and bottom <= h-padding):
                continue
            if placed.overlaps((left, top, right, bottom), padding):
                continue
            placed.add((left, top, right, bottom))
            names.setdefault(name, []).append((x, y))
            d.text(position, name, font=font, anchor=anchor, fill='#18231c', stroke_width=halo, stroke_fill='#fffef7')
            break
    return im

def contours(g,path,interval=10,*,elevation_data=None):
    if not np.isfinite(interval) or interval<=0:raise ValueError('Positive interval required')
    a=elevation(g,path) if elevation_data is None else elevation_data; *_,sr,b,w,h=g
    im=Image.new('RGBA',(w,h));d=ImageDraw.Draw(im)
    valid=a[np.isfinite(a)]
    if not valid.size:return im,[]
    levels=np.arange((np.floor(valid.min()/interval)+1)*interval,valid.max(),interval)
    if len(levels)>1000:raise ValueError('Too many contour levels')
    cg=contourpy.contour_generator(z=np.ma.masked_invalid(a))
    result=[]
    candidates = []
    ppm = w/g[2] if g[2] else 4
    font = label_font(max(9, round(2.35*ppm)))
    halo = max(1, round(.30*ppm))
    for level in levels:
        check_render_cancelled()
        index = round(level/interval) % 5 == 0
        for line in cg.lines(level):
            if len(line) < 2:
                continue
            color = (112, 62, 33, 230) if index else (146, 90, 53, 230)
            d.line([tuple(p+.5) for p in line], fill=color, width=max(1, round((.32 if index else .18)*ppm)))
            result.append((float(level), line))
            if index:
                distances = np.cumsum(np.linalg.norm(np.diff(line, axis=0), axis=1))
                if distances[-1] >= 22*ppm:
                    candidates.append((distances[-1], level, line, distances))
    placed = []
    for length, level, line, distances in sorted(candidates, key=lambda candidate: candidate[0], reverse=True):
        check_render_cancelled()
        text = f'{level:g} m'
        for fraction in (.5, .3, .7):
            x, y = line[np.searchsorted(distances, length*fraction)+1]
            left, top, right, bottom = d.textbbox((x,y), text, font=font, anchor='mm', stroke_width=halo)
            if not (halo <= left and halo <= top and right < w-halo and bottom < h-halo):
                continue
            if any((x-a)**2+(y-b)**2 < (25*ppm)**2 for a,b in placed):
                continue
            d.text((x,y), text, font=font, anchor='mm', fill=(102,57,31,230), stroke_width=halo, stroke_fill=(255,249,235,230))
            placed.append((x, y))
            break
    return im,result
