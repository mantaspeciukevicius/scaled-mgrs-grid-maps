"""Local-first API. Run one worker on a trusted LAN; no arbitrary client paths."""
import math
from functools import lru_cache
import asyncio,base64,io,json,logging,os,tempfile,threading,time
from contextlib import asynccontextmanager, suppress
from concurrent.futures import ThreadPoolExecutor
from secrets import compare_digest,token_urlsafe
from uuid import uuid4
from pathlib import Path
from typing import Literal
from fastapi import FastAPI,HTTPException,Query,Request
from starlette.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse,JSONResponse,Response
from pydantic import BaseModel,Field,ConfigDict,ValidationError
from local_layers import ElevationCoverageError
from render import geometry,mosaic,pdf,map_source_year,SERVICES,AERIAL_BASES,REMOTE_CREDITS,RemoteCoverageError,RenderCancelled,render_cancelled,check_render_cancelled
from compose_map import compose
from mgrs_lt import encode,decode,format_centre
from plus_codes import decode_plus_code
from place_search import load_places, search_places
async def reap_render_jobs():
    while True:
        await asyncio.sleep(30)
        with jobs_lock:
            expire_render_jobs(time.monotonic())


@asynccontextmanager
async def lifespan(app):
    reaper=asyncio.create_task(reap_render_jobs())
    try:
        yield
    finally:
        reaper.cancel()
        with suppress(asyncio.CancelledError):
            await reaper


app=FastAPI(title='MGRS Maps LT generator',version='0.17.0',lifespan=lifespan)
lock=threading.BoundedSemaphore(1)
viewport_lock=threading.BoundedSemaphore(1)
logger=logging.getLogger('uvicorn.error')

@app.middleware('http')
async def log_request(request:Request,call_next):
    request_id=uuid4().hex[:12]
    request.state.request_id=request_id
    started=time.perf_counter()
    status=500
    try:
        response=await call_next(request)
        status=response.status_code
        response.headers['X-Request-ID']=request_id
        response.headers['Referrer-Policy']='no-referrer'
        return response
    finally:
        path=request.url.path
        if status>=400 or (path!='/health' and not path.startswith('/map-render/result/')):
            logger.info('request id=%s method=%s path=%s status=%s ms=%.0f',
                        request_id,request.method,request.url.path,status,
                        (time.perf_counter()-started)*1000)

def parse_settings(model,settings):
    try:
        return model.model_validate_json(settings)
    except ValidationError as error:
        raise HTTPException(422,error.errors(include_input=False,include_context=False,
                                             include_url=False)) from error

LOCAL_BASES={'osm':'osm','grpk_local':'grpk'}
OVERLAY_ORDER=('grpk','osm','forest','wetlands','compartments','water','hillshade',
               'contours','buildings','roads','tracks','forest_boundaries','forest_lines','names')
class Sheet(BaseModel):
    model_config=ConfigDict(extra='forbid')
    lat:float=Field(54.6872,ge=53,le=57)
    lon:float=Field(25.2797,ge=18,lt=30)
    paper:Literal['A4','A3']='A4'
    landscape:bool=True
    scale:Literal[25000,50000]=25000
    mode:Literal['calibration','local','aerial','topo','detail','hybrid']='calibration'
    base:Literal['blank','aerial','aerial2','topo','detail','osm','grpk_local']|None=None
    overlays:dict[Literal['grpk','osm','contours','hillshade','roads','tracks','names','buildings','water','forest','wetlands','compartments','forest_boundaries','forest_lines'],float]=Field(default_factory=dict)
    grid:bool=True
    contours:bool=False
    interval:Literal[5,10,20]=10
class Coordinate(BaseModel):
    lat:float=Field(ge=53,le=57)
    lon:float=Field(ge=18,lt=30)
    precision:int=Field(5,ge=0,le=5)
class Reference(BaseModel):
    mgrs:str=Field(max_length=32)
def config():
    p=os.getenv('MAP_CONFIG')
    return json.loads(Path(p).read_text()) if p else {}
def geom(s,dpi=300):
    try:return geometry(s.lat,s.lon,s.paper,s.landscape,s.scale,dpi)
    except ValueError as e:raise HTTPException(422,str(e)) from e
