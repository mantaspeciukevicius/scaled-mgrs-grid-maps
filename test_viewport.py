import unittest,io
from fastapi.testclient import TestClient
from PIL import Image
from api import app
class ViewportTests(unittest.TestCase):
 def test_zoom(self):
  c=TestClient(app);before=c.post('/sheet',json={}).json()
  for z in [.5,1.5,4]:
   r=c.post('/viewport',json={'zoom':z});self.assertEqual(r.status_code,200);self.assertEqual(Image.open(io.BytesIO(r.content)).width,900)
  self.assertEqual(before,c.post('/sheet',json={}).json())
 def test_invalid(self):self.assertEqual(TestClient(app).post('/viewport',json={'zoom':5}).status_code,422)
 def test_permission(self):self.assertEqual(TestClient(app).post('/viewport',json={'base':'aerial'}).status_code,403)


def test_navigation_accepts_kaunas_when_print_sheet_crosses_zone():
    client = TestClient(app)
    settings = {'lat': 54.898, 'lon': 23.904, 'scale': 50000, 'base': 'blank'}
    assert client.post('/viewport', json={**settings, 'navigation': True}).status_code == 200
    assert client.post('/preview', json=settings).status_code == 422
    assert client.post('/preview', json={**settings, 'scale': 25000}).status_code == 200
    shift = {'east_fraction': .15, 'north_fraction': 0}
    assert client.post('/move', json={**settings, **shift, 'navigation': True}).status_code == 200
    assert client.post('/move', json={**settings, **shift}).status_code == 422


def test_navigation_duplicate_requests_share_render():
    import asyncio
    from unittest.mock import patch
    import api
    async def run():
        calls=[]
        started=asyncio.Event(); release=asyncio.Event()
        async def loader(fn,*key):
            calls.append(key); started.set(); await release.wait(); return b'jpeg'
        with patch.object(api,'run_in_threadpool',loader), patch.object(api,'navigation_slots',asyncio.Semaphore(2)):
            first=asyncio.create_task(api.shared_navigation_tile(35,2,1,2,'[]'))
            await started.wait()
            others=[asyncio.create_task(api.shared_navigation_tile(35,2,1,2,'[]')) for _ in range(9)]
            await asyncio.sleep(0)
            first.cancel()
            try: await first
            except asyncio.CancelledError: pass
            release.set()
            assert await asyncio.gather(*others)==[b'jpeg']*9
            assert len(calls)==1
            assert not api.navigation_inflight
    asyncio.run(run())


def test_navigation_failed_render_can_retry():
    import asyncio
    from unittest.mock import patch
    import api
    async def run():
        calls=[]
        async def loader(fn,*key):
            calls.append(key)
            if len(calls)==1: raise RuntimeError('failed')
            return b'jpeg'
        with patch.object(api,'run_in_threadpool',loader), patch.object(api,'navigation_slots',asyncio.Semaphore(2)):
            results=await asyncio.gather(*(api.shared_navigation_tile(35,2,1,2,'[]') for _ in range(5)),return_exceptions=True)
            assert all(isinstance(r,RuntimeError) for r in results)
            assert await api.shared_navigation_tile(35,2,1,2,'[]')==b'jpeg'
            assert len(calls)==2 and not api.navigation_inflight
    asyncio.run(run())


def test_navigation_revision_invalidates_dataset(tmp_path):
    import api
    from unittest.mock import patch
    from PIL import Image
    p=tmp_path/'map.gpkg'; p.write_bytes(b'old')
    specs=[{'path':str(p)}]
    first=api.navigation_revision(specs)
    assert first==api.navigation_revision(specs)
    assert first!=api.navigation_revision([{**specs[0],'kind':'road'}])
    p.write_bytes(b'new data')
    second=api.navigation_revision(specs)
    assert first!=second
    import json
    api.navigation_tile.cache_clear()
    try:
        with patch('datasets.draw_vectors',return_value=Image.new('RGBA',(512,512))) as draw:
            args=(35,2,1,2,json.dumps(specs))
            old=api.navigation_tile(*args,first)
            assert api.navigation_tile(*args,first)==old
            assert draw.call_count==1
            assert api.navigation_tile(*args,second)==old
            assert draw.call_count==2
    finally: api.navigation_tile.cache_clear()


def test_navigation_abandoned_render_stops_and_can_restart():
    import asyncio
    from unittest.mock import patch
    import api
    from render import render_cancelled
    async def run():
        started=asyncio.Event(); stopped=asyncio.Event(); calls=[]
        async def loader(fn,*key):
            event=render_cancelled.get(); calls.append(event); started.set()
            if len(calls)==1:
                while not event.is_set(): await asyncio.sleep(.001)
                stopped.set(); return b'obsolete'
            return b'fresh'
        class Request:
            async def is_disconnected(self): return started.is_set()
        with patch.object(api,'run_in_threadpool',loader),patch.object(api,'navigation_slots',asyncio.Semaphore(2)):
            try: await api.navigation_until_disconnect(Request(),35,2,1,2,'[]')
            except api.HTTPException as e: assert e.status_code==499
            else: raise AssertionError('Expected disconnect')
            await asyncio.wait_for(stopped.wait(),1)
            assert await api.shared_navigation_tile(35,2,1,2,'[]')==b'fresh'
            assert calls[0].is_set() and not calls[1].is_set()
    asyncio.run(run())
