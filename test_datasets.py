import unittest,tempfile
from pathlib import Path
import fiona,rasterio,numpy as np
from rasterio.transform import from_bounds
from datasets import features,draw_vectors,contours,layers
from compose_map import compose
class DatasetTests(unittest.TestCase):
 def test_pipeline(self):
  g=(210,297,190,267,32635,(500000,6000000,501000,6001000),100,100)
  with tempfile.TemporaryDirectory() as tmp:
   p=str(Path(tmp)/'roads.gpkg'); dem=str(Path(tmp)/'dem.tif')
   with fiona.open(p,'w',driver='GPKG',layer='roads',crs='EPSG:32635',schema={'geometry':'LineString','properties':{'fclass':'str'}}) as dst:
    for coords in [[(500100,6000100),(500900,6000900)],[(510000,6010000),(511000,6011000)]]:dst.write({'geometry':{'type':'LineString','coordinates':coords},'properties':{'fclass':'track'}})
   spec=dict(path=p,layer='roads',kind='road',class_field='fclass')
   self.assertEqual(layers(p),['roads']); fs=list(features(g,**spec));self.assertEqual(len(fs),1);self.assertEqual(fs[0][1],'track');self.assertEqual(draw_vectors(g,[spec]).getchannel('A').getextrema(),(0,255))
   with rasterio.open(dem,'w',driver='GTiff',width=100,height=100,count=1,dtype='float32',crs='EPSG:32635',transform=from_bounds(*g[-3],100,100)) as dst:dst.write(np.tile(np.arange(100,dtype='float32'),(100,1)),1)
   im,lines=contours(g,dem,10);self.assertEqual(sorted(set(x[0] for x in lines)),list(range(10,100,10)));self.assertEqual(im.getchannel('A').getextrema(),(0,230));self.assertEqual(compose(g,[spec],dem).size,(100,100))
   with self.assertRaises(ValueError):contours(g,dem,0)

 def test_label_index_matches_linear(self):
  import random
  from datasets import LabelIndex
  rng=random.Random(42)
  for cell in (1,16,128):
   index=LabelIndex(cell); placed=[]
   for _ in range(500):
    x,y=rng.randrange(-100,1000),rng.randrange(-100,1000)
    bounds=(x,y,x+rng.randrange(1,90),y+rng.randrange(1,30)); l,t,r,b=bounds
    padding=rng.randrange(0,10)
    expected=any(l-padding<rr and r+padding>ll and t-padding<bb and b+padding>tt for ll,tt,rr,bb in placed)
    self.assertEqual(index.overlaps(bounds,padding),expected)
    if not expected: index.add(bounds); placed.append(bounds)
