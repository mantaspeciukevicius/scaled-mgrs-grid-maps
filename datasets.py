"""Read local GIS layers using bounding-box filters; explicit schema mapping."""
import fiona
from pyproj import Transformer
from shapely.geometry import shape, box, mapping
from shapely.ops import transform
from PIL import Image, ImageDraw
import numpy as np
import contourpy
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
        for f in src.filter(bbox=bounds):
            if not f.geometry: continue
            geom=transform(to_map.transform,shape(f.geometry))
            if not geom.is_valid: geom=geom.buffer(0)
            geom=geom.intersection(box(*b))
            if geom.is_empty: continue
            p=f.properties
            cls=p.get(class_field) if class_field else None
            if include_classes is not None and cls not in include_classes: continue
            if exclude_classes is not None and cls in exclude_classes: continue
            k=kind
            if class_field and p.get(class_field) in ('track','path','footway','bridleway','cycleway','steps'): k='track'
            yield geom,k,str(p.get(name_field) or '') if name_field else ''

def draw_vectors(g,sources):
    *_,sr,b,w,h=g
    im=Image.new('RGBA',(w,h)); d=ImageDraw.Draw(im)
    def px(x,y):return ((x-b[0])*w/(b[2]-b[0]),(b[3]-y)*h/(b[3]-b[1]))
    def draw(geom,k,name):
        if hasattr(geom,'geoms'):
            for part in geom.geoms:draw(part,k,name)
        elif geom.geom_type=='LineString':
            pts=[px(*p[:2]) for p in geom.coords]; col={'road':'#ffd36a','track':'#ffffff','water':'#65b9ff','building':'#b8a99a'}.get(k,'#eeeeee');d.line(pts,fill='#303030',width=5);d.line(pts,fill=col,width=2)
        elif geom.geom_type=='Point':
            x,y=px(geom.x,geom.y);d.ellipse((x-2,y-2,x+2,y+2),fill='white');d.text((x+4,y),name,fill='white',stroke_width=1,stroke_fill='black')
        elif geom.geom_type=='Polygon':
            d.line([px(*p[:2]) for p in geom.exterior.coords],fill={'water':'#65b9ff','building':'#b8a99a','forest':'#83bb83'}.get(k,'#83bb83'),width=2)
    for spec in sources:
        for geom,k,name in features(g,**spec):draw(geom,k,name)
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
    for level in levels:
        for line in cg.lines(level):
            if len(line)<2:continue
            d.line([tuple(p+.5) for p in line],fill=(140,85,40,230),width=2 if round(level/interval)%5==0 else 1)
            result.append((float(level),line))
    return im,result