@app.get('/health')
def health():return {'status':'ok','version':'0.17.0','remote_enabled':os.getenv('ALLOW_REMOTE')=='1','local_configured':bool(config().get('sources'))}
@app.get('/coordinates/places')
def places(q:str=Query(min_length=2,max_length=120),lat:float=54.6872,lon:float=25.2797):
    spec=next((item for item in config().get('vector_groups',{}).get('names',[])
               if item.get('layer')=='gis_osm_places_free'),None)
    if not spec:
        raise HTTPException(503,'Local town search data is unavailable')
    path=Path(spec['path'])
    return {'matches':search_places(load_places(str(path),spec['layer'],path.stat().st_mtime_ns),q,lat,lon)}

@app.post('/coordinates/encode')
def enc(s:Coordinate):return {'mgrs':encode(s.lat,s.lon,s.precision)}
@app.post('/coordinates/decode')
def dec(s:Reference):
    try:return decode(s.mgrs)
    except ValueError as e:raise HTTPException(422,str(e)) from e
@app.post('/sheet')
def sheet(s:Sheet):
    pw,ph,w,h,sr,b,W,H=geom(s)
    return dict(paper_mm=[pw,ph],map_mm=[w,h],epsg=sr,bounds=b,pixels=[W,H],grid_mm=1000000/s.scale,center_mgrs=encode(s.lat,s.lon),center_mgrs_10m=format_centre(s.lat,s.lon))
@app.get('/sources')
def sources():
    cfg=config()
    allowed=set(cfg.get('approved_remote',[])) if os.getenv('ALLOW_REMOTE')=='1' else set()
    groups=cfg.get('vector_groups',{})
    bases=[{'id':'blank','available':True}]
    bases.extend({'id':key,'available':key in allowed} for key in SERVICES)
    bases.extend({'id':key,'available':bool(cfg.get('attribution') and groups.get(group))}
                 for key,group in LOCAL_BASES.items())
    overlays=[
        {'id':key,'available':bool(cfg.get('attribution') and
                                   (cfg.get('dem') if key in ('contours','hillshade') else groups.get(key)))}
        for key in OVERLAY_ORDER
    ]
    for base in bases:
        year=map_source_year(base['id'],cfg.get('source_years'))
        if year:base['year']=year
    return {'bases':bases,'overlays':overlays}
def custom_image(s,g):
    from PIL import Image
    from datasets import draw_vectors,contours
    from local_layers import hillshade
    cfg=config(); catalog=sources(); bases={x['id']:x['available'] for x in catalog['bases']}
    available={x['id']:x['available'] for x in catalog['overlays']}
    if not bases.get(s.base):raise HTTPException(403,'Base source unavailable or not approved')
    base_group=LOCAL_BASES.get(s.base)
    im=mosaic(g,s.base).convert('RGBA') if s.base in SERVICES else Image.new('RGBA',g[-2:],'#f4f3e9')
    local_credits=cfg.get('group_attribution',{})
    attr=[REMOTE_CREDITS[s.base]] if s.base in REMOTE_CREDITS else []
    if base_group:
        im=Image.alpha_composite(im,draw_vectors(g,cfg['vector_groups'][base_group]))
        attr.append(local_credits.get(base_group,cfg['attribution']))
    overlays=s.overlays
    if s.contours and 'contours' not in overlays:
        overlays={**overlays,'contours':.85}
    for k in OVERLAY_ORDER:
        if k==base_group:
            continue
        if k not in overlays:continue
        opacity=overlays[k]
        if not 0<=opacity<=1:raise HTTPException(422,'Opacity must be between 0 and 1')
        if not opacity:continue
        if not available[k]:raise HTTPException(403,'Overlay unavailable: '+k)
        layer=hillshade(g,cfg['dem']) if k=='hillshade' else contours(g,cfg['dem'],s.interval)[0] if k=='contours' else draw_vectors(g,cfg['vector_groups'][k])
        if opacity != 1:
            layer.putalpha(layer.getchannel('A').point(lambda a:round(a*opacity)))
        im=Image.alpha_composite(im,layer)
        attr.append(local_credits.get('dem' if k in ('contours','hillshade') else k,cfg['attribution']))
    return im.convert('RGB'),'; '.join(dict.fromkeys(attr)) or 'Blank background'
