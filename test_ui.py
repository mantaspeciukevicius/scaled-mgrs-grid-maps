import unittest
from fastapi.testclient import TestClient
from api import app
class UI(unittest.TestCase):
 def test_assets(self):
  c=TestClient(app)
  for p in ['/','/static/app.js','/static/style.css']:self.assertEqual(c.get(p).status_code,200)
 def test_move(self):
  c=TestClient(app);r=c.post('/move',json={'east_fraction':0.1,'north_fraction':0.1});self.assertEqual(r.status_code,200);self.assertGreater(r.json()['lon'],25.2797);self.assertGreater(r.json()['lat'],54.6872)
 def test_move_invalid(self):self.assertEqual(TestClient(app).post('/move',json={'east_fraction':3,'north_fraction':0}).status_code,422)

 def test_script_order(self):
  c=TestClient(app); html=c.get('/').text
  scripts=['navigation_tiles.js','app.js','render-client.js','print-preview.js','location.js','print-controls.js','print-drag.js','map-settings.js','workspace.js','startup.js']
  positions=[html.index('/static/'+name+'?') for name in scripts]
  self.assertEqual(positions,sorted(positions))
  for name in scripts:self.assertEqual(c.get('/static/'+name).status_code,200)
