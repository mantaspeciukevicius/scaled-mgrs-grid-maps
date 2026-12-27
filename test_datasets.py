import unittest,tempfile
from pathlib import Path
import fiona,rasterio,numpy as np
from rasterio.transform import from_bounds
from datasets import features,draw_vectors,contours,layers
from compose_map import compose
class DatasetTests(unittest.TestCase):
 def test_pipeline(self):
  g=(210,297,190,267,32635,(500000,6000000,501000,6001000),100,100)
  with tempfile.TemporaryDirectory() as tmp:
   p=str(Path(tmp)/'roads.gpkg'); dem=str(Path(tmp)/'dem.tif')
   with fiona.open(p,'w',driver='GPKG',layer='roads',crs='EPSG:32635',schema={'geometry':'LineString','properties':{'fclass':'str'}}) as dst:
    for coords in [[(500100,6000100),(500900,6000900)],[(510000,6010000),(511000,6011000)]]:dst.write({'geometry':{'type':'LineString','coordinates':coords},'properties':{'fclass':'track'}})
   spec=dict(path=p,layer='roads',kind='road',class_field='fclass')
   self.assertEqual(layers(p),['roads']); fs=list(features(g,**spec));self.assertEqual(len(fs),1);self.assertEqual(fs[0][1],'track');self.assertEqual(draw_vectors(g,[spec]).getchannel('A').getextrema(),(0,255))
   with rasterio.open(dem,'w',driver='GTiff',width=100,height=100,count=1,dtype='float32',crs='EPSG:32635',transform=from_bounds(*g[-3],100,100)) as dst:dst.write(np.tile(np.arange(100,dtype='float32'),(100,1)),1)
   im,lines=contours(g,dem,10);self.assertEqual(sorted(set(x[0] for x in lines)),list(range(10,100,10)));self.assertEqual(im.getchannel('A').getextrema(),(0,230));self.assertEqual(compose(g,[spec],dem).size,(100,100))
   with self.assertRaises(ValueError):contours(g,dem,0)

 def test_label_index_matches_linear(self):
  import random
  from datasets import LabelIndex
  rng=random.Random(42)
  for cell in (1,16,128):
   index=LabelIndex(cell); placed=[]
   for _ in range(500):
    x,y=rng.randrange(-100,1000),rng.randrange(-100,1000)
    bounds=(x,y,x+rng.randrange(1,90),y+rng.randrange(1,30)); l,t,r,b=bounds
    padding=rng.randrange(0,10)
    expected=any(l-padding<rr and r+padding>ll and t-padding<bb and b+padding>tt for ll,tt,rr,bb in placed)
    self.assertEqual(index.overlaps(bounds,padding),expected)
    if not expected: index.add(bounds); placed.append(bounds)

 def test_shared_elevation_render(self):
  from unittest.mock import patch
  import api, local_layers
  g=(210,297,190,267,32635,(500000,6000000,501000,6001000),100,100)
  a=np.tile(np.arange(100,dtype='float32'),(100,1))
  cfg={'dem':'test','attribution':'test'}
  catalog={'bases':[{'id':'blank','available':True}], 'overlays':[{'id':k,'available':True} for k in ('hillshade','contours')]}
  settings=api.Sheet(base='blank',overlays={'hillshade':.4,'contours':.8})
  from PIL import Image
  expected=Image.new('RGBA',g[-2:],'#f4f3e9')
  with patch('local_layers.elevation',return_value=a),patch('datasets.elevation',return_value=a):
   for k in api.OVERLAY_ORDER:
    if k not in settings.overlays:continue
    layer=local_layers.hillshade(g,'test') if k=='hillshade' else contours(g,'test',settings.interval)[0]
    layer.putalpha(layer.getchannel('A').point(lambda v:round(v*settings.overlays[k])))
    expected=Image.alpha_composite(expected,layer)
  with patch.object(api,'config',return_value=cfg),patch.object(api,'sources',return_value=catalog),patch('local_layers.elevation',return_value=a) as load,patch('datasets.elevation',side_effect=AssertionError('duplicate read')):
   actual,_=api.custom_image(settings,g)
   self.assertEqual(load.call_count,1)
   self.assertEqual(actual.tobytes(),expected.convert('RGB').tobytes())

 def test_render_resource_caches(self):
  from datasets import coordinate_transformer,label_font
  from concurrent.futures import ThreadPoolExecutor
  a=coordinate_transformer(4326,32635)
  self.assertIs(a,coordinate_transformer(4326,32635))
  self.assertEqual(a.transform(25,55),coordinate_transformer(4326,32635).transform(25,55))
  f=label_font(12);self.assertIs(f,label_font(12));self.assertIsNot(f,label_font(12,True))
  with ThreadPoolExecutor(max_workers=1) as pool:
   other=pool.submit(label_font,12).result()
   self.assertIsNot(f,other)


def test_batched_projection_matches_scalar_clipping_and_repair():
    from shapely import transform
    from shapely.geometry import LineString, Point, Polygon, box
    from datasets import _project_batch, coordinate_transformer

    projection = coordinate_transformer(4326, 32635)
    x, y = projection.transform(25, 55)
    clip = box(x-500, y-500, x+500, y+500)
    inputs = [
        Point(25, 55),
        Point(25.5, 55),
        LineString([(24.98, 55), (25.03, 55)]),
        Polygon([(25, 55), (25.002, 55.002), (25, 55.002), (25.002, 55)]),
    ]
    batch = [(geom, ('road', str(i))) for i, geom in enumerate(inputs)]
    expected = []
    for geom, style in batch:
        projected = transform(geom, projection.transform, interleaved=False)
        if not projected.is_valid:
            projected = projected.buffer(0)
        clipped = projected.intersection(clip)
        if not clipped.is_empty:
            expected.append((clipped.wkb, *style))
    assert [(g.wkb, k, n) for g, k, n in _project_batch(batch, projection, clip)] == expected


def test_features_keep_names_and_classes_across_batch_boundaries(tmp_path):
    path = str(tmp_path / 'paths.gpkg')
    g = (210, 297, 190, 267, 32635, (500000, 6000000, 501000, 6001000), 100, 100)
    schema = {'geometry': 'LineString', 'properties': {'name':'str', 'category':'str'}}
    with fiona.open(path, 'w', driver='GPKG', layer='paths', crs='EPSG:32635', schema=schema) as dst:
        dst.writerecords({
            'geometry': {'type': 'LineString', 'coordinates': [(499990, 6000001+i), (500500, 6000001+i)]},
            'properties': {'name': str(i), 'category': 'track' if i%2 else 'primary'}
        } for i in range(257))
    rows = list(features(g, path, 'paths', 'road', name_field='name', class_field='category'))
    assert len(rows) == 257
    for geom, kind, name in rows:
        i = int(name)
        assert kind == ('track' if i%2 else 'road')
        assert geom.bounds == (500000, 6000001+i, 500500, 6000001+i)
    assert {name for _, _, name in rows} == {str(i) for i in range(257)}