def image(s,g):
    if s.base is not None:return custom_image(s,g)
    if s.mode=='calibration':return None,None
    cfg=config(); remote=s.mode in ('aerial','topo','detail','hybrid')
    if remote and (os.getenv('ALLOW_REMOTE')!='1' or ('aerial' if s.mode=='hybrid' else s.mode) not in cfg.get('approved_remote',[])):raise HTTPException(403,'Remote sources disabled pending permissions')
    if s.mode in ('local','hybrid') and not cfg.get('sources'):raise HTTPException(503,'Local datasets not configured')
    if s.contours and not cfg.get('dem'):raise HTTPException(503,'Elevation dataset not configured')
    if (s.mode in ('local','hybrid') or s.contours) and not cfg.get('attribution'):raise HTTPException(503,'Local source attribution missing')
    service='aerial' if s.mode=='hybrid' else s.mode
    base=mosaic(g,service) if remote else None
    sources=cfg.get('sources',[]) if s.mode in ('local','hybrid') else []
    dem=cfg.get('dem') if s.contours else None
    im=compose(g,sources,dem,s.interval,base) if sources or dem else base
    attr='; '.join(x for x in [REMOTE_CREDITS.get(service) if remote else None,cfg.get('attribution') if sources or dem else None] if x)
    return im,attr
def render_request(s,preview,request_id,include_margin=False,full_image=False,exports=False,stage=None):
    if not lock.acquire(False):raise HTTPException(429,'Renderer busy')
    try:
        if stage:stage("Rendering map")
        g=geom(s,96 if preview else 300)
        margin_image=None
        if include_margin:
            pw,ph,w,h,sr,(x0,y0,x1,y1),width,height=g
            px,py=round(width*.175),round(height*.175)
            dx,dy=(x1-x0)*px/width,(y1-y0)*py/height
            try:
                margin_image,attr=image(s,(pw,ph,w*(width+2*px)/width,h*(height+2*py)/height,
                    sr,(x0-dx,y0-dy,x1+dx,y1+dy),width+2*px,height+2*py))
            except RenderCancelled:
                raise
            except Exception:
                logger.warning('Surrounding print map failed id=%s',request_id,exc_info=True)
            if margin_image is not None:
                im=margin_image.crop((px,py,px+width,py+height))
        if margin_image is None:
            im,attr=image(s,g)
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'map.pdf'
            source=s.base or s.mode
            year=map_source_year(source,config().get('source_years'))
            check_render_cancelled()
            if stage:stage("Creating PDF")
            pdf(p,g,s.scale,s.lat,s.lon,source,im,attr,grid=s.grid,source_year=year)
            if preview or full_image or exports:
                check_render_cancelled()
                if stage:stage("Creating full-size PNG")
                import fitz
                with fitz.open(p) as doc: data=doc[0].get_pixmap(dpi=300 if full_image or exports else 96).tobytes('png')
                response=Response(data,media_type='image/png',headers={'Cache-Control':'no-store'})
                if exports:
                    response.print_pdf=p.read_bytes()
                if margin_image is not None:
                    buffer=io.BytesIO()
                    margin_image.thumbnail((1000,1000))
                    margin_image.save(buffer,format='JPEG',quality=72,optimize=True)
                    response.print_margin=buffer.getvalue()
                return response
            return Response(p.read_bytes(),media_type='application/pdf',headers={'Content-Disposition':'attachment; filename="map.pdf"','Cache-Control':'no-store'})
    except (RemoteCoverageError, ElevationCoverageError) as e:raise HTTPException(422,str(e)) from e
    except (HTTPException, RenderCancelled):raise
    except Exception as e:
        logger.exception('render failure id=%s source=%s preview=%s',request_id,s.base or s.mode,preview)
        raise HTTPException(502,'Map rendering failed') from e
    finally:lock.release()
@app.post('/preview')
def preview(s:Sheet,request:Request):return render_request(s,True,request.state.request_id)
@app.post('/pdf')
def download(s:Sheet,request:Request):return render_request(s,False,request.state.request_id)

