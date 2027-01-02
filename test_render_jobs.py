import base64
import json
from threading import Event
from time import monotonic, sleep

from fastapi.testclient import TestClient

import api
import render_jobs



def test_print_queue_cancellation_and_parallel_viewport(monkeypatch):
    running = Event()
    release = Event()

    def slow_print(*args, **kwargs):
        running.set()
        try:
            while not release.wait(0.01):
                api.check_render_cancelled()
            api.check_render_cancelled()
        finally:
            release.set()

    monkeypatch.setattr(api, 'render_request', slow_print)
    monkeypatch.setattr(api, 'viewport', lambda *_: api.Response(b'image', media_type='image/png'))
    monkeypatch.setattr(render_jobs, 'jobs', {})

    with TestClient(api.app) as client:
        def start(kind):
            response = client.get(f'/map-render/start/{kind}', params={'settings': json.dumps({})})
            assert response.status_code == 202
            return response.json()

        def clean(job):
            response = client.post('/map-render/cleanup', json={'tokens': {job['job']: job['cleanup_token']}})
            assert response.status_code == 204

        def wait_until(predicate):
            deadline = monotonic() + 2
            while monotonic() < deadline:
                if predicate():
                    return
                sleep(0.01)
            assert predicate()

        try:
            first = start('pdf')
            assert running.wait(2)
            queued = start('pdf')
            next_jobs = [start('preview')] + [start('pdf') for _ in range(7)]
            def poll(job):
                headers = {'X-Map-Download-Token': job['download_token']} if 'download_token' in job else {}
                return client.get('/map-render/result/' + job['job'], headers=headers)

            position = lambda job: poll(job).json()['queue_position']
            assert 'queue_position' not in poll(first).json()
            assert [position(job) for job in [queued, *next_jobs]] == list(range(1, 10))
            assert client.get('/map-render/start/pdf', params={'settings': '{}'}).status_code == 429
            view = start('viewport')
            wait_until(lambda: client.get('/map-render/result/' + view['job']).json().get('state') == 'ready')
            clean(queued)
            assert poll(queued).status_code == 404
            assert [position(job) for job in next_jobs] == list(range(1, 9))
            for job in next_jobs:
                clean(job)
            clean(first)
            assert release.wait(2)
            wait_until(lambda: poll(first).status_code == 404)
        finally:
            release.set()


def test_retention_evicts_old_results_before_pending_jobs(monkeypatch):
    jobs = {'pending': {}, 'new': {'finished': 3, 'body': b'456'},
            'old': {'finished': 1, 'body': b'123'}}
    monkeypatch.setattr(render_jobs, 'MAX_RESULT_BYTES', 5)
    monkeypatch.setattr(render_jobs, 'jobs', jobs)
    render_jobs.trim_finished_jobs()
    assert set(jobs) == {'pending', 'new'}


def test_export_delivery_and_expiry(monkeypatch):
    job_id = '123456789abc'
    image = b'x' * render_jobs.CHUNK_SIZE + b'y'
    pdf = b'%PDF-1.4'
    job = {
        'finished': monotonic(),
        'ttl': 60,
        'status': 200,
        'body': image,
        'print_pdf': pdf,
        'media_type': 'image/png',
        'full_image': True,
        'cleanup_token': b'valid-token',
        'download_token': 'download-secret',
    }
    monkeypatch.setattr(render_jobs, 'jobs', {job_id: job})
    result = f'/map-render/result/{job_id}'
    files = f'/print-file/{job_id}'
    with TestClient(api.app, headers={'X-Map-Download-Token': 'download-secret'}) as client:
        assert client.get(files + '/map.pdf').status_code == 404
        assert client.get(files + '/map.pdf?token=wrong-token').status_code == 404
        assert client.get(result, headers={'X-Map-Download-Token': 'wrong-token'}).status_code == 404
        status = client.get(result).json()
        assert status['state'] == 'ready' and status['parts'] == 2
        assert 0 < status['expires_in'] <= 60
        assert base64.b64decode(client.get(result + '/part/1').json()['data']) == b'y'
        assert base64.b64decode(client.get(result + '/slice/0/4/retry').json()['data']) == b'xxxx'
        assert client.get(result + '/part/2').status_code == 416
        assert client.get(result + f'/slice/{len(image)}/4/retry').status_code == 416
        assert client.get(files + '/map.png?token=download-secret').content == image
        attachment = client.get(files + '/map.pdf?token=download-secret')
        assert attachment.content == pdf
        assert attachment.headers['content-disposition'].startswith('attachment')
        name = f'map_Vilnius_54.687200_25.279700_{job_id}'
        for ext, disposition in [('pdf', 'attachment'), ('png', 'inline')]:
            response = client.get(files + '/map.' + ext, params={'token':'download-secret','name':name})
            assert response.headers['content-disposition'] == f'{disposition}; filename="{name}.{ext}"'
        unsafe = client.get(files + '/map.pdf', params={'token':'download-secret','name':'../bad\r\nname'})
        assert unsafe.headers['content-disposition'] == 'attachment; filename="map.pdf"'


        assert client.post('/map-render/cleanup', json={'tokens': {job_id: 'wrong-token'}}).status_code == 204
        assert client.get(result).status_code == 200

        job['finished'] -= 61
        assert client.get(files + '/map.pdf?token=download-secret').status_code == 404
        assert client.get(files + '/map.png?token=download-secret').status_code == 404
        assert client.get(result).status_code == 404


