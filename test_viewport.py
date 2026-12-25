import unittest,io
from fastapi.testclient import TestClient
from PIL import Image
from api import app
class ViewportTests(unittest.TestCase):
 def test_zoom(self):
  c=TestClient(app);before=c.post('/sheet',json={}).json()
  for z in [.5,1.5,4]:
   r=c.post('/viewport',json={'zoom':z});self.assertEqual(r.status_code,200);self.assertEqual(Image.open(io.BytesIO(r.content)).width,900)
  self.assertEqual(before,c.post('/sheet',json={}).json())
 def test_invalid(self):self.assertEqual(TestClient(app).post('/viewport',json={'zoom':5}).status_code,422)
 def test_permission(self):self.assertEqual(TestClient(app).post('/viewport',json={'base':'aerial'}).status_code,403)
