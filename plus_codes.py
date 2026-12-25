"""Decode Open Location Codes using local settlement names as references."""
from openlocationcode import openlocationcode as olc


def decode_plus_code(text, reference, places=None):
    parts = text.strip().split(maxsplit=1)
    if not parts:
        raise ValueError('Paste a Plus Code.')
    code = parts[0].rstrip(',').upper()
    if olc.isShort(code):
        if len(parts) == 2:
            town, _, suffix = parts[1].partition(',')
            reference = place_reference(town.strip(), places, 'city municipality' in suffix.casefold())
        code = olc.recoverNearest(code, *reference)
    elif not olc.isFull(code):
        raise ValueError('Enter a valid Google Maps Plus Code.')
    area = olc.decode(code)
    return dict(lat=area.latitudeCenter, lon=area.longitudeCenter, code=code)


def place_reference(town, places, city=False):
    if not places:
        raise ValueError('Local settlement lookup is unavailable. Paste the full Plus Code.')
    import fiona
    from pyproj import Transformer

    # Fiona receives a SQL string. Quote apostrophes inside the name literal.
    quoted = town.replace("'", "''")
    with fiona.open(places['path'], layer=places['layer']) as dataset:
        transform = Transformer.from_crs(dataset.crs, 4326, always_xy=True)
        matches = []
        cities = []
        for feature in dataset.filter(where=f"name = '{quoted}' COLLATE NOCASE"):
            if feature.geometry and feature.geometry.type == 'Point':
                lon, lat = transform.transform(*feature.geometry.coordinates[:2])
                matches.append((lat, lon))
                if feature.properties.get('fclass') in ('city','national_capital'):
                    cities.append((lat, lon))
    candidates = cities if city or cities else matches
    if len(candidates) != 1:
        raise ValueError(f'Could not identify “{town}” uniquely. Paste the full Plus Code.')
    return candidates[0]
