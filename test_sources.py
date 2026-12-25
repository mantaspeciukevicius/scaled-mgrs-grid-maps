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
