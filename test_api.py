import base64,json,os,time,unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from api import app
import pymupdf
class API(unittest.TestCase):
 def setUp(self):self.c=TestClient(app)
 def test_health(self):self.assertEqual(self.c.get('/health').json()['status'],'ok')
 def test_sheet(self):
  for paper in ['A4','A3']:
   for landscape in [True,False]:
    for scale in [10000,25000,50000]:
     r=self.c.post('/sheet',json=dict(paper=paper,landscape=landscape,scale=scale));self.assertEqual(r.status_code,200);self.assertEqual(r.json()['grid_mm'],1000000/scale)
 def test_pdf(self):
  r=self.c.post('/pdf',json={});self.assertEqual(r.status_code,200)
  with pymupdf.open(stream=r.content,filetype='pdf') as d:self.assertAlmostEqual(d[0].rect.width*25.4/72,297,places=2)
 def test_preview(self):self.assertTrue(self.c.post('/preview',json={}).content.startswith(b'\x89PNG'))
 def test_coords(self):
  r=self.c.post('/coordinates/encode',json={'lat':54.6872,'lon':25.2797});self.assertEqual(r.status_code,200);self.assertEqual(self.c.post('/coordinates/decode',json=r.json()).status_code,200)
 def test_coordinate_cell_precision(self):
  for precision in range(6):
   encoded=self.c.post('/coordinates/encode',json={'lat':54.6872,'lon':25.2797,'precision':precision})
   self.assertEqual(encoded.status_code,200)
   result=self.c.post('/coordinates/decode',json=encoded.json())
   self.assertEqual(result.status_code,200)
   self.assertEqual(result.json()['cell_m'],10**(5-precision))
 def test_invalid(self):
  for body in [{'scale':1},{'lat':90},{'lon':31},{'path':'/etc/passwd'}]:self.assertEqual(self.c.post('/sheet',json=body).status_code,422)
 def test_remote_disabled(self):
  with patch.dict(os.environ,{'ALLOW_REMOTE':'0'}):self.assertEqual(self.c.post('/pdf',json={'mode':'aerial'}).status_code,403)
 def test_read_only_preview_transport(self):
  for path,kind in [('/preview','image/png'),('/viewport','image/png'),('/pdf','application/pdf')]:
   with self.subTest(path=path):
    response=self.c.get(path,params={'settings':'{}'})
    self.assertEqual(response.status_code,200)
    self.assertEqual(response.headers['content-type'],kind)
    self.assertEqual(response.headers['cache-control'],'no-store')
    self.assertRegex(response.headers['x-request-id'],r'^[0-9a-f]{12}$')
  self.assertEqual(self.c.get('/sheet',params={'settings':'{"scale":50000}'}).json()['grid_mm'],20)
 def test_invalid_preview_query(self):
  for settings in ('not JSON','{"scale":1}','x'*4097):
   response=self.c.get('/preview',params={'settings':settings})
   self.assertEqual(response.status_code,422)
   self.assertIn('x-request-id',response.headers)
 def test_render_job_returns_png_parts_as_json(self):
  start=self.c.get('/map-render/start/viewport/unique-test',params={'settings':'{"width":320,"base":"blank"}'})
  self.assertEqual(start.status_code,202)
  job=start.json()['job']
  self.assertEqual(job,start.headers['x-request-id'])
  for _ in range(100):
   result=self.c.get(f'/map-render/result/{job}')
   if result.json().get('state')=='ready':break
   time.sleep(.02)
  else:self.fail('Viewport job did not finish')
  parts=[self.c.get(f'/map-render/result/{job}/part/{index}').json()
         for index in range(result.json()['parts'])]
  self.assertEqual([part['part'] for part in parts],list(range(len(parts))))
  image=b''.join(base64.b64decode(part['data']) for part in parts)
  self.assertTrue(image.startswith(b'\x89PNG'))
  self.assertEqual(self.c.get(f'/map-render/result/{job}',params={'part':100000}).status_code,416)
  self.assertEqual(result.json()['bytes'],len(image))
  for offset in (0,10):
   piece=self.c.get(f'/map-render/result/{job}/slice/{offset}/64/retry').json()
   self.assertEqual(piece['offset'],offset)
   self.assertEqual(base64.b64decode(piece['data']),image[offset:offset+64])
  self.assertEqual(self.c.get(f'/map-render/result/{job}/slice/0/100000/retry').status_code,416)

 def test_plus_codes(self):
  args={'lat':54.6872,'lon':25.2797}
  for code in ('9G67P56Q+XMP','p56q+xmp'):
   response=self.c.get('/coordinates/plus-code',params={'settings':json.dumps({**args,'text':code})})
   self.assertEqual(response.status_code,200)
   self.assertEqual(response.json()['code'],'9G67P56Q+XMP')
   self.assertAlmostEqual(response.json()['lat'],54.7124625)
   self.assertAlmostEqual(response.json()['lon'],25.189203125)
  self.assertEqual(self.c.get('/coordinates/plus-code',params={'settings':json.dumps({**args,'text':'bad'})}).status_code,422)
 def test_missing_local(self):
  with patch.dict(os.environ,{},clear=True):self.assertEqual(self.c.post('/pdf',json={'mode':'local'}).status_code,503)