def test_expired_render_failure_returns_not_found(monkeypatch):
    job_id = 'abcdef123456'
    job = {'finished': monotonic()-61, 'ttl': 60, 'status': 502, 'detail': 'Provider error'}
    monkeypatch.setattr(render_jobs, 'jobs', {job_id: job})
    with TestClient(api.app) as client:
        assert client.get(f'/print-file/{job_id}/map.pdf').status_code == 404


def test_retry_reuses_one_slot_even_when_full(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from unittest.mock import Mock

    worker = Mock()
    monkeypatch.setattr(render_jobs, 'executor', worker)
    monkeypatch.setattr(render_jobs, 'jobs', {})
    with TestClient(api.app) as client:
        def submit(attempt, key='a', kind='preview', settings='{}'):
            return client.get(f'/map-render/start/{kind}/{attempt}',
                              params={'settings': settings},
                              headers={'Idempotency-Key': key * 32})

        with ThreadPoolExecutor(5) as pool:
            responses = list(pool.map(submit, range(5)))
        assert all(r.status_code == 202 and r.json() == responses[0].json() for r in responses)
        assert worker.submit.call_count == 1
        assert submit(6, settings='{"scale":25000}').status_code == 409
        assert submit(7, kind='exports').status_code == 409
        assert submit(8, key='z').status_code == 400
        for key in 'bcde01234':
            assert submit(9, key).status_code == 202
        assert submit(10, 'f').status_code == 429
        assert submit(11).json() == responses[0].json()
        render_jobs.jobs[responses[0].json()['job']]['finished'] = monotonic()
        assert submit(12).json() == responses[0].json()
        assert worker.submit.call_count == 10


def test_thumbnail_shared_across_routes_and_reclaimed_first(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from unittest.mock import Mock
    from PIL import Image
    from io import BytesIO

    buf = BytesIO()
    Image.new('RGB', (1650, 1200), 'green').save(buf, 'PNG')
    body = buf.getvalue()
    job = dict(body=body, sheet={'scale': 50000}, finished=monotonic(), ttl=180)
    monkeypatch.setattr(render_jobs, 'jobs', {'abc': job})
    encode = Mock(wraps=render_jobs.make_thumbnail)
    monkeypatch.setattr(render_jobs, 'make_thumbnail', encode)
    with TestClient(api.app) as client:
        with ThreadPoolExecutor(4) as pool:
            responses = list(pool.map(client.get, ['/print-view/abc/a', '/print-image/abc/b'] * 2))
        encode.assert_called_once_with(body)
        jpeg = responses[1].content
        assert jpeg == responses[3].content == job['thumbnail']
        assert Image.open(BytesIO(jpeg)).size == (1200, 873)
        assert base64.b64encode(jpeg) in responses[0].content
        assert render_jobs.result_bytes(job) == len(body) + len(jpeg)
        monkeypatch.setattr(render_jobs, 'MAX_RESULT_BYTES', len(body))
        with render_jobs.jobs_lock:
            render_jobs.trim_finished_jobs()
        assert 'thumbnail' not in job
        assert client.get('/print-image/abc/c').content == jpeg
        assert 'thumbnail' not in job
        job['finished'] -= 181
        assert client.get('/print-view/abc/d').status_code == 404
        assert not render_jobs.jobs


def test_five_exports_survive_preview_pressure(monkeypatch, tmp_path):
    import os
    from concurrent.futures import ThreadPoolExecutor

    jobs = {}
    monkeypatch.setattr(render_jobs, 'jobs', jobs)
    monkeypatch.setenv('MAP_EXPORT_DIR', str(tmp_path))
    monkeypatch.setattr(render_jobs, 'MAX_RESULT_BYTES', 10)
    image = b'png' * render_jobs.CHUNK_SIZE
    pdf = b'%PDF-test'
    monkeypatch.setattr(render_jobs, 'MAX_EXPORT_BYTES', 5 * (len(image) + len(pdf)))
    def export():
        return render_jobs.store_export(dict(body=image, print_pdf=pdf, status=200,
            full_image=True, media_type='image/png', finished=monotonic(), ttl=900,
            cleanup_token=b'token', download_token='download-secret'))
    for i in range(5):
        jobs[f'{i:012x}'] = export()
    assert export()['status'] == 507
    assert not list(tmp_path.iterdir())
    jobs['preview'] = dict(body=b'x'*11, finished=monotonic(), ttl=180)
    render_jobs.trim_finished_jobs()
    assert len(jobs) == 5 and 'preview' not in jobs
    with TestClient(api.app) as client:
        def download(key):
            path = f'/print-file/{key}/map.'
            png = client.get(path+'png?token=download-secret')
            assert png.content == image and int(png.headers['content-length']) == len(image)
            assert client.get(path+'pdf?token=download-secret').content == pdf
            part = client.get(f'/map-render/result/{key}/part/2',headers={'X-Map-Download-Token':'download-secret'}).json()
            assert base64.b64decode(part['data']) == image[2*render_jobs.CHUNK_SIZE:]
        with ThreadPoolExecutor(5) as pool:
            list(pool.map(download, list(jobs)*2))
        key = next(iter(jobs))
        chunks = jobs[key]['body'].chunks()
        first = next(chunks)
        fd = jobs[key]['body'].file.fileno()
        client.post('/map-render/cleanup', json={'tokens':{key:'token'}})
        assert key not in jobs
        assert export()['status'] == 507
        assert first + b''.join(chunks) == image
        import pytest
        with pytest.raises(OSError):
            os.fstat(fd)
        assert export()['status'] == 200
        render_jobs.expire_render_jobs(monotonic()+901)
        assert not jobs