from fastapi.staticfiles import StaticFiles
from pyproj import Transformer
class Move(Sheet):
    east_fraction:float=Field(ge=-2,le=2)
    north_fraction:float=Field(ge=-2,le=2)
@app.post('/move')
def move(s:Move):
    _,_,_,_,sr,b,_,_=geom(s)
    x=(b[0]+b[2])/2+s.east_fraction*(b[2]-b[0]); y=(b[1]+b[3])/2+s.north_fraction*(b[3]-b[1])
    lon,lat=Transformer.from_crs(sr,4326,always_xy=True).transform(x,y)
    try:
        target=Sheet(**{**s.model_dump(exclude={'east_fraction','north_fraction'}),'lat':lat,'lon':lon})
    except ValidationError as error:
        raise HTTPException(422,'The new map centre is outside the supported area.') from error
    geom(target)
    return {'lat':lat,'lon':lon}
app.mount('/static',StaticFiles(directory=Path(__file__).parent/'static'),name='static')
@app.get('/',include_in_schema=False)
def home():
    html=(Path(__file__).parent/'static/index.html').read_text(encoding='utf-8')
    configured_path=os.getenv('MAP_STARTUP_IMAGE')
    if configured_path and 'osm' in config().get('vector_groups',{}):
        path=Path(configured_path)
        if path.is_file() and path.stat().st_size<=512*1024:
            encoded=base64.b64encode(path.read_bytes()).decode('ascii')
            html=html.replace('<!--STARTUP_MAP-->',
                              f'<script type="application/json" id="startup-map">"{encoded}"</script>')
    return HTMLResponse(html,headers={'Cache-Control':'no-store'})

class View(Sheet):
    zoom:float=Field(1.5,ge=0.5,le=4)
    width:int=Field(900,ge=256,le=900)
    navigation:bool=False
def navigation_specs(groups):
    specs = [spec for key in ('forest', 'water') for spec in groups.get(key, [])]
    specs.extend({**spec, 'include_classes': ['motorway','trunk','primary','secondary','tertiary']}
                 for spec in groups.get('roads', []) if spec.get('class_field') == 'fclass')
    specs.extend({**spec, 'class_field': 'fclass', 'include_classes': ['national_capital','city','town','village']}
                 for spec in groups.get('names', []) if spec.get('layer') == 'gis_osm_places_free')
    return specs


@app.get('/navigation/layout', include_in_schema=False)
def navigation_layout(settings: str = Query(max_length=4096)):
    view = parse_settings(View, settings)
    _, _, w, h, sr, (west, south, east, north), _, _ = geom(view)
    span = (east - west) * view.zoom
    level = round(math.log2(span / view.width))
    metres_per_tile = 512 * 2**level
    groups = config().get('vector_groups', {})
    if not groups.get('osm') or not navigation_specs(groups):
        raise HTTPException(503, 'Local navigation tiles unavailable')
    return {
        'zone': sr - 32600, 'level': level, 'width': view.width, 'height': round(view.width * h / w),
        'x': (west + east - span) / (2 * metres_per_tile),
        'y': -(south + north + span * h / w) / (2 * metres_per_tile),
        'tilePixels': metres_per_tile * view.width / span,
        'credit': config().get('group_attribution', {}).get('osm', '© OpenStreetMap contributors'),
    }


@lru_cache(maxsize=256)
def navigation_tile(zone, level, x, y, specs_json):
    from PIL import Image
    from datasets import draw_vectors

    span = 512 * 2**level
    bounds = (x * span, -(y + 1) * span, (x + 1) * span, -y * span)
    g = (0, 0, 225, 225, 32600 + zone, bounds, 512, 512)
    raster = Image.alpha_composite(Image.new('RGBA', (512, 512), '#f4f3e9'),
                                   draw_vectors(g, json.loads(specs_json)))
    output = io.BytesIO()
    raster.convert('RGB').save(output, 'JPEG', quality=82)
    return output.getvalue()


navigation_slots = asyncio.Semaphore(2)


