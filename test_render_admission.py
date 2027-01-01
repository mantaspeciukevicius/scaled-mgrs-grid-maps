import pytest
from fastapi import HTTPException, Request
import render_admission as admission


def request(peer, forwarded):
    return Request({'type':'http','client':(peer,1),'headers':[(b'cf-connecting-ip',forwarded.encode())]})


def test_quota_is_per_client_and_expires(monkeypatch):
    monkeypatch.setattr(admission,'buckets',{})
    monkeypatch.setenv('MAP_TRUSTED_EDGE_PEER','172.23.0.1')
    now=[100]
    monkeypatch.setattr(admission,'monotonic',lambda:now[0])
    client_a=request('172.23.0.1','198.51.100.1')
    client_b=request('172.23.0.1','198.51.100.2')
    for _ in range(admission.limits['print']):
        admission.admit_render(client_a,'print')
    with pytest.raises(HTTPException) as error:
        admission.admit_render(client_a,'print')
    assert error.value.status_code==429
    assert error.value.headers['Retry-After']
    admission.admit_render(client_b,'print')
    admission.admit_render(client_a,'viewport')
    now[0]+=60
    admission.admit_render(client_a,'print')
    assert admission.client_key(request('192.0.2.9','198.51.100.1'))=='192.0.2.9'
    assert admission.client_key(request('172.23.0.1','not an IP'))=='172.23.0.1'
