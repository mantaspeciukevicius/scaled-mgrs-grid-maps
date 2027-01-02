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


def test_topographic_base_ignores_extra_contours(monkeypatch):
    import api

    received = []

    def spy(settings, geometry):
        received.append(settings)
        return None, None

    monkeypatch.setattr(api, 'custom_image', spy)
    for base in ('topo', 'osm'):
        api.image(api.Sheet(base=base, contours=True, overlays={'contours': .8, 'hillshade': .4}), None)
    topo, osm = received
    assert not topo.contours and topo.overlays == {}
    assert osm.contours and osm.overlays == {'contours': .8, 'hillshade': .4}
    bases = {base['id']: base for base in api.sources()['bases']}
    assert bases['topo']['includes_contours']
    assert not bases['detail']['includes_contours'] and not bases['osm']['includes_contours']


def test_config_cache_refresh_and_isolation(tmp_path, monkeypatch):
    import api
    from unittest.mock import patch
    from pathlib import Path
    p=tmp_path/'config.json'; p.write_text('{"nested":{"value":1}}')
    monkeypatch.setenv('MAP_CONFIG',str(p))
    api._read_config.cache_clear()
    original=Path.read_text
    reads=[]
    def read(path,*args,**kwargs):
        reads.append(path); return original(path,*args,**kwargs)
    with patch.object(Path,'read_text',read):
        a=api.config(); a['nested']['value']=99
        assert api.config()['nested']['value']==1 and len(reads)==1
        p.write_text('{"nested":{"value":2}}')
        assert api.config()['nested']['value']==2 and len(reads)==2
        q=tmp_path/'replacement'; q.write_text('{"nested":{"value":3}}'); q.replace(p)
        assert api.config()['nested']['value']==3 and len(reads)==3
        monkeypatch.delenv('MAP_CONFIG')
        assert api.config()=={}
    api._read_config.cache_clear()


def test_overlay_compatibility_catalog():
    from fastapi.testclient import TestClient
    from api import app, OVERLAY_ORDER
    catalog = TestClient(app).get('/sources').json()
    rules = {b['id']: set(b['compatible_overlays']) for b in catalog['bases']}
    terrain = {'contours', 'hillshade', 'compartments'}
    assert rules == {
        'topo': {'parcels'}, 'detail': terrain | {'parcels'}, 'grpk_local': terrain | {'parcels'},
        'osm': terrain | {'forest_lines', 'forest_boundaries', 'wetlands', 'parcels'},
        'aerial': set(OVERLAY_ORDER), 'blank': set(OVERLAY_ORDER),
    }
    for base in catalog['bases']:
        assert base['compatible_overlays'] == [k for k in OVERLAY_ORDER if k in rules[base['id']]]


def test_backend_drops_redundant_layers_before_rendering():
    import api
    g=(0,0,0,0,32635,(0,0,1,1),2,2)
    cfg={'vector_groups':{'grpk':[{}]},'attribution':'GRPK'}
    raster=Image.new('RGBA',(2,2),(80,120,40,255))
    original=Sheet(base='grpk_local',overlays={'grpk':1,'names':1,'roads':1})
    with patch('api.config',return_value=cfg),patch('datasets.draw_vectors',return_value=raster) as draw:
        result,credit=api.custom_image(original,g)
        draw.assert_called_once()
        assert result.getpixel((0,0))==(80,120,40)
    assert len(original.overlays)==3


def test_backend_normalizes_all_active_sources():
    import api
    for base,allowed in api.OVERLAY_COMPATIBILITY.items():
        s=Sheet(base=base,contours=True,overlays=dict.fromkeys(api.OVERLAY_ORDER,.7))
        clean=api.normalize_overlays(s)
        assert set(clean.overlays)==allowed
        assert clean.contours==('contours' in allowed)
        assert api.normalize_overlays(clean)==clean
