"""Exercise a running application over HTTP, not an in-process test client."""
import argparse,json,time,urllib.request,urllib.error
import pymupdf

def main():
 p=argparse.ArgumentParser();p.add_argument('--url',default='http://127.0.0.1:8769');a=p.parse_args()
 def call(path,payload=None):
  req=urllib.request.Request(a.url.rstrip('/')+path,data=None if payload is None else json.dumps(payload).encode(),headers={'Content-Type':'application/json'})
  for attempt in range(4):
   try:
    with urllib.request.urlopen(req,timeout=60) as r:return r.read()
   except urllib.error.HTTPError as e:
    if e.code!=429 or attempt==3:raise
    delay=min(65,max(1,int(e.headers.get('Retry-After','2'))))
    print(f'Render admission busy; retrying in {delay}s',flush=True)
    time.sleep(delay)
 assert json.loads(call('/health'))['status']=='ok';print('PASS health')
 assert b'MGRS Maps LT generator' in call('/');print('PASS frontend')
 assert json.loads(call('/sources'))['bases'];print('PASS sources')
 for paper in ['A4','A3']:
  for land in [False,True]:
   for scale in [10000,25000,50000]:
    s=dict(paper=paper,landscape=land,scale=scale,mode='calibration');meta=json.loads(call('/sheet',s)); data=call('/pdf',s)
    with pymupdf.open(stream=data,filetype='pdf') as d:
     assert len(d)==1; assert all(abs(x*25.4/72-y)<.02 for x,y in zip((d[0].rect.width,d[0].rect.height),meta['paper_mm']))
     assert 'CALIBRATION ONLY' in d[0].get_text()
     assert meta['grid_mm']==1000000/scale
     xs=sorted(set(round(i[1].x,3) for dr in d[0].get_drawings() for i in dr['items'] if i[0]=='l' and i[1].x==i[2].x))
     assert any(abs((v-u)-1000000/scale*72/25.4)<.002 for u,v in zip(xs,xs[1:]))
    print('PASS PDF',paper,land,scale)
 assert call('/preview',{})[:8]==b'\x89PNG\r\n\x1a\n';print('PASS preview')
 assert call('/viewport',{})[:8]==b'\x89PNG\r\n\x1a\n';print('PASS viewport')
 try:call('/pdf',{'scale':123});raise AssertionError('invalid scale accepted')
 except urllib.error.HTTPError as e:assert e.code==422
 print('PASS invalid request')
if __name__=='__main__':main()
