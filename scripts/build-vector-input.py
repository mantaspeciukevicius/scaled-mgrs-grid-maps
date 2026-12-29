"""Stream Lithuania's existing indexed OSM layers to newline GeoJSON."""
from argparse import ArgumentParser
import json
from pathlib import Path
import sys
import fiona
from shapely import to_geojson
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from print_coverage import land_area

parser=ArgumentParser(description=__doc__)
parser.add_argument('source', type=Path)
source=parser.parse_args().source.resolve()
layers={'land':'landuse_a','water':'water_a','streams':'waterways','roads':'roads',
        'buildings':'buildings_a','places':'places','rail':'railways'}
major={'motorway','trunk','primary','secondary','tertiary'}
tracks={'track','track_grade1','track_grade2','track_grade3','track_grade4','track_grade5','path','footway','cycleway','bridleway'}
area=land_area(str(source),source.stat().st_mtime_ns)
assert area is not None
Path('coverage.json').write_text(to_geojson(area.simplify(.001,preserve_topology=True)))
for name,suffix in layers.items():
    count=0
    with fiona.open(source,layer=f'gis_osm_{suffix}_free') as layer, open(f'{name}.geojsonseq','w') as stream:
        assert layer.crs.is_geographic
        for record in layer:
            if record.geometry is None:
                continue
            props={k:record.properties[k] for k in ('fclass','name') if record.properties.get(k)}
            cls=props.get('fclass','')
            minimum={'land':8,'water':8,'streams':10,'roads':12,'buildings':13,'places':11,'rail':11}[name]
            if name=='roads':
                minimum=9 if cls in major else 11 if cls in tracks else 12
            if name=='places':
                if not props.get('name'):
                    continue
                minimum={'national_capital':8,'city':8,'town':9,'village':10,'suburb':11}.get(cls,12)
            feature={'type':'Feature','geometry':{'type':record.geometry.type,'coordinates':record.geometry.coordinates},
                     'properties':props,'tippecanoe':{'minzoom':minimum}}
            stream.write(json.dumps(feature,ensure_ascii=False,separators=(',',':'))+'\n')
            count+=1
    print(name,count,flush=True)
