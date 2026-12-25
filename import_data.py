"""Offline dataset inventory and explicit configuration builder; no downloads."""
import argparse,json,os,tempfile
from pathlib import Path
import fiona,rasterio
from pyproj import CRS

def inspect(path):
    p=Path(path).resolve()
    if not p.exists(): raise ValueError(f'Missing dataset: {p}')
    if p.suffix.lower() in ('.tif','.tiff'):
        with rasterio.open(p) as s:
            if not s.crs: raise ValueError('Missing raster CRS')
            return {'path':str(p),'type':'raster','crs':str(s.crs),'bounds':list(s.bounds),'size':[s.width,s.height],'bands':s.count,'nodata':s.nodata}
    result=[]
    for layer in fiona.listlayers(p):
        with fiona.open(p,layer=layer) as s:
            result.append({'layer':layer,'crs':CRS.from_user_input(s.crs).to_string() if s.crs else None,'geometry':s.schema['geometry'],'fields':dict(s.schema['properties']),'bounds':list(s.bounds)})
    return {'path':str(p),'type':'vector','layers':result}

def build(manifest):
    groups={}; all_specs=[]; credits=[]
    for entry in manifest.get('vectors',[]):
        inv=inspect(entry['path']); layer=next((x for x in inv['layers'] if x['layer']==entry['layer']),None)
        if not layer or not layer['crs']: raise ValueError('Missing layer or CRS')
        if entry['dataset'] not in ('grpk','osm'): raise ValueError('Unknown dataset group')
        if entry['category'] not in ('roads','tracks','names','buildings','water','forest','wetlands','compartments'): raise ValueError('Unknown category')
        if not entry.get('attribution'): raise ValueError('Attribution required')
        spec={k:entry[k] for k in ('layer','kind','name_field','class_field','include_classes','exclude_classes') if k in entry};spec['path']=inv['path']
        for k in ('name_field','class_field'):
            if spec.get(k) and spec[k] not in layer['fields']: raise ValueError(f'Unknown field: {spec[k]}')
        if ('include_classes' in spec or 'exclude_classes' in spec) and not spec.get('class_field'): raise ValueError('Class filter requires field')
        for key in (entry['dataset'],entry['category']):groups.setdefault(key,[]).append(spec)
        all_specs.append(spec);credits.append(entry['attribution'])
    dem=None
    if manifest.get('dem'):
        e=manifest['dem']; inv=inspect(e['path'])
        if inv['type']!='raster' or not e.get('attribution'):raise ValueError('DEM and attribution required')
        dem=inv['path'];credits.append(e['attribution'])
    return dict(sources=all_specs,vector_groups=groups,dem=dem,attribution='; '.join(dict.fromkeys(credits)),approved_remote=[])

def main():
    p=argparse.ArgumentParser();sub=p.add_subparsers(dest='cmd',required=True);a=sub.add_parser('inspect');a.add_argument('path');b=sub.add_parser('configure');b.add_argument('manifest');b.add_argument('output');args=p.parse_args()
    if args.cmd=='inspect': print(json.dumps(inspect(args.path),indent=2,ensure_ascii=False));return
    cfg=build(json.loads(Path(args.manifest).read_text()));out=Path(args.output)
    with tempfile.NamedTemporaryFile(mode='w',dir=out.parent,delete=False,encoding='utf8') as f:json.dump(cfg,f,indent=2,ensure_ascii=False);tmp=f.name
    os.replace(tmp,out)
if __name__=='__main__':main()
