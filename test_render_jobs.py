import json
from threading import Event
from time import monotonic, sleep

from fastapi.testclient import TestClient

import api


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
    monkeypatch.setattr(api, 'jobs', {})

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
            view = start('viewport')
            wait_until(lambda: client.get('/map-render/result/' + view['job']).json().get('state') == 'ready')
            clean(queued)
            assert client.get('/map-render/result/' + queued['job']).status_code == 404
            clean(first)
            assert release.wait(2)
            wait_until(lambda: client.get('/map-render/result/' + first['job']).status_code == 404)
        finally:
            release.set()


def test_retention_evicts_old_results_before_pending_jobs(monkeypatch):
    jobs = {'pending': {}, 'new': {'finished': 3, 'body': b'456'},
            'old': {'finished': 1, 'body': b'123'}}
    monkeypatch.setattr(api, 'MAX_RESULT_BYTES', 5)
    monkeypatch.setattr(api, 'jobs', jobs)
    api.trim_finished_jobs()
    assert set(jobs) == {'pending', 'new'}
