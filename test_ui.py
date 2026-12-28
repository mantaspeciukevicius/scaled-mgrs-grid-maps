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


def test_home_gzip_negotiation():
    client = TestClient(app)
    plain = client.get('/', headers={'Accept-Encoding':'gzip;q=0, identity'})
    packed = client.get('/', headers={'Accept-Encoding':'br, gzip'})
    assert 'content-encoding' not in plain.headers
    assert packed.headers['content-encoding'] == 'gzip'
    assert packed.headers['vary'] == plain.headers['vary'] == 'Accept-Encoding'
    assert packed.content == plain.content
    assert int(packed.headers['content-length']) < len(plain.content)


def test_static_variants_and_revalidation(tmp_path):
    import gzip
    from api import FrontendFiles
    data = b'const value = 42;'
    (tmp_path/'app.js').write_bytes(data)
    (tmp_path/'app.js.gz').write_bytes(gzip.compress(data))
    client = TestClient(FrontendFiles(tmp_path))
    packed = client.get('/app.js', headers={'Accept-Encoding':'gzip'})
    plain = client.get('/app.js', headers={'Accept-Encoding':'identity'})
    assert packed.content == plain.content == data
    assert 'javascript' in packed.headers['content-type']
    assert packed.headers['content-encoding'] == 'gzip'
    assert plain.headers['etag'] != packed.headers['etag']
    assert 'content-encoding' not in plain.headers
    assert client.get('/app.js', headers={'Accept-Encoding':'gzip',
                      'If-None-Match':packed.headers['etag']}).status_code == 304
    assert client.get('/app.js', headers={'Range':'bytes=0-4'}).content == b'const'


def test_frontend_asset_revision():
    from api import frontend_revision
    from fastapi.testclient import TestClient
    from api import app
    html = TestClient(app).get('/').text
    assert '/static/workspace.js?v=' + frontend_revision() in html
    assert 'v=share-v47' not in html


def test_retired_aerial_source():
    from api import sources
    assert 'aerial2' not in {source['id'] for source in sources()['bases']}
