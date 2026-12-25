"""Read-only live provider probe; no imagery persisted. Run after checking source terms."""
import hashlib,json,urllib.request,urllib.parse,struct
from render import BASE,SERVICES

def probe(service,bounds,sr=32635,size=(512,512)):
    q=dict(bbox=','.join(map(str,bounds)),bboxSR=sr,imageSR=sr,size=','.join(map(str,size)),format='png32')
    def get(f):
        url=BASE+SERVICES[service]+'/MapServer/export?'+urllib.parse.urlencode(dict(q,f=f))
        with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0','Referer':'https://www.geoportal.lt/'}),timeout=30) as r:return r.read()
    j=json.loads(get('json')); b=get('image'); assert b[:8]==b'\x89PNG\r\n\x1a\n'
    dimensions=struct.unpack('>II',b[16:24]); assert dimensions==size
    extent=j['extent']; assert all(abs(extent[k]-v)<1e-5 for k,v in zip(('xmin','ymin','xmax','ymax'),bounds))
    assert extent['spatialReference']['wkid']==sr
    return dict(service=service,bounds=bounds,dimensions=dimensions,bytes=len(b),sha256=hashlib.sha256(b).hexdigest(),extent=extent)
if __name__=='__main__':
    for service in SERVICES:
        for bounds in [(387000,6060000,391000,6064000),(365000,6000000,369000,6004000)]:
            try: print(json.dumps(probe(service,bounds)))
            except Exception as e: print(json.dumps(dict(service=service,bounds=bounds,error=str(e))))