@app.get('/navigation/tile/{zone}/{level}/{x}/{y}', include_in_schema=False)
async def navigation_tile_get(zone: int, level: int, x: int, y: int):
    span = 512 * 2**level if 1 <= level <= 8 else 0
    if zone not in (34, 35) or not span or not 150_000 - span <= x * span <= 850_000 or not 5_700_000 <= -y * span <= 6_500_000 + span:
        raise HTTPException(404, 'Tile outside the supported area')
    specs = navigation_specs(config().get('vector_groups', {}))
    if not specs:
        raise HTTPException(503, 'Local navigation tiles unavailable')
    async with navigation_slots:
        content = await run_in_threadpool(navigation_tile, zone, level, x, y, json.dumps(specs, sort_keys=True))
    return Response(content, media_type='image/jpeg', headers={'Cache-Control': 'private, max-age=300'})


@app.post('/viewport')
def viewport(s:View,request:Request):
    from PIL import Image,ImageDraw
    if not viewport_lock.acquire(False):raise HTTPException(429,'Renderer busy')
    try:
        pw,ph,w,h,sr,b,_,_=geom(s)
        x,y=(b[0]+b[2])/2,(b[1]+b[3])/2
        dx,dy=(b[2]-b[0])*s.zoom/2,(b[3]-b[1])*s.zoom/2
        bounds=(x-dx,y-dy,x+dx,y+dy); W=s.width; H=round(W*h/w)
        settings=s
        if s.navigation and s.base=='osm':
            groups=config().get('vector_groups',{})
            overlays={key:1 for key in ('forest','water','roads','names') if groups.get(key)}
            if overlays:
                settings=s.model_copy(update={'base':'blank','overlays':overlays})
        if settings is not s:
            from datasets import draw_vectors
            g=(pw,ph,w,h,sr,bounds,W,H)
            specs = navigation_specs(groups)
            im=Image.new('RGBA',(W,H),'#f4f3e9')
            im=Image.alpha_composite(im,draw_vectors(g,specs)).convert('RGB')
            cfg=config()
            attr=cfg.get('group_attribution',{}).get('osm',cfg.get('attribution',''))
        else:
            im,attr=image(settings,(pw,ph,w,h,sr,bounds,W,H))
        if im is None:
            im=Image.new('RGB',(W,H),'#e9eee7');d=ImageDraw.Draw(im);d.text((12,12),'CALIBRATION ONLY - NO MAP DATA',fill='black')
        d=ImageDraw.Draw(im)
        import math
        if s.grid:
            grid_color='#ffed8c' if (s.base or s.mode) in AERIAL_BASES else '#81968a'
            for e in range(math.ceil(bounds[0]/1000)*1000,math.floor(bounds[2]/1000)*1000+1,1000):
                px=(e-bounds[0])/(2*dx)*W;d.line((px,0,px,H),fill=grid_color)
            for n in range(math.ceil(bounds[1]/1000)*1000,math.floor(bounds[3]/1000)*1000+1,1000):
                py=(bounds[3]-n)/(2*dy)*H;d.line((0,py,W,py),fill=grid_color)
        if attr:d.text((8,H-18),attr.encode('ascii','replace').decode(),fill='black')
        buf=io.BytesIO();im.save(buf,format='PNG');return Response(buf.getvalue(),media_type='image/png',headers={'Cache-Control':'no-store'})
    except (RemoteCoverageError, ElevationCoverageError) as e:raise HTTPException(422,str(e)) from e
    except (HTTPException, RenderCancelled):raise
    except Exception as e:
        logger.exception('viewport failure id=%s source=%s',request.state.request_id,s.base or s.mode)
        raise HTTPException(502,'Viewport rendering failed') from e
    finally:viewport_lock.release()

# Read-only browser routes for preview transports that decline POST.
class PlusCodeLookup(Coordinate):
    text:str=Field(max_length=180)


@app.get('/coordinates/plus-code',include_in_schema=False)
def plus_code_get(settings:str=Query(max_length=4096)):
    lookup=parse_settings(PlusCodeLookup,settings)
    groups=config().get('vector_groups',{})
    places=next((group for group in groups.get('osm',[])
                 if group.get('layer')=='gis_osm_places_free'),None)
    try:
        result=decode_plus_code(lookup.text,(lookup.lat,lookup.lon),places)
        Coordinate(lat=result['lat'],lon=result['lon'])
        return result
    except ValidationError as error:
        raise HTTPException(422,'This Plus Code is outside the supported map area.') from error
    except ValueError as error:
        raise HTTPException(422,str(error)) from error


