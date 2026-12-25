"""Settlement search over the configured local OpenStreetMap extract."""
from functools import lru_cache
import unicodedata

import fiona
from pyproj import Transformer


def normalize(value):
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).split())


@lru_cache(maxsize=2)
def load_places(path, layer, modified):
    places = []
    with fiona.open(path, layer=layer) as source:
        transform = Transformer.from_crs(source.crs, 4326, always_xy=True)
        for feature in source:
            props = feature.properties
            name = props.get("name")
            kind = props.get("fclass")
            if not name or kind not in {"national_capital", "city", "town", "village", "hamlet", "suburb", "locality"}:
                continue
            geometry = feature.geometry
            if geometry is None or geometry.type != "Point":
                continue
            lon, lat = transform.transform(*geometry.coordinates[:2])
            places.append((normalize(name), props.get("population") or 0, name, kind, lat, lon))
    return places


def search_places(places, query, lat, lon):
    key = normalize(query)
    if len(key) < 2:
        return []
    matches = [p for p in places if p[0].startswith(key)]
    matches.sort(key=lambda p: (p[0] != key, -p[1], (p[4]-lat)**2 + (p[5]-lon)**2))
    return [dict(name=name, kind=kind, lat=y, lon=x)
            for _, _, name, kind, y, x in matches[:10]]
