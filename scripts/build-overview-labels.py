"""Extract a compact set of navigation labels for overview zooms."""
from argparse import ArgumentParser
import json
from pathlib import Path

import fiona

parser = ArgumentParser(description=__doc__)
parser.add_argument('source', type=Path)
parser.add_argument('output', type=Path)
args = parser.parse_args()
classes = {'national_capital', 'city', 'town', 'suburb'}
features = []
with fiona.open(args.source, layer='gis_osm_places_free') as places:
    assert places.crs.is_geographic
    for place in places:
        if not place.geometry or place.geometry.type != 'Point':
            continue
        category, name = (place.properties.get(key) for key in ('fclass', 'name'))
        if category in classes and name:
            features.append({
                'type': 'Feature',
                'geometry': {'type': 'Point', 'coordinates': place.geometry.coordinates},
                'properties': {'fclass': category, 'name': name},
            })
features.sort(key=lambda f: (f['properties']['fclass'], f['properties']['name'], f['geometry']['coordinates']))
args.output.write_text(json.dumps({'type': 'FeatureCollection', 'features': features},
                                  ensure_ascii=False, separators=(',', ':')) + '\n')
print(f'{len(features)} overview labels')