@app.get('/sheet',include_in_schema=False)
def sheet_get(settings:str=Query(max_length=4096)):
    return sheet(parse_settings(Sheet,settings))

@app.get('/coordinates/encode',include_in_schema=False)
def encode_get(settings:str=Query(max_length=4096)):
    coordinates=parse_settings(Coordinate,settings)
    try:return enc(coordinates)
    except ValueError as error:raise HTTPException(422,str(error)) from error


@app.get('/coordinates/decode',include_in_schema=False)
def decode_get(settings:str=Query(max_length=4096)):
    return dec(parse_settings(Reference,settings))

@app.get('/move',include_in_schema=False)
@app.get('/move/{attempt}',include_in_schema=False)
def move_get(settings:str=Query(max_length=4096),attempt:str|None=None):
    return move(parse_settings(Move,settings))

@app.get('/preview',include_in_schema=False)
def preview_get(request:Request,settings:str=Query(max_length=4096)):
    return preview(parse_settings(Sheet,settings),request)

@app.get('/pdf',include_in_schema=False)
def download_get(request:Request,settings:str=Query(max_length=4096)):
    return download(parse_settings(Sheet,settings),request)

@app.get('/viewport',include_in_schema=False)
def viewport_get(request:Request,settings:str=Query(max_length=4096)):
    return viewport(parse_settings(View,settings),request)

# Short JSON responses let the browser render through previews that time out
# slow HTTP requests or reject binary responses.
jobs={}
jobs_lock=threading.Lock()
executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='map-render')
viewport_executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='map-viewport')
MAX_RESULT_BYTES=96*1024*1024
MAX_JOBS=24
CHUNK_SIZE=96*1024
JOB_TTL=180
PDF_JOB_TTL=900
RenderKind=Literal['viewport','preview','pdf','png','exports']


def expire_render_jobs(now):
    for key,job in list(jobs.items()):
        finished=job.get('finished')
        if finished is not None and now-finished>=job['ttl']:
            del jobs[key]


def result_bytes(job):
    return sum(len(job.get(key) or b'') for key in ('body', 'print_margin', 'print_pdf'))


def trim_finished_jobs(reserved_slots=0):
    retained = sum(map(result_bytes, jobs.values()))
    for key, job in sorted(jobs.items(), key=lambda item: item[1].get('finished', float('inf'))):
        if len(jobs) + reserved_slots <= MAX_JOBS and retained <= MAX_RESULT_BYTES:
            break
        if 'finished' in job:
            retained -= result_bytes(job)
            del jobs[key]


class RenderCleanup(BaseModel):
    tokens:dict[str,str]=Field(max_length=64)


@app.post('/map-render/cleanup',include_in_schema=False)
def cleanup_render_jobs(payload:RenderCleanup):
    with jobs_lock:
        for key,token in payload.tokens.items():
            job=jobs.get(key)
            if job is None or not compare_digest(job['cleanup_token'],token.encode()):
                continue
            if 'finished' in job or job['future'].cancel():
                del jobs[key]
            else:
                job['cancel'].set()
    return Response(status_code=204,headers={'Cache-Control':'no-store'})


