import unittest, tempfile
from pathlib import Path
from PIL import Image
import pymupdf
from render import geometry,tiles,mosaic,pdf,RemoteCoverageError
class Tests(unittest.TestCase):
 def test_all_formats(self):
  for paper in ['A4','A3']:
   for land in [False,True]:
    for scale in [10000,25000,50000]:
     g=geometry(54.6872,25.2797,paper,land,scale);pw,ph,w,h,sr,b,W,H=g
     self.assertAlmostEqual(b[2]-b[0],w*scale/1000);self.assertAlmostEqual(b[3]-b[1],h*scale/1000)
     ts=list(tiles(b,W,H));self.assertEqual(sum((r-l)*(d-t) for (l,t,r,d),_ in ts),W*H)
     with tempfile.TemporaryDirectory() as d:
      f=Path(d)/'test.pdf';pdf(f,g,scale,54.6872,25.2797,'topo');doc=pymupdf.open(f);page=doc[0];self.assertAlmostEqual(page.rect.width,pw*72/25.4,places=3);self.assertAlmostEqual(page.rect.height,ph*72/25.4,places=3)
      xs=sorted(set(round(i[1].x,3) for dr in page.get_drawings() for i in dr['items'] if i[0]=='l' and i[1].x==i[2].x));self.assertTrue(any(abs((v-u)-1000000/scale*72/25.4)<.002 for u,v in zip(xs,xs[1:])))
 def test_mosaic(self):
  g=geometry(55.7,21.14,'A4',False,25000,100);self.assertEqual(g[4],32634)
  def loader(service,sr,b,size):
   im=Image.new('RGB',size,(11,22,33));im.putpixel((0,0),(255,255,255));return im
  im=mosaic(g,'topo',loader);self.assertEqual(im.size,g[-2:]);self.assertEqual(im.getpixel((1,1)),(11,22,33))
 def test_parallel_mosaic_matches_serial(self):
  import threading
  from render import render_cancelled
  g=geometry(54.6872,25.2797,'A3',True,25000)
  barrier=threading.Barrier(2); calls=[]; lock=threading.Lock(); event=threading.Event()
  def color(b): return (int(b[0])%256,int(b[1])%256,33)
  def loader(service,sr,b,size):
   self.assertIs(render_cancelled.get(),event)
   with lock:
    calls.append(b); first=len(calls)<=2
   if first: barrier.wait(timeout=5)
   return Image.new('RGB',size,color(b))
  expected=Image.new('RGB',g[-2:])
  for (l,t,r,d),b in tiles(g[5],*g[-2:],limit=2048): expected.paste(Image.new('RGB',(r-l,d-t),color(b)),(l,t))
  token=render_cancelled.set(event)
  try: actual=mosaic(g,'topo',loader)
  finally: render_cancelled.reset(token)
  self.assertEqual(actual.tobytes(),expected.tobytes())
 def test_blank_providers(self):
  from render import SERVICES
  g=geometry(55.265,25.775,'A4',True,25000,40)
  for service,name in SERVICES.items():
   with self.subTest(service=service), self.assertRaisesRegex(RemoteCoverageError,name+' returned a blank map'):
    mosaic(g,service,lambda s,sr,b,size:Image.new('RGB',size,'white'))
 def test_boundary(self):
  with self.assertRaises(ValueError):geometry(55,24,'A3',True,50000,require_single_zone=True)
if __name__=='__main__':unittest.main(verbosity=2)
