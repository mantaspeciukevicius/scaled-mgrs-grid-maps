from fastapi.testclient import TestClient

import api
import user_error_log


def test_private_error_log_rotates(monkeypatch, tmp_path):
    monkeypatch.setattr(user_error_log, 'FILE_BYTES', 256)
    monkeypatch.setattr(user_error_log, 'BACKUPS', 2)
    handler = user_error_log.open_error_log(tmp_path)
    try:
        for index in range(100):
            user_error_log.error_log.warning('example Lithuanian error č ž ė number %03d', index)
    finally:
        user_error_log.close_error_log(handler)
    files = list(tmp_path.iterdir())
    assert len(files) == 3
    assert sum(path.stat().st_size for path in files) <= 3 * 256
    assert 'number 099' in (tmp_path / 'user-errors.log').read_text()
    assert all('number 000' not in path.read_text() for path in files)


def test_api_and_browser_errors_are_recorded_without_query_data(monkeypatch, tmp_path):
    monkeypatch.setenv('MAP_ERROR_LOG_DIR', str(tmp_path))
    monkeypatch.setattr(api, 'refresh_magnetic_model', lambda: 'test')
    with TestClient(api.app) as client:
        assert client.get('/sheet?settings=private-coordinate').status_code == 422
        assert client.post('/client-error', json={'category': 'network'}).status_code == 204
        assert client.post('/client-error', json={'category': 'arbitrary text'}).status_code == 422
    log = (tmp_path / 'user-errors.log').read_text()
    assert 'route=/sheet status=422' in log
    assert 'browser category=network' in log
    assert 'private-coordinate' not in log and 'arbitrary text' not in log
