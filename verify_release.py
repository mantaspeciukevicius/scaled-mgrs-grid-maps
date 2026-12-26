"""Measure the live map service and verify real print output on both test sites."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from itertools import product
import json
from math import ceil, floor
from pathlib import Path
from statistics import median
import subprocess
from time import perf_counter

import httpx
import pymupdf

from validate_local_print import CENTRES, verify

PNG = b'\x89PNG\r\n\x1a\n'
MIB = 1024**2


def resources(container):
    if not container:
        return None
    output = subprocess.check_output(
        ['docker', 'exec', container, 'cat', '/sys/fs/cgroup/cpu.stat',
         '/sys/fs/cgroup/memory.current', '/sys/fs/cgroup/memory.peak'],
        text=True,
    ).splitlines()
    cpu = int(next(line.split()[1] for line in output if line.startswith('usage_usec')))
    return cpu, int(output[-2]), int(output[-1])


def measure(name, operation, records, container):
    before = resources(container)
    start = perf_counter()
    response = operation()
    elapsed = perf_counter() - start
    after = resources(container)
    record = {'check': name, 'seconds': round(elapsed, 3), 'status': response.status_code}
    if before and after:
        record.update(cpu_seconds=round((after[0]-before[0])/1_000_000, 3),
                      memory_mib=round(after[1]/MIB, 1), container_peak_mib=round(after[2]/MIB, 1))
    records.append(record)
    print(record, flush=True)
    return response


def tile_benchmark(client):
    settings = {'base': 'osm', 'scale': 50000, 'width': 900, 'zoom': 2, 'navigation': True}
    layout = client.get('/navigation/layout', params={'settings': json.dumps(settings)}).raise_for_status().json()
    x, y, tile = layout['x'], layout['y'], layout['tilePixels']
    paths = [
        f"/navigation/tile/{layout['zone']}/{layout['level']}/{col}/{row}"
        for col, row in product(range(floor(x), ceil(x+layout['width']/tile)),
                                range(floor(y), ceil(y+layout['height']/tile)))
    ]

    def fetch(path):
        response = client.get(path).raise_for_status()
        assert response.content.startswith(b'\xff\xd8')
        return response

    times = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        for _ in range(4):
            start = perf_counter()
            list(pool.map(fetch, paths))
            times.append(round(perf_counter()-start, 3))
    return {'tile_count': len(paths), 'first_batch_seconds': times[0],
            'repeat_batch_seconds': times[1:], 'repeat_median_seconds': median(times[1:])}


def print_check(response, settings, credit, name, output):
    response.raise_for_status()
    with pymupdf.open(stream=response.content, filetype='pdf') as document:
        page = document[0]
        grid = verify(document, settings['paper'], settings['landscape'], settings['scale'], credit)
        text = page.get_text()
        assert 'Decl. date' in text or 'No valid magnetic model' in text
        assert 'Centre MGRS' in text
        if settings['paper'] == 'A4' and settings['landscape'] and settings['scale'] == 50000:
            page.get_pixmap(dpi=96).save(output / f'{name}.png')
    (output / f'{name}.pdf').write_bytes(response.content)
    return grid


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='http://127.0.0.1:8769')
    parser.add_argument('--out', type=Path, default=Path('validation/release'))
    parser.add_argument('--container', help='Optional Docker container for cgroup measurements')
    parser.add_argument('--sample', action='store_true', help='Verify one TOP50LKS PDF per location')
    parser.add_argument('--resume', action='store_true', help='Reuse completed checks from the output directory')
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    report_path = args.out / 'results.json'
    report = json.loads(report_path.read_text()) if args.resume and report_path.exists() else {'checks': []}
    records = report['checks']
    completed = {record['check'] for record in records
                 if 'grid_mm' in record or record['check'].endswith('-source')
                 or (record['check'].endswith('-osm-preview') and record['status'] == 200)}
    records[:] = [record for record in records if record['check'] in completed]

    def save():
        report_path.write_text(json.dumps(report, indent=2) + '\n')

    with httpx.Client(base_url=args.url, timeout=180) as client:
        assert client.get('/health').raise_for_status().json()['status'] == 'ok'
        if 'navigation' not in report:
            report['navigation'] = tile_benchmark(client)
        print(report['navigation'], flush=True)
        save()
        sources = client.get('/sources').raise_for_status().json()['bases']
        for place, (lat, lon) in CENTRES.items():
            centre = {'lat': lat, 'lon': lon}
            for source in sources:
                name = f"{place}-{source['id']}-source"
                if name in completed:
                    continue
                if not source['available']:
                    records.append({'check': name, 'status': 'disabled'})
                    continue
                settings = {**centre, 'base': source['id'], 'grid': False, 'width': 320, 'zoom': .5}
                response = measure(name,
                                   lambda: client.post('/viewport', json=settings), records, args.container)
                if response.is_success:
                    assert response.content.startswith(PNG)
                else:
                    records[-1]['detail'] = response.json().get('detail')
                save()

            formats = [('A4', True, 50000)] if args.sample else product(('A4', 'A3'), (False, True), (25000, 50000))
            for paper, landscape, scale in formats:
                settings = {**centre, 'paper': paper, 'landscape': landscape, 'scale': scale, 'base': 'topo'}
                name = f"{place}-topo-{paper}-{'landscape' if landscape else 'portrait'}-{scale}"
                if name in completed:
                    continue
                response = measure(name, lambda: client.post('/pdf', json=settings), records, args.container)
                save()
                records[-1]['grid_mm'] = print_check(response, settings, 'TOP50LKS', name, args.out)
                save()

        for place, (lat, lon) in CENTRES.items():
            settings = {'lat': lat, 'lon': lon, 'paper': 'A4', 'landscape': True,
                        'scale': 50000, 'base': 'osm', 'overlays': {'contours': .85} if place == 'labanoras' else {}}
            for route in ('preview', 'pdf'):
                name = f'{place}-osm-{route}'
                if name in completed:
                    continue
                response = measure(name, lambda: client.post(f'/{route}', json=settings), records, args.container)
                save()
                if route == 'pdf':
                    records[-1]['grid_mm'] = print_check(response, settings, 'OpenStreetMap', name, args.out)
                else:
                    assert response.raise_for_status().content.startswith(PNG)
                save()


if __name__ == '__main__':
    main()
