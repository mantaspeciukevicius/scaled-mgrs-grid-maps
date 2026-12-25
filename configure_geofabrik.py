"""Configure the inspected Geofabrik Lithuania GeoPackage schema."""
import argparse
import json
from pathlib import Path

from import_data import build

OSM_CREDIT = '© OpenStreetMap contributors (ODbL), openstreetmap.org/copyright'
DEM_CREDIT = (
    'Produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence '
    'and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; '
    'all rights reserved.'
)
TRACKS = ['track', 'path', 'footway', 'bridleway', 'cycleway', 'steps',
          *(f'track_grade{i}' for i in range(1, 6))]


def configure(path, dem):
    def layer(suffix, category, kind, **fields):
        return dict(path=path, layer='gis_osm_' + suffix + '_free', category=category,
                    kind=kind, attribution=OSM_CREDIT, dataset='osm', **fields)

    vectors = [
        layer('landuse_a', 'forest', 'forest', class_field='fclass', include_classes=['forest']),
        layer('water_a', 'water', 'water'),
        layer('waterways', 'water', 'water'),
        layer('buildings_a', 'buildings', 'building'),
        layer('roads', 'roads', 'road', class_field='fclass', exclude_classes=TRACKS),
        layer('roads', 'tracks', 'track', class_field='fclass', include_classes=TRACKS),
        layer('places', 'names', 'name', name_field='name'),
        layer('roads', 'names', 'name', name_field='name', class_field='fclass',
              exclude_classes=TRACKS),
    ]
    manifest = {'vectors': vectors}
    if dem:
        manifest['dem'] = {'path': dem, 'attribution': DEM_CREDIT}
    config = build(manifest)
    config['group_attribution'] = {entry['category']: OSM_CREDIT for entry in vectors}
    config['group_attribution'].update(osm=OSM_CREDIT, dem=DEM_CREDIT)
    return config


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('geopackage')
    parser.add_argument('output', type=Path)
    parser.add_argument('--dem')
    parser.add_argument('--container-data', action='store_true',
                        help='Use /data/pilot paths for inspected host files')
    args = parser.parse_args()
    config = configure(args.geopackage, args.dem)
    if args.container_data:
        for specs in config['vector_groups'].values():
            for spec in specs:
                spec['path'] = '/data/pilot/' + Path(spec['path']).name
        if config['dem']:
            config['dem'] = '/data/pilot/' + Path(config['dem']).name
    args.output.write_text(json.dumps(config, indent=2, ensure_ascii=False) + '\n')
