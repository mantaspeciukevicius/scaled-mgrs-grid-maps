import unittest,tempfile
from pathlib import Path
import fiona
from import_data import inspect,build
class ImportTests(unittest.TestCase):
 def test_inventory_and_config(self):
  with tempfile.TemporaryDirectory() as d:
   p=str(Path(d)/'roads.gpkg')
   with fiona.open(p,'w',driver='GPKG',layer='roads',crs='EPSG:3346',schema={'geometry':'LineString','properties':{'fclass':'str'}}) as f:f.write({'geometry':{'type':'LineString','coordinates':[(500000,6000000),(500100,6000100)]},'properties':{'fclass':'track'}})
   self.assertEqual(inspect(p)['layers'][0]['crs'],'EPSG:3346')
   e=dict(path=p,layer='roads',dataset='osm',category='tracks',kind='track',class_field='fclass',include_classes=['track'],attribution='OpenStreetMap contributors')
   c=build({'vectors':[e]});self.assertEqual(c['vector_groups']['tracks'],c['vector_groups']['osm']);self.assertEqual(c['approved_remote'],[])
   with self.assertRaises(ValueError):build({'vectors':[dict(e,class_field='missing')]})
   with self.assertRaises(ValueError):build({'vectors':[dict(e,attribution='')]})
