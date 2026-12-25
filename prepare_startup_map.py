"""Generate the optional local OpenStreetMap frame embedded in the home page."""
import argparse
import io
from pathlib import Path
import tempfile

import httpx
from PIL import Image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--url', default='http://127.0.0.1:8769')
    args = parser.parse_args()
    response = httpx.get(
        args.url.rstrip('/') + '/viewport', params={'settings': '{"base":"osm","zoom":2,"scale":50000,"navigation":true,"grid":false}'},
        timeout=120,
    )
    response.raise_for_status()
    with Image.open(io.BytesIO(response.content)) as raster:
        output = io.BytesIO()
        raster.thumbnail((900,900),Image.Resampling.LANCZOS)
        raster.convert('RGB').save(output, format='JPEG', quality=63, optimize=True)
    data = output.getvalue()
    if len(data) > 512 * 1024:
        raise ValueError('Startup map exceeds the 512 KiB embedding limit')
    with tempfile.NamedTemporaryFile(dir=args.output.parent, delete=False) as file:
        file.write(data)
        temporary = Path(file.name)
    temporary.chmod(0o644)
    temporary.replace(args.output)


if __name__ == '__main__':
    main()
