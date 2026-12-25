"""Copy the map layers to a GeoPackage with GDAL-created spatial indexes."""
import argparse
from pathlib import Path

import fiona

LAYERS = ('landuse_a', 'water_a', 'waterways', 'buildings_a', 'roads', 'places')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source')
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Output already exists')
    temporary = args.output.with_suffix('.partial.gpkg')
    if temporary.exists():
        parser.error('Partial output already exists')
    for suffix in LAYERS:
        name = f'gis_osm_{suffix}_free'
        with fiona.open(args.source, layer=name) as src:
            with fiona.open(temporary, 'w', driver='GPKG', layer=name,
                            crs=src.crs, schema=src.schema, SPATIAL_INDEX='YES') as dst:
                dst.writerecords(src)
            print(name, len(src), flush=True)
    temporary.rename(args.output)


if __name__ == '__main__':
    main()
