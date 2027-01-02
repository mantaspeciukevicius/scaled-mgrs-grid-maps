"""Combine local layers and optional remote base; explicit attribution."""
import argparse,json
from PIL import Image
from render import geometry,mosaic,pdf
from datasets import draw_vectors,contours,layers

def compose(g,sources,dem=None,interval=10,base=None):
    im=(base.convert('RGBA') if base is not None else Image.new('RGBA',g[-2:],'#f4f3e9'))
    if im.size!=g[-2:]:raise ValueError('Base size mismatch')
    if dem:im=Image.alpha_composite(im,contours(g,dem,interval)[0])
    if sources:im=Image.alpha_composite(im,draw_vectors(g,sources))
    return im.convert('RGB')
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--inspect');p.add_argument('--config');p.add_argument('--lat',type=float,default=54.6872);p.add_argument('--lon',type=float,default=25.2797);p.add_argument('--paper',choices=['A4','A3'],default='A4');p.add_argument('--landscape',action='store_true');p.add_argument('--scale',type=int,choices=[10000,25000,50000],default=25000);p.add_argument('--output',default='map.pdf');a=p.parse_args()
    if a.inspect:print('\n'.join(layers(a.inspect)));raise SystemExit
    with open(a.config,encoding='utf8') as f:cfg=json.load(f)
    g=geometry(a.lat,a.lon,a.paper,a.landscape,a.scale);service=cfg.get('base');base=mosaic(g,service) if service else None
    if not cfg.get('attribution'):raise ValueError('Source attribution required')
    im=compose(g,cfg.get('sources',[]),cfg.get('dem'),cfg.get('interval',10),base)
    pdf(a.output,g,a.scale,a.lat,a.lon,service or 'detail',im,attribution=cfg['attribution'])
