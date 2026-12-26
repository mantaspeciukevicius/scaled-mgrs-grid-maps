"""Read local GIS layers using bounding-box filters; explicit schema mapping."""
import fiona
from pyproj import Transformer
from shapely.geometry import shape, box
from shapely import transform
from PIL import Image, ImageDraw, ImageFont
import numpy as np
import contourpy
from render import check_render_cancelled
from local_layers import elevation

def layers(path):
    return fiona.listlayers(path)

def features(g,path,layer,kind, name_field=None, class_field=None, include_classes=None, exclude_classes=None):
    *_,sr,b,w,h=g
    with fiona.open(path,layer=layer) as src:
        if not src.crs: raise ValueError('Missing source CRS')
        to_src=Transformer.from_crs(sr,src.crs,always_xy=True)
        to_map=Transformer.from_crs(src.crs,sr,always_xy=True)
        bounds=to_src.transform_bounds(*b,densify_pts=21)
        clip=box(*b)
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
            geom=transform(shape(f.geometry),to_map.transform,interleaved=False)
            if not geom.is_valid: geom=geom.buffer(0)
            geom=geom.intersection(clip)
            if geom.is_empty: continue
            k=kind
            if kind=='road' and class_field and p.get(class_field) in ('track','path','footway','bridleway','cycleway','steps'): k='track'
            yield geom,k,name

def draw_vectors(g,sources):
    *_,sr,b,w,h=g
    im=Image.new('RGBA',(w,h))
    pixels_per_mm=w/g[2] if g[2] else 4
    font=ImageFont.load_default(size=max(10,round(2.6*pixels_per_mm)))
    padding=max(3,round(pixels_per_mm))
    halo=max(1,round(.2*pixels_per_mm))
    def px(x,y):return ((x-b[0])*w/(b[2]-b[0]),(b[3]-y)*h/(b[3]-b[1]))
    label_boxes=[]
    for spec in sources:
        # Draw one layer at a time so polygon holes reveal the earlier layers.
        layer=Image.new('RGBA',(w,h))
        d=ImageDraw.Draw(layer)

        def draw(geom,k,name):
            if hasattr(geom,'geoms'):
                for part in geom.geoms:
                    draw(part,k,name)
            elif geom.geom_type=='LineString':
                pts=[px(*p[:2]) for p in geom.coords]
                if k=='name':
                    if name and geom.length>(b[2]-b[0])*12*pixels_per_mm/w and len(name)>1:
                        point=geom.interpolate(.5,normalized=True)
                        draw(point,k,name)
                    return
                colors={'road':'#ffe6a5','track':'#9a7354','water':'#5c9ec7','forest_line':'#547849'}
                if k=='road':
                    d.line(pts,fill='#a28c71',width=4)
                d.line(pts,fill=colors.get(k,'#756d63'),width=2)
            elif geom.geom_type=='Point' and name:
                x,y=px(geom.x,geom.y)
                bounds=d.textbbox((x+4,y),name,font=font,stroke_width=halo)
                if bounds[2]>w or bounds[3]>h or any(
                    bounds[0]-padding<r and bounds[2]+padding>l and bounds[1]-padding<b and bounds[3]+padding>t
                    for l,t,r,b in label_boxes
                ):
                    return
                label_boxes.append(bounds)
                d.text((x+4,y),name,font=font,fill='#191e1a',stroke_width=halo,stroke_fill='white')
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
    return im

def contours(g,path,interval=10):
    if not np.isfinite(interval) or interval<=0:raise ValueError('Positive interval required')
    a=elevation(g,path); *_,sr,b,w,h=g
    im=Image.new('RGBA',(w,h));d=ImageDraw.Draw(im)
    valid=a[np.isfinite(a)]
    if not valid.size:return im,[]
    levels=np.arange((np.floor(valid.min()/interval)+1)*interval,valid.max(),interval)
    if len(levels)>1000:raise ValueError('Too many contour levels')
    cg=contourpy.contour_generator(z=np.ma.masked_invalid(a))
    result=[]
    labels=[]
    ppm=w/g[2] if g[2] else 4
    font=ImageFont.load_default(size=max(9,round(2.2*ppm)))
    label_gap=max(110,25*ppm)
    for level in levels:
        check_render_cancelled()
        for line in cg.lines(level):
            if len(line)<2:continue
            d.line([tuple(p+.5) for p in line],fill=(140,85,40,230),width=2 if round(level/interval)%5==0 else 1)
            result.append((float(level),line))
            if round(level/interval)%5==0 and len(line)>80:
                x,y=line[len(line)//2]
                if 20<x<w-45 and 12<y<h-15 and all((x-a)**2+(y-b)**2>label_gap**2 for a,b,_ in labels):
                    labels.append((x,y,f'{level:g} m'))
    for x,y,label in labels:
        d.text((x,y),label,font=font,fill=(121,76,49,230),stroke_width=1,stroke_fill=(255,249,235,230))
    return im,result
