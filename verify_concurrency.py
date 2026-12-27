"""Up to ten independent print sessions against an isolated local test container."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from io import BytesIO
import json
from secrets import token_hex
from threading import Event
from time import perf_counter, sleep

import httpx
from PIL import Image
import pymupdf

from mgrs_lt import format_centre
from validate_local_print import verify
from verify_release import MIB, resources, tile_benchmark

SHEETS = [
    dict(lat=54.6872, lon=25.2797, paper='A4', landscape=True, scale=25000),
    dict(lat=55.265, lon=25.775, paper='A3', landscape=True, scale=50000),
    dict(lat=55.71, lon=21.13, paper='A4', landscape=False, scale=50000),
    dict(lat=54.637, lon=24.934, paper='A4', landscape=True, scale=50000),
    dict(lat=54.71, lon=25.24, paper='A3', landscape=False, scale=25000),
    dict(lat=55.934, lon=23.316, paper='A4', landscape=False, scale=25000),
    dict(lat=55.735, lon=24.36, paper='A4', landscape=True, scale=50000),
    dict(lat=54.396, lon=24.145, paper='A3', landscape=False, scale=25000),
    dict(lat=55.497, lon=25.60, paper='A4', landscape=True, scale=25000),
    dict(lat=55.92, lon=21.07, paper='A3', landscape=True, scale=25000),
]


def submit(client, kind, settings, tokens):
    headers = {'Idempotency-Key': token_hex(16)}
    params = {'settings': json.dumps(dict(settings, base='osm'))}
    def start():
        return client.get(f'/map-render/start/{kind}/{token_hex(6)}', params=params,
                          headers=headers).raise_for_status().json()
    result = start()
    tokens[result['job']] = result['cleanup_token']
    assert start() == result, 'Retry created another job'
    return result['job']


def receive(client, job, kind, started):
    positions = []
    while perf_counter() - started < 600:
        status = client.get(f'/map-render/result/{job}').raise_for_status().json()
        if status['state'] == 'ready':
            break
        position = status.get('queue_position', 0)
        if not positions or position != positions[-1]:
            positions.append(position)
        sleep(.75 * min(4, max(1, position)))
    else:
        raise TimeoutError(job)
    assert positions == sorted(positions, reverse=True)
    ready = round(perf_counter() - started, 2)
    if kind == 'preview':
        image = client.get(f'/print-image/{job}/test').raise_for_status().content
        with Image.open(BytesIO(image)) as preview:
            preview.load()
            assert max(preview.size) == 760 and preview.convert('L').getextrema()[0] < 180
        return ready, positions, status['sheet']['center_mgrs_10m']
    return ready, positions, job


def download(client, job):
    return tuple(client.get(f'/print-file/{job}/map.{ext}').raise_for_status().content
                 for ext in ('pdf', 'png'))


def validate(pair, sheet, centre):
    pdf, png = pair
    with pymupdf.open(stream=pdf, filetype='pdf') as doc:
        verify(doc, sheet['paper'], sheet['landscape'], sheet['scale'])
        assert centre in doc[0].get_text()
        expected = doc[0].get_pixmap(dpi=300)
        actual = pymupdf.Pixmap(png)
        assert (expected.width, expected.height) == (actual.width, actual.height)
        assert expected.digest == actual.digest, 'PNG differs from rendered PDF'


def monitor(client, stop):
    timings = []
    while not stop.is_set():
        start = perf_counter()
        assert client.get('/health').raise_for_status().json()['status'] == 'ok'
        timings.append(perf_counter() - start)
        stop.wait(1)
    return timings


def run(url, container):
    centres = [format_centre(s['lat'], s['lon']) for s in SHEETS]
    with ExitStack() as stack:
        clients = [stack.enter_context(httpx.Client(base_url=url, timeout=60, trust_env=False))
                   for _ in SHEETS]
        probe = stack.enter_context(httpx.Client(base_url=url, timeout=30, trust_env=False))
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=len(clients)+2))
        tokens = [{} for _ in clients]
        stop = Event()
        before = resources(container)
        started = perf_counter()
        health = pool.submit(monitor, probe, stop)
        try:
            for kind in ('preview', 'exports'):
                start = perf_counter()
                jobs = list(pool.map(lambda i: submit(clients[i], kind, SHEETS[i], tokens[i]),
                                     range(len(clients))))
                assert len(set(jobs)) == len(clients)
                extra = probe.get('/map-render/start/preview', params={'settings':'{}'})
                assert extra.status_code == 429
                if kind == 'preview':
                    tiles = pool.submit(tile_benchmark, probe)
                tasks = [pool.submit(receive, c, j, kind, start) for c, j in zip(clients, jobs)]
                results = [task.result() for task in tasks]
                print(kind, sorted((r[0], r[1]) for r in results), flush=True)
                if kind == 'preview':
                    assert [r[2] for r in results] == centres
                    print(tiles.result(), flush=True)
            files = list(pool.map(download, clients, jobs))
            for pair, settings, centre in zip(files, SHEETS, centres):
                validate(pair, settings, centre)
            print('Validated', len(files), 'PDF/PNG pairs', flush=True)
        finally:
            stop.set()
            for client, owned in zip(clients, tokens):
                client.post('/map-render/cleanup', json={'tokens':owned}).raise_for_status()
                for job in owned:
                    assert client.get(f'/map-render/result/{job}').status_code == 404
        samples = health.result()
        after = resources(container)
        print('Health checks', len(samples), 'max ms', round(max(samples)*1000, 1))
        print('Wall seconds', round(perf_counter()-started, 1), 'CPU seconds',
              round((after[0]-before[0])/1e6, 1), 'peak MiB', round(after[2]/MIB, 1))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=18769)
    parser.add_argument('--container', default='mgrs-ten-check')
    args = parser.parse_args()
    run(f'http://127.0.0.1:{args.port}', args.container)
