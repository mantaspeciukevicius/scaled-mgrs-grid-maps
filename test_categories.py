import unittest,tempfile
from unittest.mock import patch
from pathlib import Path
import fiona
from datasets import features
from api import app,Sheet,custom_image
from fastapi.testclient import TestClient
from PIL import Image
class Categories(unittest.TestCase):
 def test_filter(self):
  g=(0,0,0,0,32635,(500000,6000000,501000,6001000),100,100)
  with tempfile.TemporaryDirectory() as d:
   p=str(Path(d)/'roads.gpkg')
   with fiona.open(p,'w',driver='GPKG',layer='roads',crs='EPSG:32635',schema={'geometry':'LineString','properties':{'fclass':'str'}}) as dst:
    for c in ['track','primary']:dst.write({'geometry':{'type':'LineString','coordinates':[(500100,6000100),(500900,6000900)]},'properties':{'fclass':c}})
   spec=dict(path=p,layer='roads',kind='road',class_field='fclass')
   self.assertEqual([x[1] for x in features(g,**spec,include_classes=['track'])],['track'])
   self.assertEqual([x[1] for x in features(g,**spec,exclude_classes=['track'])],['road'])
 def test_category(self):
  g=(0,0,0,0,32635,(0,0,1,1),2,2)
  with patch('api.config',return_value={'vector_groups':{'tracks':[{}]},'attribution':'OSM'}),patch('datasets.draw_vectors',return_value=Image.new('RGBA',(2,2),'black')):
   self.assertEqual(custom_image(Sheet(base='blank',overlays={'tracks':1}),g)[0].getpixel((0,0)),(0,0,0))
 def test_legacy_approval(self):
  with patch.dict('os.environ',{'ALLOW_REMOTE':'1'}),patch('api.config',return_value={}):
   self.assertEqual(TestClient(app).post('/preview',json={'mode':'aerial'}).status_code,403)
