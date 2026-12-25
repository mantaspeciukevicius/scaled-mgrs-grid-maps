"""Generate and digitally measure real local maps through the running HTTP API."""
import argparse
import hashlib
import json
from pathlib import Path
import time

import httpx
import pymupdf

CENTRES = {'vilnius': (54.6872, 25.2797), 'labanoras': (55.265, 25.775)}


def verify(document, paper, landscape, scale, credit='OpenStreetMap'):
    page = document[0]
    mm = 25.4 / 72
    sheet = (210, 297) if paper == 'A4' else (297, 420)
    if landscape:
        sheet = sheet[::-1]
    assert len(document) == 1
    assert all(abs(a * mm - b) < .02 for a, b in zip((page.rect.width, page.rect.height), sheet))
    assert page.get_images()
    text = page.get_text()
    assert credit in text and '100 mm' in text
    assert 'CALIBRATION ONLY' not in text
    lines = [
        item[1:] for drawing in page.get_drawings()
        for item in drawing['items'] if item[0] == 'l'
    ]
    vertical = sorted(a.x * mm for a, b in lines if abs(a.x - b.x) < .01 and abs(abs(a.y-b.y)*mm-(sheet[1]-30))<.02)
    assert len(vertical) >= 2
    grid_mm = 1_000_000 / scale
    assert all(abs(b - a - grid_mm) < .02 for a, b in zip(vertical, vertical[1:]))
    horizontal = sorted(
        a.y * mm for a, b in lines
        if abs(a.y - b.y) < .01 and abs(abs(a.x-b.x)*mm-(sheet[0]-20))<.02
    )
    assert len(horizontal) >= 2
    assert all(abs(b - a - grid_mm) < .02 for a, b in zip(horizontal, horizontal[1:]))
    assert any(abs(abs(a.x - b.x) * mm - 100) < .02 and abs(a.y - b.y) < .01 for a, b in lines)
    return grid_mm


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='http://127.0.0.1:8769')
    parser.add_argument('--out', type=Path, default=Path('validation'))
    parser.add_argument('--base', choices=('osm','grpk_local'), default='osm')
    parser.add_argument('--sample', action='store_true', help='One A4 landscape sheet per location')
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    records = []
    with httpx.Client(base_url=args.url, timeout=180) as client:
        for location, (lat, lon) in CENTRES.items():
            for paper in ('A4', 'A3'):
                for landscape in (False, True):
                    for scale in (25000, 50000):
                        if args.sample and (paper,landscape,scale)!=('A4',True,25000):
                            continue
                        payload = dict(lat=lat, lon=lon, paper=paper, landscape=landscape,
                                       scale=scale, base=args.base, overlays={'contours': .85})
                        orientation = 'landscape' if landscape else 'portrait'
                        name = f'{location}-{paper}-{orientation}-{scale}'
                        start = time.perf_counter()
                        response = client.post('/pdf', json=payload)
                        response.raise_for_status()
                        elapsed = time.perf_counter() - start
                        data = response.content
                        with pymupdf.open(stream=data, filetype='pdf') as doc:
                            credit='OpenStreetMap' if args.base=='osm' else 'GRPK'
                            grid_mm = verify(doc, paper, landscape, scale, credit)
                            assert 'Copernicus' in doc[0].get_text()
                            if paper == 'A4' and landscape and scale == 25000:
                                doc[0].get_pixmap(dpi=96).save(args.out / f'{name}.png')
                        (args.out / f'{name}.pdf').write_bytes(data)
                        record = dict(file=f'{name}.pdf', grid_mm=grid_mm, seconds=round(elapsed, 2),
                                      bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
                        records.append(record)
                        (args.out / 'results.json').write_text(json.dumps(records, indent=2) + '\n')
                        print(name, f'{elapsed:.2f}s', flush=True)


if __name__ == '__main__':
    main()
