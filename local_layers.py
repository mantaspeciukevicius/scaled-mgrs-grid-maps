"""Local GeoJSON overlay and GeoTIFF elevation support. No network calls."""
import json
from PIL import Image, ImageDraw
from pyproj import Transformer
import rasterio
from rasterio.warp import reproject, Resampling
from rasterio.transform import from_bounds
import numpy as np

def overlay(g, path, source_crs=4326):
    *_,sr,b,w,h=g
    tr=Transformer.from_crs(source_crs,sr,always_xy=True)
    im=Image.new('RGBA',(w,h)); d=ImageDraw.Draw(im)
    def pixel(p):
        x,y=tr.transform(*p[:2]);return ((x-b[0])*w/(b[2]-b[0]),(b[3]-y)*h/(b[3]-b[1]))
    with open(path,encoding='utf8') as src: data=json.load(src)
    for f in data['features']:
        geom=f.get('geometry'); props=f.get('properties') or {}
        if not geom:continue
        typ=geom['type']; coords=geom['coordinates']; kind=props.get('kind','road')
        color={'road':(255,215,100,255),'track':(255,255,255,220),'water':(70,170,255,255)}.get(kind,(255,255,255,255))
        if typ in ('LineString','MultiLineString'):
            for line in ([coords] if typ=='LineString' else coords):
                pts=list(map(pixel,line)); d.line(pts,fill=(30,30,30,220),width=5);d.line(pts,fill=color,width=3)
        elif typ=='Point':
            x,y=pixel(coords);d.ellipse((x-3,y-3,x+3,y+3),fill=color);d.text((x+5,y),str(props.get('name','')),fill='white',stroke_width=1,stroke_fill='black')
    return im

class ElevationCoverageError(RuntimeError):
    """The requested map extends beyond the available elevation data."""


def elevation(g,path):
    *_,sr,b,w,h=g; arr=np.full((h,w),np.nan,dtype='float32')
    with rasterio.open(path) as src:
        if not src.crs:raise ValueError('Elevation raster has no CRS')
        reproject(rasterio.band(src,1),arr,src_transform=src.transform,src_crs=src.crs,src_nodata=src.nodata,dst_transform=from_bounds(*b,w,h),dst_crs=f'EPSG:{sr}',dst_nodata=np.nan,resampling=Resampling.bilinear)
    valid = np.isfinite(arr)
    if not valid.any():
        raise ElevationCoverageError("No elevation data for this area. Move the map or turn off contours and hillshade.")
    if not valid.all():
        raise ElevationCoverageError("Elevation data covers only part of this area. Move the map, use a smaller sheet, or turn off contours and hillshade.")
    return arr

def hillshade(g,path,*,elevation_data=None):
    a=elevation(g,path) if elevation_data is None else elevation_data; *_,b,w,h=g
    dy,dx=np.gradient(a,(b[3]-b[1])/h,(b[2]-b[0])/w); valid=np.isfinite(dx)&np.isfinite(dy)
    # North-west illumination, 45 degrees above horizon.
    shade=(1-dx*(-.5)-dy*(-.5))/np.sqrt(1+dx*dx+dy*dy)/np.sqrt(2)
    gray=np.uint8(np.clip(np.nan_to_num(shade),0,1)*255); alpha=np.where(valid,255,0).astype('uint8')
    return Image.fromarray(np.stack([gray,gray,gray,alpha],axis=-1))
