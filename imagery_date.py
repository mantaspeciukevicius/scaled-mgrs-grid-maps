"""Independent, bounded cache for official imagery acquisition metadata."""
import json
import time
import urllib.parse
import urllib.request
from datetime import datetime
from functools import lru_cache
from render import BASE, SERVICES

@lru_cache(maxsize=1024)
def _lookup(lat, lon, day):
    q = dict(f='json', geometry=f'{lon},{lat}', geometryType='esriGeometryPoint', sr=4326,
             layers='all:1,2,3,4,5', tolerance=0, mapExtent=f'{lon-.05},{lat-.05},{lon+.05},{lat+.05}',
             imageDisplay='800,800,96', returnGeometry='false')
    url = BASE + SERVICES['aerial'] + '/MapServer/identify?' + urllib.parse.urlencode(q)
    req = urllib.request.Request(url, headers={'User-Agent':'Mozilla/5.0','Referer':'https://www.geoportal.lt/'})
    with urllib.request.urlopen(req, timeout=5) as response:
        data = json.load(response)
    if 'error' in data or not isinstance(data.get('results'), list):
        raise ValueError('Invalid provider metadata')
    candidates = set()
    for result in data['results']:
        layer = result.get('layerId')
        if layer not in (1,2,3,4,5): continue
        try:
            date = datetime.strptime(result['attributes']['Data'], '%Y.%m.%d').date().isoformat()
        except (KeyError, TypeError, ValueError): continue
        candidates.add((date, 'satellite' if layer in (4,5) else 'aerial'))
    if len(candidates) != 1:
        return {'date':None,'imagery_type':None,'status':'ambiguous' if candidates else 'unavailable'}
    date, kind = candidates.pop()
    return {'date':date,'imagery_type':kind,'status':'reported'}

def imagery_date(lat, lon):
    try:
        return _lookup(lat, lon, int(time.time()//86400))
    except OSError:
        return {'date':None,'imagery_type':None,'status':'retryable'}
    except ValueError:
        return {'date':None,'imagery_type':None,'status':'unavailable'}
