import io,json
from unittest.mock import patch
from imagery_date import imagery_date,_lookup

def test_metadata_cache_and_missing():
    _lookup.cache_clear()
    payload={'results':[{'layerId':2,'attributes':{'Data':'2025.06.15'}}]}
    with patch('imagery_date.urllib.request.urlopen',side_effect=lambda *a,**k:io.BytesIO(json.dumps(payload).encode())) as get:
        assert imagery_date(54.6872,25.2797)=={'date':'2025-06-15','imagery_type':'aerial','status':'reported'}
        assert imagery_date(54.6872,25.2797)['date']=='2025-06-15'
        assert get.call_count==1
        payload['results']=[]
        assert imagery_date(55.27,25.78)['status']=='unavailable'
    _lookup.cache_clear()

def test_ambiguous_and_failure():
    _lookup.cache_clear()
    payload={'results':[{'layerId':2,'attributes':{'Data':'2025.06.15'}},{'layerId':5,'attributes':{'Data':'2026.06.15'}}]}
    with patch('imagery_date.urllib.request.urlopen',return_value=io.BytesIO(json.dumps(payload).encode())):
        assert imagery_date(54.6872,25.2797)['status']=='ambiguous'
    with patch('imagery_date.urllib.request.urlopen',side_effect=[
        TimeoutError(), io.BytesIO(json.dumps({'results':[payload['results'][0]]}).encode()),
    ]):
        assert imagery_date(55.27,25.78)['status']=='retryable'
        assert imagery_date(55.27,25.78)['date']=='2025-06-15'
    _lookup.cache_clear()
