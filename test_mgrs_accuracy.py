import unittest, math, subprocess, shutil
from mgrs_lt import encode,decode
from render import geometry

# Independent grid lettering using ASCII arithmetic, with omitted I/O.
def letter(i):
    return 'ABCDEFGHJKLMNPQRSTUVWXYZ'[i]
def reference(lat,lon,p):
    z=34 if lon<24 else 35
    out=subprocess.check_output(['cs2cs','-f','%.9f','+proj=longlat','+datum=WGS84','+to','+proj=utm',f'+zone={z}','+datum=WGS84'],input=f'{lon} {lat}\n',text=True)
    e,n=map(float,out.split()[:2]); a=int(e//100000); b=int(n//100000)
    prefix=f'{z}'+('U' if lat<56 else 'V')+letter(((z-1)%3)*8+a-1)+letter((b+5*(1-z%2))%20)
    return prefix+(f'{int(e%100000//10**(5-p)):0{p}d}{int(n%100000//10**(5-p)):0{p}d}' if p else ''),e,n

class Accuracy(unittest.TestCase):
    @unittest.skipUnless(shutil.which('cs2cs'),'PROJ CLI unavailable')
    def test_reference(self):
        for lat in [53.9,54.6872,55.7,55.999999,56,56.000001,56.4]:
            for lon in [21.14,23.999999,24,24.000001,25.2797,26.5]:
                for p in range(6):
                    ref,e,n=reference(lat,lon,p)
                    with self.subTest(lat=lat,lon=lon,p=p):
                        self.assertEqual(encode(lat,lon,p),ref)
                        d=decode(ref); self.assertLessEqual(d['easting']-1e-6,e); self.assertLess(e,d['easting']+d['cell_m']+1e-6); self.assertLessEqual(d['northing']-1e-6,n); self.assertLess(n,d['northing']+d['cell_m']+1e-6)
    def test_float_boundary(self):
        self.assertTrue(encode(55,math.nextafter(24,-math.inf)).startswith('34U'))
        self.assertTrue(encode(55,24).startswith('35U'))
    def test_bands(self):
        self.assertTrue(encode(math.nextafter(56,-math.inf),25).startswith('35U'))
        self.assertTrue(encode(56,25).startswith('35V'))