def render_job(job_id,kind,settings,request):
    source=settings.base or settings.mode
    started=time.perf_counter()
    with jobs_lock:
        if jobs[job_id]['cancel'].is_set():
            del jobs[job_id]
            return

    def update_stage(message):
        with jobs_lock:
            jobs[job_id]['stage']=message

    with jobs_lock:
        cancellation = jobs[job_id]['cancel']
    token = render_cancelled.set(cancellation)
    try:
        check_render_cancelled()
        if kind=='viewport':
            response=viewport(settings,request)
        else:
            response=render_request(settings,kind=='preview',request.state.request_id,include_margin=kind=='preview',full_image=kind=='png',
                                    exports=kind=='exports',stage=update_stage if kind=='exports' else None)
        result={'body':response.body,'media_type':response.media_type,'status':200,'full_image':kind in ('png','exports')}
        if kind=='exports':result['print_pdf']=response.print_pdf
        if kind=='preview':
            result['sheet']=sheet(settings)
            result['print_margin']=getattr(response,'print_margin',None)
    except RenderCancelled:
        result={'detail':'Map rendering cancelled','status':409}
    except HTTPException as error:
        result={'detail':error.detail,'status':error.status_code}
    except Exception:
        logger.exception('map job failure id=%s kind=%s source=%s',job_id,kind,source)
        result={'detail':'Map rendering failed','status':502}
    finally:
        render_cancelled.reset(token)
    with jobs_lock:
        if cancellation.is_set():
            del jobs[job_id]
        else:
            if result_bytes(result) > MAX_RESULT_BYTES:
                result = {'detail':'Generated map exceeds the result memory limit','status':507}
            jobs[job_id].update(result,finished=time.monotonic())
            trim_finished_jobs()
    logger.info('map job id=%s kind=%s source=%s status=%s ms=%.0f',
                job_id,kind,source,result['status'],(time.perf_counter()-started)*1000)


@app.get('/map-render/start/{kind}',include_in_schema=False)
@app.get('/map-render/start/{kind}/{attempt}',include_in_schema=False)
def start_render(kind:RenderKind,request:Request,settings:str=Query(max_length=4096),attempt:str|None=None):
    model=View if kind=='viewport' else Sheet
    parsed=parse_settings(model,settings)
    job_id=request.state.request_id
    with jobs_lock:
        expire_render_jobs(time.monotonic())
        queue = 'viewport' if kind == 'viewport' else 'print'
        if sum(job['queue'] == queue and 'finished' not in job for job in jobs.values()) >= 2:
            raise HTTPException(429,'Map renderer is busy. Try again shortly.')
        trim_finished_jobs(reserved_slots=1)
        cleanup_token=token_urlsafe(24)
        jobs[job_id]={'ttl':PDF_JOB_TTL if kind in ('pdf','png','exports') else JOB_TTL,
                      'stage':'Waiting for renderer','cleanup_token':cleanup_token.encode(),
                      'queue':queue,'cancel':threading.Event()}
        worker = viewport_executor if kind == 'viewport' else executor
        jobs[job_id]['future'] = worker.submit(render_job,job_id,kind,parsed,request)
    return JSONResponse({'job':job_id,'cleanup_token':cleanup_token},status_code=202,headers={'Cache-Control':'no-store'})


@app.get('/map-render/result/{job_id}',include_in_schema=False)
@app.get('/map-render/result/{job_id}/poll/{poll}',include_in_schema=False)
@app.get('/map-render/result/{job_id}/part/{part}',include_in_schema=False)
@app.get('/map-render/result/{job_id}/slice/{offset}/{length}/{attempt}',include_in_schema=False)
def render_result(job_id:str,part:int|None=None,poll:int|None=None,
                  offset:int|None=None,length:int|None=None,attempt:str|None=None):
    if len(job_id)!=12 or any(char not in '0123456789abcdef' for char in job_id):
        raise HTTPException(404,'Map job not found')
    with jobs_lock:
        job=jobs.get(job_id)
        if job is None or ('finished' in job and time.monotonic()-job['finished']>job['ttl']):
            raise HTTPException(404,'Map job expired or not found')
        if 'finished' not in job:
            result={'state':'pending','stage':job['stage']}
        elif job['status']!=200:
            return JSONResponse({'detail':job['detail'],'job':job_id},status_code=job['status'],
                                headers={'Cache-Control':'no-store'})
        else:
            if part is None and offset is None and not job.get('observed'):
                job['observed']=True
                logger.info('map result served id=%s',job_id)
            body=job['body']
            parts=(len(body)+CHUNK_SIZE-1)//CHUNK_SIZE
            if offset is not None:
                if length is None or not 1<=length<=CHUNK_SIZE or not 0<=offset<len(body):
                    raise HTTPException(416,'Map file slice is out of range')
                chunk=body[offset:offset+length]
                if offset+len(chunk)==len(body):
                    logger.info('map final slice served id=%s bytes=%s',job_id,len(body))
                result={'offset':offset,'data':base64.b64encode(chunk).decode('ascii')}
            elif part is None:
                result={'state':'ready','parts':parts,'bytes':len(body),'media_type':job['media_type'],'sheet':job.get('sheet'),
                        'expires_in':max(0, job['ttl']-(time.monotonic()-job['finished']))}
            else:
                if not 0<=part<parts:raise HTTPException(416,'Map image part is out of range')
                delivered=job.setdefault('delivered',set())
                delivered.add(part)
                if len(delivered)==parts and not job.get('parts_served'):
                    job['parts_served']=True
                    logger.info('map parts served id=%s parts=%s bytes=%s',job_id,parts,len(body))
                chunk=body[part*CHUNK_SIZE:(part+1)*CHUNK_SIZE]
                result={'part':part,'data':base64.b64encode(chunk).decode('ascii')}
    return JSONResponse(result,headers={'Cache-Control':'no-store'})


