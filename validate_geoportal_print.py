"""Generate and digitally check personal-use Geoportal proofs through the running API."""
import argparse
import json
from pathlib import Path
from time import monotonic

import httpx
import pymupdf

from validate_local_print import CENTRES, verify

VARIANTS = {
    'aerial': ('aerial', 'ORT10LT', {}),
    'hybrid': ('aerial', 'ORT10LT', {'roads': .85, 'tracks': .9, 'names': 1}),
    'topo': ('topo', 'TOP50LKS', {}),
    'aerial2': ('aerial2', 'ORT2LT', {}),
    'detail': ('detail', 'GRPK', {}),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='http://127.0.0.1:8769')
    parser.add_argument('--out', type=Path, default=Path('validation/geoportal'))
    parser.add_argument('--site', choices=CENTRES, action='append')
    parser.add_argument('--variant', choices=VARIANTS, action='append')
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    records = []
    failures = 0

    with httpx.Client(base_url=args.url, timeout=180) as client:
        for place in args.site or CENTRES:
            lat, lon = CENTRES[place]
            for label in args.variant or VARIANTS:
                base, credit, overlays = VARIANTS[label]
                name = f'{place}-{label}'
                start = monotonic()
                response = client.post('/pdf', json=dict(lat=lat, lon=lon, base=base, overlays=overlays))
                entry = dict(name=name, status=response.status_code, seconds=round(monotonic()-start, 2))
                if response.is_success:
                    with pymupdf.open(stream=response.content, filetype='pdf') as doc:
                        verify(doc, 'A4', True, 25000, credit)
                        if label == 'hybrid':
                            assert 'OpenStreetMap' in doc[0].get_text()
                        doc[0].get_pixmap(dpi=96).save(args.out / f'{name}.png')
                    (args.out / f'{name}.pdf').write_bytes(response.content)
                else:
                    entry['detail'] = response.json().get('detail')
                    expected_coverage_gap = (
                        base == 'aerial2' and response.status_code == 422
                        and 'returned a blank map' in str(entry['detail'])
                    )
                    failures += not expected_coverage_gap
                records.append(entry)
                (args.out / 'results.json').write_text(json.dumps(records, indent=2) + '\n')
                print(entry, flush=True)

    return bool(failures)


if __name__ == '__main__':
    raise SystemExit(main())
