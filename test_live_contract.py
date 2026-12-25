import unittest, io, json
from unittest.mock import patch
from PIL import Image
from render import fetch
class ExportContract(unittest.TestCase):
 def test_direct_https(self):
  b=(386000,6059000,390000,6063000); buf=io.BytesIO();Image.new('RGB',(512,512)).save(buf,format='PNG')
  metadata={'href':'http://www.geoportal.lt/temporary.png','extent':dict(zip(('xmin','ymin','xmax','ymax'),b))}
  with patch('urllib.request.urlopen',side_effect=[io.BytesIO(json.dumps(metadata).encode()),io.BytesIO(buf.getvalue())]) as call:
   self.assertEqual(fetch('aerial',32635,b,(512,512)).size,(512,512))
   self.assertIn('f=image',call.call_args.args[0].full_url);self.assertTrue(call.call_args.args[0].full_url.startswith('https://'))
 def test_reject_shift(self):
  metadata={'extent':dict(xmin=0,ymin=0,xmax=4000,ymax=4000)}
  with patch('urllib.request.urlopen',return_value=io.BytesIO(json.dumps(metadata).encode())):
   with self.assertRaises(RuntimeError):fetch('aerial',32635,(386000,6059000,390000,6063000),(512,512))
