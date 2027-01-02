"""Convert the INSPIRE cadastral ZIP to an indexed, geometry-only GeoPackage."""
import argparse
from itertools import islice
from pathlib import Path
import tempfile
from xml.etree import ElementTree
from zipfile import ZipFile

import fiona
from fiona.crs import CRS
import numpy as np

GML = '{http://www.opengis.net/gml/3.2}'
CP = '{http://inspire.ec.europa.eu/schemas/cp/4.0}'


def boundaries(stream):
    events = ElementTree.iterparse(stream, events=('start', 'end'))
    _, root = next(events)
    if root.tag != GML + 'FeatureCollection':
        raise ValueError('Expected an INSPIRE GML feature collection')
    for event, member in events:
        if event != 'end' or member.tag != GML + 'featureMember':
            continue
        parcel = member.find(CP + 'CadastralParcel')
        if parcel is None:
            root.remove(member)
            continue
        geom = parcel.find(CP + 'geometry')
        if geom is None or not len(geom):
            root.remove(member)
            continue
        surface = geom[0]
        if surface.get('srsName') != 'http://www.opengis.net/def/crs/EPSG/0/4258':
            raise ValueError('Unexpected cadastral coordinate system')
        rings = []
        for ring in surface.iter(GML + 'LinearRing'):
            positions = ring.find(GML + 'posList')
            if positions is None or not positions.text or positions.get('srsDimension', '2') != '2':
                raise ValueError('Unexpected INSPIRE ring encoding')
            coords = np.fromstring(positions.text, dtype=float, sep=' ').reshape(-1, 2)
            if (len(coords) < 4 or not np.array_equal(coords[0], coords[-1])
                    or not ((53 <= coords[:, 0]) & (coords[:, 0] <= 57)
                            & (18 <= coords[:, 1]) & (coords[:, 1] <= 30)).all()):
                raise ValueError('Invalid or out-of-range parcel ring')
            # GML EPSG:4258 is latitude/longitude. GIS file coordinates are longitude/latitude.
            rings.append(coords[:, ::-1].tolist())
        if not rings:
            raise ValueError('Parcel has no polygon boundary')
        yield {'geometry': {'type': 'MultiLineString', 'coordinates': rings}, 'properties': {}}
        root.remove(member)


def convert(source, output):
    count = 0
    with ZipFile(source) as bundle:
        candidates = [m for m in bundle.infolist() if m.filename.lower().endswith('.gml')]
        if len(candidates) != 1 or candidates[0].file_size > 16 * 1024**3:
            raise ValueError('Expected one bounded GML archive member')
        with bundle.open(candidates[0]) as stream, tempfile.TemporaryDirectory(dir=output.parent) as tmp:
            staging = Path(tmp) / 'boundaries.gpkg'
            with fiona.open(staging, 'w', driver='GPKG', layer='parcel_boundaries',
                            crs=CRS.from_epsg(4258), SPATIAL_INDEX='YES',
                            schema={'geometry': 'MultiLineString', 'properties': {}}) as dst:
                parcels = boundaries(stream)
                while batch := list(islice(parcels, 5000)):
                    dst.writerecords(batch)
                    count += len(batch)
                    if count % 100000 == 0:
                        print(f'{count:,} parcel boundaries written', flush=True)
            if not count:
                raise ValueError('No parcels were imported')
            staging.chmod(0o644)
            staging.replace(output)
    print(f'{count:,} parcel boundaries indexed in {output}', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    convert(args.source, args.output)
