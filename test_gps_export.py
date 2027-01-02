import io
import json

import pytest
from PIL import Image

from api import georeference_png
from render import geometry


@pytest.mark.parametrize('lon, epsg', [(21.1, 32634), (25.28, 32635)])
@pytest.mark.parametrize('landscape', [False, True])
def test_export_preserves_pixels_and_places_print_frame(lon, epsg, landscape):
    sheet = geometry(54.9, lon, 'A4', landscape, 10000)
    page_width, page_height, _, _, _, bounds, *_ = sheet
    pixels_per_mm = 300 / 25.4
    image = Image.new('RGB', (3508, 3508), '#b6a69a')
    stream = io.BytesIO()
    image.save(stream, format='PNG')
    source = stream.getvalue()
    output = georeference_png(source, sheet)

    with Image.open(io.BytesIO(output)) as png:
        ref = json.loads(png.info['MGRS-Map'])
        assert ref['epsg'] == epsg
        assert ref['bounds'] == list(bounds)
        assert ref['frame'] == pytest.approx([
            10 * pixels_per_mm, 10 * pixels_per_mm,
            (page_width - 20) * pixels_per_mm, (page_height - 30) * pixels_per_mm,
        ])
        png.verify()

    # Every existing chunk, including compressed image data, remains byte-for-byte identical.
    chunk_length = int.from_bytes(output[33:37], 'big')
    assert output[:33] + output[45 + chunk_length:] == source
