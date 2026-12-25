import unittest
from fastapi.testclient import TestClient
from unittest.mock import patch
from api import app,custom_image,Sheet
from PIL import Image
class Sources(unittest.TestCase):
 def test_catalog(self):
  c=TestClient(app); self.assertTrue(c.get('/sources').json()['bases'][0]['available'])
 def test_blank(self):
  self.assertEqual(TestClient(app).post('/preview',json={'base':'blank'}).status_code,200)
 def test_unapproved(self):
  self.assertEqual(TestClient(app).post('/preview',json={'base':'aerial'}).status_code,403)
 def test_opacity(self):
  g=(0,0,0,0,32635,(0,0,1,1),2,2)
  with patch('api.config',return_value={'vector_groups':{'osm':[{}]},'attribution':'OSM'}),patch('datasets.draw_vectors',return_value=Image.new('RGBA',(2,2),(0,0,0,255))):
   im,a=custom_image(Sheet(base='blank',overlays={'osm':.5}),g);self.assertEqual(im.getpixel((0,0)),(122,121,116));self.assertEqual(a,'OSM')

 def test_local_grpk_base(self):
  config={'vector_groups':{'grpk':[{}]},'attribution':'fallback',
          'group_attribution':{'grpk':'GRPK CC BY 4.0'}}
  raster=Image.new('RGBA',(2,2),(80,120,40,255))
  geometry=(0,0,0,0,32635,(0,0,1,1),2,2)
  with patch('api.config',return_value=config),patch('datasets.draw_vectors',return_value=raster) as draw:
   outputs=TestClient(app).get('/sources').json()
   self.assertTrue(next(x for x in outputs['bases'] if x['id']=='grpk_local')['available'])
   self.assertFalse(next(x for x in outputs['bases'] if x['id']=='detail')['available'])
   image,credit=custom_image(Sheet(base='grpk_local',overlays={'grpk':.5}),geometry)
   self.assertEqual(image.getpixel((0,0)),(80,120,40))
   self.assertEqual(credit,'GRPK CC BY 4.0')
   draw.assert_called_once()
