"""Generate real-provider print samples only with explicit source approval."""
import argparse,json,hashlib
from pathlib import Path
from render import geometry,mosaic,pdf,SERVICES

def main():
 p=argparse.ArgumentParser();p.add_argument('--approved-source',choices=SERVICES,required=True);p.add_argument('--out',default='validation');p.add_argument('--dpi',type=int,default=300);a=p.parse_args();out=Path(a.out);out.mkdir(exist_ok=True)
 results=[]
 for name,lat,lon in [('vilnius',54.6872,25.2797),('labanoras',55.265,25.775)]:
  for paper in ('A4','A3'):
   for land in (False,True):
    for scale in (25000,50000):
     path=out/f'{name}_{paper}_{"landscape" if land else "portrait"}_{scale}_{a.approved_source}.pdf'
     try:
      g=geometry(lat,lon,paper,land,scale,a.dpi); im=mosaic(g,a.approved_source);pdf(path,g,scale,lat,lon,a.approved_source,im,attribution='Source: Lithuanian Geoportal / '+SERVICES[a.approved_source]);results.append(dict(file=path.name,sha256=hashlib.sha256(path.read_bytes()).hexdigest(),bounds=g[5],pixels=g[-2:]))
     except Exception as e:results.append(dict(file=path.name,error=str(e)))
     (out/'results.json').write_text(json.dumps(results,indent=2))
 if any('error' in r for r in results):raise SystemExit(1)
if __name__=='__main__':main()
