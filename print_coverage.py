"""Advisory checks only. The renderer still validates the requested data."""

from functools import lru_cache
import logging
from pathlib import Path
import fiona
from shapely import box, transform, union_all, prepare
from shapely.geometry import shape
from local_layers import elevation, ElevationCoverageError
from mgrs_lt import transform as utm

logger = logging.getLogger("uvicorn.error")


@lru_cache(maxsize=2)
def land_area(path, revision):
    # County polygons stop at the coast. The national polygon includes sea.
    if "gis_osm_adminareas_a_free" not in fiona.listlayers(path):
        return None
    with fiona.open(path, layer="gis_osm_adminareas_a_free") as src:
        if not src.crs or not src.crs.is_geographic:
            return None
        counties = [
            shape(f.geometry) for f in src.filter(where="fclass='admin_level4'")
        ]
    if len(counties) != 10:
        return None
    area = union_all(counties)
    prepare(area)
    return area


def warnings_for(g, config, terrain):
    warnings = []
    layers = config.get("vector_groups", {}).get("osm", [])
    if layers:
        try:
            path = layers[0]["path"]
            area = land_area(path, Path(path).stat().st_mtime_ns)
            if area is not None:
                footprint = transform(
                    box(*g[5]).segmentize(500),
                    utm(g[4] - 32600, True).transform,
                    interleaved=False,
                )
                if not area.intersects(footprint):
                    warnings.append(
                        "Outside Lithuanian county boundaries. Local maps may be blank."
                    )
                elif not area.covers(footprint):
                    warnings.append(
                        "Near a border or the coast. Parts of this sheet may be blank."
                    )
            else:
                warnings.append("Local boundary coverage is unknown.")
        except Exception:
            logger.warning("Boundary lookup unavailable", exc_info=True)
            warnings.append("Local boundary coverage is unknown.")
    else:
        warnings.append("Local boundary coverage is unknown.")
    if terrain:
        try:
            elevation((*g[:6], 64, 64), config["dem"])
        except ElevationCoverageError:
            warnings.append(
                "Elevation coverage looks incomplete. Turn off contours and hillshade or move the map."
            )
        except Exception:
            warnings.append("Elevation coverage could not be checked.")
    return warnings