@app.get('/print-margin/{job_id}',include_in_schema=False)
def print_margin(job_id:str):
    with jobs_lock:
        job=jobs.get(job_id)
        if not job or not job.get('print_margin') or time.monotonic()-job['finished']>job['ttl']:
            raise HTTPException(404,'Surrounding print map unavailable')
        body=job['print_margin']
    return Response(body,media_type='image/jpeg',headers={'Cache-Control':'no-store'})


@app.get('/print-view/{job_id}/{attempt}',include_in_schema=False)
@app.get('/print-image/{job_id}/{attempt}',include_in_schema=False)
def compact_print_view(job_id:str,attempt:str,request:Request):
    """Deliver the screen preview as a small HTML response."""
    from PIL import Image

    with jobs_lock:
        job=jobs.get(job_id)
        if not job or not job.get('sheet') or time.monotonic()-job['finished']>job['ttl']:
            raise HTTPException(404,'Print preview expired or not found')
        body=job['body']
    with Image.open(io.BytesIO(body)) as raster:
        raster.thumbnail((760,760),Image.Resampling.LANCZOS)
        rgb=raster.convert('RGB')
        for quality in (65,50,35):
            output=io.BytesIO()
            rgb.save(output,format='JPEG',quality=quality,optimize=True)
            if output.tell()<=80*1024:
                break
    if request.url.path.startswith('/print-image/'):
        return Response(output.getvalue(),media_type='image/jpeg',headers={'Cache-Control':'no-store'})
    encoded=base64.b64encode(output.getvalue()).decode('ascii')
    logger.info('compact print preview served id=%s bytes=%s',job_id,output.tell())
    return HTMLResponse(
        f'<!doctype html><title>Print preview</title><script type="application/json" id="print-image">"{encoded}"</script>',
        headers={'Cache-Control':'no-store'},
    )

@app.get('/print-file/{job_id}/map.pdf',include_in_schema=False)
@app.get('/print-file/{job_id}/map.png',include_in_schema=False)
def print_file(job_id:str,request:Request):
    is_png=request.url.path.endswith('.png')
    media_type='image/png' if is_png else 'application/pdf'
    label='PNG' if is_png else 'PDF'
    with jobs_lock:
        job=jobs.get(job_id)
        if job and 'finished' not in job:
            return HTMLResponse(
                '<!doctype html><meta name="viewport" content="width=device-width">'
                f'<meta http-equiv="refresh" content="3"><title>Preparing {label}</title>'
                f'<p>LarkBox is preparing your {label}. This page will retry in three seconds.</p>',
                headers={'Cache-Control':'no-store'},
            )
        if job and job.get('status',200)!=200:
            raise HTTPException(job['status'],job['detail'])
        body=None
        if job and time.monotonic()-job['finished']<=job['ttl']:
            if not is_png and job.get('print_pdf'):
                body=job['print_pdf']
            elif job.get('media_type')==media_type and (not is_png or job.get('full_image')):
                body=job['body']
        if body is None:
            raise HTTPException(404,f'{label} expired or not found. Generate it again to get a new link.')
    logger.info('direct %s served id=%s bytes=%s',label,job_id,len(body))
    if is_png:
        return Response(body,media_type=media_type,headers={'Cache-Control':'no-store'})
    return Response(body,media_type=media_type,headers={
        'Content-Disposition':'attachment; filename="map.pdf"','Cache-Control':'no-store',
    })
