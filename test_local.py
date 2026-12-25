import unittest,tempfile,json
from pathlib import Path
import numpy as np
import rasterio
from rasterio.transform import from_bounds
from local_layers import overlay,elevation,hillshade
class LocalTests(unittest.TestCase):
 def test_layers(self):
  g=(210,297,190,267,32635,(500000,6000000,501000,6001000),100,100)
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'roads.json';p.write_text(json.dumps({'features':[{'geometry':{'type':'LineString','coordinates':[[500100,6000100],[500900,6000900]]},'properties':{'kind':'road'}}]}))
   im=overlay(g,p,32635);self.assertEqual(im.getchannel('A').getextrema(),(0,255));self.assertEqual(im.size,(100,100))
   p=Path(d)/'dem.tif'
   with rasterio.open(p,'w',driver='GTiff',width=100,height=100,count=1,dtype='float32',crs='EPSG:32635',transform=from_bounds(*g[-3],100,100)) as ds:ds.write(np.tile(np.arange(100,dtype='float32'),(100,1)),1)
   self.assertTrue(np.isfinite(elevation(g,p)).all());self.assertEqual(hillshade(g,p).size,(100,100))
if __name__=='__main__':unittest.main()
