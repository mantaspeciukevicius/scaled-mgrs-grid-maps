"""Local-first API. Run one worker on a trusted LAN; no arbitrary client paths."""
import zone_grid
import gzip
import math
import hashlib
from functools import lru_cache
import asyncio,base64,io,json,logging,os,tempfile,threading,time
import re
import struct
import zlib
from contextlib import asynccontextmanager, suppress
from uuid import uuid4
from pathlib import Path
from typing import Literal
from fastapi import FastAPI,HTTPException,Query,Request
from starlette.concurrency import run_in_threadpool
from fastapi.responses import FileResponse,HTMLResponse,JSONResponse,Response
from pydantic import BaseModel,Field,ConfigDict,ValidationError
from local_layers import ElevationCoverageError
from render import ProviderUnavailable,ProviderTransportError,check_coverage,geometry,mosaic,pdf,map_source_year,SERVICES,AERIAL_BASES,REMOTE_CREDITS,RemoteCoverageError,RenderCancelled,check_render_cancelled,render_cancelled
from compose_map import compose
from mgrs_lt import encode,decode,format_centre,transform
from plus_codes import decode_plus_code
from place_search import load_places, search_places
from render_jobs import expire_render_jobs, job_router, jobs_lock
from render_admission import admit_render

from user_error_log import close_error_log, error_log, open_error_log
from magnetic_model import refresh_magnetic_model


async def refresh_magnetic_models():
    retry_delays = (30, 120, 600, 3600)
    failures = 0
    while True:
        try:
            model = await asyncio.to_thread(refresh_magnetic_model)
            logger.info('NOAA magnetic model ready: %s', model)
            failures = 0
            delay = 24 * 60 * 60
        except Exception as error:
            delay = retry_delays[min(failures, len(retry_delays) - 1)]
            failures += 1
            logger.warning('NOAA magnetic model refresh failed (retry in %ss): %s', delay, error)
        await asyncio.sleep(delay)


async def reap_render_jobs():
    while True:
        await asyncio.sleep(30)
        with jobs_lock:
            expire_render_jobs(time.monotonic())


@asynccontextmanager
async def lifespan(app):
    error_handler = open_error_log(os.getenv('MAP_ERROR_LOG_DIR'))
    tasks = [asyncio.create_task(reap_render_jobs()), asyncio.create_task(refresh_magnetic_models())]
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        for task in tasks:
            with suppress(asyncio.CancelledError):
                await task
        close_error_log(error_handler)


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
        direct={'/pdf':'print','/preview':'print','/viewport':'viewport'}
        queue=direct.get(request.url.path.rstrip('/'))
        try:
            if queue and request.method in ('GET','POST'):
                admit_render(request,queue)
        except HTTPException as error:
            response=JSONResponse({'detail':error.detail},status_code=error.status_code,headers=error.headers)
        else:
            response=await call_next(request)
        status=response.status_code
        response.headers['X-Request-ID']=request_id
        response.headers['Referrer-Policy']='no-referrer'
        return response
    finally:
        path=request.url.path
        if status >= 400 and path != '/client-error':
            route = getattr(request.scope.get('route'), 'path', '<unmatched>')
            error_log.warning('http request=%s method=%s route=%s status=%s',
                              request_id, request.method, route, status)
        if status>=400 or (path!='/health' and not path.startswith('/map-render/result/')):
            logger.info('request id=%s method=%s path=%s status=%s ms=%.0f',
                        request_id,request.method,request.url.path,status,
                        (time.perf_counter()-started)*1000)

class ClientError(BaseModel):
    category: Literal['http','network','timeout','content-type','decode','ui','script',
                      'wrong-slice','delivery-blocked','wrong-part','invalid-result']
    request_id: str | None = Field(default=None, pattern=r'^[a-f0-9]{12}$')
    job_id: str | None = Field(default=None, pattern=r'^[a-f0-9]{12}$')
    status: int | None = Field(default=None, ge=100, le=599)


@app.post('/client-error', include_in_schema=False)
def record_client_error(event: ClientError):
    error_log.warning('browser category=%s status=%s request=%s job=%s',
                      event.category, event.status, event.request_id, event.job_id)
    return Response(status_code=204)


def parse_settings(model,settings):
    try:
        return model.model_validate_json(settings)
    except ValidationError as error:
        raise HTTPException(422,error.errors(include_input=False,include_context=False,
                                             include_url=False)) from error

BASES_WITH_CONTOURS = frozenset({'topo'})
LOCAL_BASES={'osm':'osm','grpk_local':'grpk'}
OVERLAY_ORDER=('grpk','osm','forest','wetlands','compartments','water','hillshade',
               'contours','buildings','roads','tracks','forest_boundaries','forest_lines','parcels','names')
# Compatibility policy, independent of provider availability. Exposed to the UI
# now; selection and rendering enforcement are introduced in stages 3 and 4.
OVERLAY_COMPATIBILITY = {
    'topo': frozenset({'parcels'}),
    'detail': frozenset({'contours', 'hillshade', 'compartments', 'parcels'}),
    'grpk_local': frozenset({'contours', 'hillshade', 'compartments', 'parcels'}),
    'osm': frozenset({'contours', 'hillshade', 'compartments', 'forest_lines',
                      'forest_boundaries', 'wetlands', 'parcels'}),
    'aerial': frozenset(OVERLAY_ORDER),
    'blank': frozenset(OVERLAY_ORDER),
}


def compatible_overlays(base):
    allowed = OVERLAY_COMPATIBILITY[base]
    return [key for key in OVERLAY_ORDER if key in allowed]


class Sheet(BaseModel):
    model_config=ConfigDict(extra='forbid')
    lat:float=Field(54.6872,ge=53,le=57)
    lon:float=Field(25.2797,ge=18,lt=30)
    paper:Literal['A4','A3']='A4'
    landscape:bool=True
    scale:Literal[10000,25000,50000]=25000
    mode:Literal['calibration','local','aerial','topo','detail','hybrid']='calibration'
    base:Literal['blank','aerial','aerial2','topo','detail','osm','grpk_local']|None=None
    overlays:dict[Literal['grpk','osm','contours','hillshade','roads','tracks','names','buildings','water','forest','wetlands','compartments','forest_boundaries','forest_lines','parcels'],float]=Field(default_factory=dict)
    grid:bool=True
    contours:bool=False
    interval:Literal[5,10,20]=10
class Coordinate(BaseModel):
    lat:float=Field(ge=53,le=57)
    lon:float=Field(ge=18,lt=30)
    precision:int=Field(5,ge=0,le=5)
class Reference(BaseModel):
    mgrs:str=Field(max_length=32)
@lru_cache(maxsize=4)
def _read_config(path, signature):
    return Path(path).read_text()


def config():
    p=os.getenv('MAP_CONFIG')
    if not p:return {}
    stat=Path(p).stat()
    signature=(stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns)
    settings=json.loads(_read_config(p,signature))
    parcels=os.getenv('MAP_PARCELS')
    if parcels and Path(parcels).is_file():
        settings.setdefault('vector_groups',{})['parcels']=[
            {'path':parcels,'layer':'parcel_boundaries','kind':'parcel_boundary'}]
        settings.setdefault('group_attribution',{})['parcels']=(
            'Parcel boundaries: Centre of Registers / SSVA INSPIRE (CC BY 4.0, adapted) '
            'https://data.gov.lt/datasets/3575/')
    return settings
def geom(s,dpi=300,*,require_single_zone=False):
    try:return geometry(s.lat,s.lon,s.paper,s.landscape,s.scale,dpi,require_single_zone=require_single_zone)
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
    return dict(grid_zones=[34,35] if zone_grid.crosses(sr-32600,b) else [sr-32600],paper_mm=[pw,ph],map_mm=[w,h],epsg=sr,bounds=b,pixels=[W,H],grid_mm=1000000/s.scale,center_mgrs=encode(s.lat,s.lon),center_mgrs_10m=format_centre(s.lat,s.lon))
def normalize_overlays(s):
    """Drop redundant overlays without mutating the caller's settings."""
    allowed = OVERLAY_COMPATIBILITY.get(s.base)
    if allowed is None:
        if (s.base or s.mode) not in BASES_WITH_CONTOURS:
            return s
        allowed = frozenset(OVERLAY_ORDER) - {'contours'}
    return s.model_copy(update={
        'contours': s.contours and 'contours' in allowed,
        'overlays': {key: value for key, value in s.overlays.items() if key in allowed},
    })


@app.get('/coverage', include_in_schema=False)
def print_coverage(settings: str = Query(max_length=4096)):
    from print_coverage import warnings_for
    s = normalize_overlays(parse_settings(Sheet, settings))
    terrain = bool(s.overlays.get('hillshade') or (
        (s.base or s.mode) not in BASES_WITH_CONTOURS and
        s.overlays.get('contours', s.contours)))
    g = geom(s)
    return JSONResponse({'warnings': warnings_for(g,config(),terrain)},
                        headers={'Cache-Control':'no-store'})


@app.get('/imagery-date')
def acquisition_date(lat: float = Query(ge=53.8, le=56.6), lon: float = Query(ge=20.8, le=27.0)):
    from imagery_date import imagery_date
    if os.getenv('ALLOW_REMOTE') != '1' or 'aerial' not in config().get('approved_remote', []):
        raise HTTPException(403, 'Remote imagery disabled')
    return imagery_date(lat, lon)


@app.get('/sources')
def sources():
    cfg=config()
    allowed=set(cfg.get('approved_remote',[])) if os.getenv('ALLOW_REMOTE')=='1' else set()
    groups=cfg.get('vector_groups',{})
    bases=[{'id':'blank','available':True}]
    bases.extend({'id':key,'available':key in allowed} for key in SERVICES if key != 'aerial2')
    bases.extend({'id':key,'available':bool(cfg.get('attribution') and groups.get(group))}
                 for key,group in LOCAL_BASES.items())
    overlays=[
        {'id':key,'available':bool(cfg.get('attribution') and
                                   (cfg.get('dem') if key in ('contours','hillshade') else groups.get(key)))}
        for key in OVERLAY_ORDER
    ]
    for base in bases:
        base['includes_contours'] = base['id'] in BASES_WITH_CONTOURS
        base['compatible_overlays'] = compatible_overlays(base['id'])
        year=map_source_year(base['id'],cfg.get('source_years'))
        if year:base['year']=year
    return {'bases':bases,'overlays':overlays}
def custom_image(s,g):
    s = normalize_overlays(s)
    from PIL import Image
    from datasets import draw_vectors,contours
    from local_layers import hillshade,elevation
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
    elevation_data=None
    for k in OVERLAY_ORDER:
        if k==base_group:
            continue
        if k not in overlays:continue
        opacity=overlays[k]
        if not 0<=opacity<=1:raise HTTPException(422,'Opacity must be between 0 and 1')
        if not opacity:continue
        if not available[k]:raise HTTPException(403,'Overlay unavailable: '+k)
        if k in ('hillshade','contours'):
            if elevation_data is None:
                elevation_data=elevation(g,cfg['dem'])
            layer=hillshade(g,cfg['dem'],elevation_data=elevation_data) if k=='hillshade' else contours(g,cfg['dem'],s.interval,elevation_data=elevation_data)[0]
        else:
            layer=draw_vectors(g,cfg['vector_groups'][k])
        if opacity != 1:
            layer.putalpha(layer.getchannel('A').point(lambda a:round(a*opacity)))
        im=Image.alpha_composite(im,layer)
        attr.append(local_credits.get('dem' if k in ('contours','hillshade') else k,cfg['attribution']))
    return im.convert('RGB'),'; '.join(dict.fromkeys(attr)) or 'Blank background'
def image(s,g):
    s = normalize_overlays(s)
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
def georeference_png(data, geometry):
    """Add map placement to the original PNG without re-encoding its pixels."""
    _, _, width, height, epsg, bounds, *_ = geometry
    pixels_per_mm = 300 / 25.4
    reference = {
        'version': 1, 'epsg': epsg, 'bounds': bounds,
        'frame': [10 * pixels_per_mm, 10 * pixels_per_mm,
                  width * pixels_per_mm, height * pixels_per_mm],
    }
    chunk = b'tEXtMGRS-Map\0' + json.dumps(reference, separators=(',', ':')).encode('ascii')
    return (data[:33] + struct.pack('>I', len(chunk) - 4) + chunk
            + struct.pack('>I', zlib.crc32(chunk)) + data[33:])


def render_request(s,preview,request_id,include_margin=False,full_image=False,exports=False,stage=None):
    if not lock.acquire(False):raise HTTPException(429,'Renderer busy')
    try:
        if stage:stage("Rendering map")
        g=geom(s,96 if preview else 300)
        margin_image=None
        if include_margin:
            pw,ph,w,h,sr,(x0,y0,x1,y1),width,height=g
            px,py=round(width*.21),round(height*.21)
            dx,dy=(x1-x0)*px/width,(y1-y0)*py/height
            try:
                margin_bounds=(x0-dx,y0-dy,x1+dx,y1+dy)
                margin_image,attr=image(s,(pw,ph,w*(width+2*px)/width,h*(height+2*py)/height,
                    sr,margin_bounds,width+2*px,height+2*py))
            except (RenderCancelled, ProviderTransportError):
                raise
            except Exception:
                logger.warning('Surrounding print map failed id=%s',request_id,exc_info=True)
            if margin_image is not None:
                im=margin_image.crop((px,py,px+width,py+height))
                if (s.base or s.mode) in SERVICES:
                    check_coverage(im, s.base or s.mode)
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
                import pymupdf
                with pymupdf.open(p) as doc: data=doc[0].get_pixmap(dpi=300 if full_image or exports else 96).tobytes('png')
                if full_image or exports:
                    data = georeference_png(data, g)
                response=Response(data,media_type='image/png',headers={'Cache-Control':'no-store'})
                if exports:
                    response.print_pdf=p.read_bytes()
                if margin_image is not None:
                    buffer=io.BytesIO()
                    margin_image.thumbnail((1000,1000))
                    if s.grid and zone_grid.crosses(sr-32600,margin_bounds):
                        from PIL import ImageDraw
                        ink='#ffed8c' if source in AERIAL_BASES else '#263f58'
                        zone_grid.draw_raster(ImageDraw.Draw(margin_image),sr-32600,margin_bounds,*margin_image.size,ink)
                        response.margin_grid=True
                    margin_image.save(buffer,format='JPEG',quality=72,optimize=True)
                    response.print_margin=buffer.getvalue()
                return response
            return Response(p.read_bytes(),media_type='application/pdf',headers={'Content-Disposition':'attachment; filename="map.pdf"','Cache-Control':'no-store'})
    except ProviderUnavailable as e:raise HTTPException(502,str(e)) from e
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
class Move(Sheet):
    navigation: bool = False
    east_fraction:float=Field(ge=-2,le=2)
    north_fraction:float=Field(ge=-2,le=2)
@app.post('/move')
def move(s:Move):
    _,_,_,_,sr,b,_,_=geom(s)
    x=(b[0]+b[2])/2+s.east_fraction*(b[2]-b[0]); y=(b[1]+b[3])/2+s.north_fraction*(b[3]-b[1])
    lon,lat=transform(sr-32600,True).transform(x,y)
    try:
        target=Sheet(**{**s.model_dump(exclude={'east_fraction','north_fraction','navigation'}),'lat':lat,'lon':lon})
    except ValidationError as error:
        raise HTTPException(422,'The new map centre is outside the supported area.') from error
    geom(target)
    return {'lat':lat,'lon':lon}
def accepts_gzip(headers):
    for item in headers.get('accept-encoding', '').lower().split(','):
        name, _, params = item.strip().partition(';')
        if name.strip() == 'gzip':
            if not params:
                return True
            try:
                return 0 < float(params.strip().removeprefix('q=')) <= 1
            except ValueError:
                return False
    return False


class FrontendFiles(StaticFiles):
    """Serve build-time gzip variants through the normal static file checks."""
    def __init__(self, directory):
        super().__init__(directory=directory)
        self.compressed = {p.stem for p in Path(directory).glob('*.gz')
                           if p.stem.endswith(('.js', '.css'))}

    async def get_response(self, path, scope):
        if path not in self.compressed:
            return await super().get_response(path, scope)
        headers = Request(scope).headers
        compressed = 'range' not in headers and accepts_gzip(headers)
        response = await super().get_response(path + '.gz' if compressed else path, scope)
        response.headers.add_vary_header('Accept-Encoding')
        if compressed:
            response.headers['Content-Encoding'] = 'gzip'
            response.headers['Content-Type'] = 'text/css' if path.endswith('.css') else 'text/javascript'
        return response


@lru_cache(maxsize=1)
def frontend_revision():
    digest = hashlib.sha256()
    static = Path(__file__).parent / 'static'
    ignored = {'maplibre-gl.mjs', 'maplibre-gl-worker.mjs', 'maplibre-gl-shared.mjs'}
    for path in sorted(static.rglob('*')):
        if path.suffix in ('.js', '.css', '.mjs', '.geojson', '.json', '.html') and path.name not in ignored and not path.name.startswith("gps2"):
            digest.update(path.relative_to(static).as_posix().encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


@lru_cache(maxsize=1)
def compressed_home(html):
    return gzip.compress(html.encode('utf-8'), compresslevel=5, mtime=0)


app.mount('/static',FrontendFiles(directory=Path(__file__).parent/'static'),name='static')
app.mount('/vector-build-' + frontend_revision(),
          StaticFiles(directory=Path(__file__).parent / 'static' / 'vector'),
          name='versioned-vector')

NAV_VECTOR_ROOT = Path('/data/navigation-v2')


def active_vector_revision():
    if os.getenv('ENABLE_NAV_V2') != '1':
        return None
    try:
        revision = json.loads((NAV_VECTOR_ROOT / 'state.json').read_text())['active']
        if not isinstance(revision, str) or not re.fullmatch(r'[0-9a-f]{12}', revision):
            return None
        return revision if (NAV_VECTOR_ROOT / f'{revision}.pmtiles').is_file() else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def vector_navigation_available():
    return active_vector_revision() is not None


@app.get('/navigation/vector-manifest', include_in_schema=False)
def navigation_vector_manifest():
    revision = active_vector_revision()
    if revision is None:
        raise HTTPException(404, 'Vector navigation unavailable')
    return JSONResponse({'archive': f'/navigation/vector-archive/{revision}.pmtiles'},
                        headers={'Cache-Control': 'no-store'})


@app.get('/navigation/vector-archive/{revision}.pmtiles', include_in_schema=False)
def navigation_vector_archive(revision: str):
    if os.getenv('ENABLE_NAV_V2') != '1' or not re.fullmatch(r'[0-9a-f]{12}', revision):
        raise HTTPException(404, 'Vector navigation unavailable')
    archive = NAV_VECTOR_ROOT / f'{revision}.pmtiles'
    if not archive.is_file():
        archive = Path('/data/pilot') / f'nav-v2-{revision}.pmtiles'
    if not archive.is_file():
        raise HTTPException(404, 'Vector archive unavailable')
    return FileResponse(archive, media_type='application/octet-stream',
                        headers={'Cache-Control': 'public, max-age=31536000, immutable'})


@app.get('/vector-outline', include_in_schema=False)
def vector_outline(settings: str = Query(max_length=4096)):
    if not vector_navigation_available():
        raise HTTPException(404, 'Vector navigation unavailable')
    from pyproj import Transformer
    sheet = parse_settings(Sheet, settings)
    _, _, _, _, epsg, bounds, *_ = geom(sheet)
    w, s, e, n = bounds
    inv = Transformer.from_crs(epsg, 4326, always_xy=True)
    corners = [(w, s), (e, s), (e, n), (w, n), (w, s)]
    ring = [
        inv.transform(x + (xx - x) * i / 16, y + (yy - y) * i / 16)
        for (x, y), (xx, yy) in zip(corners, corners[1:])
        for i in range(16)
    ]
    return {'type': 'Polygon', 'coordinates': [ring + [ring[0]]]}


@app.get('/gps/', include_in_schema=False)
def gps_viewer():
    html = (Path(__file__).parent / 'static/gps.html').read_text(encoding='utf-8')
    for asset in ('gps.js', 'gps.css', 'gps-projection.js'):
        html = html.replace('/static/' + asset, '/static/' + asset + '?v=' + frontend_revision())
    return Response(html, media_type='text/html',
                    headers={'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer'})


@app.get('/gps/sw.js', include_in_schema=False)
def gps_worker():
    script = (Path(__file__).parent / 'static/gps-sw.js').read_text(encoding='utf-8')
    return Response(script.replace('__GPS_REVISION__', frontend_revision()),
                    media_type='text/javascript', headers={'Cache-Control': 'no-cache'})


@lru_cache(maxsize=1)
def gps2_revision():
    static = Path(__file__).parent / 'static'
    digest = hashlib.sha256()
    for path in sorted(static.iterdir()):
        if (path.name.startswith('gps2') or path.name == 'gps-projection.js') and path.suffix in ('.js', '.css', '.html'):
            digest.update(path.name.encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


@app.get('/gps2/', include_in_schema=False)
def gps2_viewer():
    html = (Path(__file__).parent / 'static/gps2.html').read_text(encoding='utf-8')
    for asset in ('gps2.js', 'gps2.css', 'gps-projection.js', 'gps2-qr-library.js', 'gps2-qr.js'):
        html = html.replace('/static/' + asset, '/static/' + asset + '?v=' + gps2_revision())
    return Response(html, media_type='text/html',
                    headers={'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer'})


@app.get('/gps2/sw.js', include_in_schema=False)
def gps2_worker():
    script = (Path(__file__).parent / 'static/gps2-sw.js').read_text(encoding='utf-8')
    return Response(script.replace('__GPS_REVISION__', gps2_revision()),
                    media_type='text/javascript', headers={'Cache-Control': 'no-cache'})


@app.get('/',include_in_schema=False)
def home(request: Request):
    html=(Path(__file__).parent/'static/index.html').read_text(encoding='utf-8')
    html=html.replace('v=share-v47', 'v='+frontend_revision())
    html=html.replace('data-vector-build=""', f'data-vector-build="{frontend_revision()}"')
    if vector_navigation_available():
        html=html.replace('data-nav-v2="0"', 'data-nav-v2="1"')
    configured_path=os.getenv('MAP_STARTUP_IMAGE')
    if configured_path and 'osm' in config().get('vector_groups',{}):
        path=Path(configured_path)
        if path.is_file() and path.stat().st_size<=512*1024:
            encoded=base64.b64encode(path.read_bytes()).decode('ascii')
            html=html.replace('<!--STARTUP_MAP-->',
                              f'<script type="application/json" id="startup-map">"{encoded}"</script>')
    headers = {'Cache-Control':'no-store', 'Vary':'Accept-Encoding'}
    if accepts_gzip(request.headers):
        headers['Content-Encoding'] = 'gzip'
        return HTMLResponse(compressed_home(html), headers=headers)
    return HTMLResponse(html, headers=headers)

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


def navigation_revision(specs):
    """Version tiles by render schema, configuration and dataset metadata."""
    files=[]
    for path in sorted({spec['path'] for spec in specs}):
        for candidate in (path,path+'-wal',path+'-shm'):
            try:
                stat=os.stat(candidate)
                files.append((candidate,stat.st_ino,stat.st_size,stat.st_mtime_ns))
            except FileNotFoundError:
                files.append((candidate,None))
    payload=json.dumps([1,specs,files],sort_keys=True).encode()
    return hashlib.sha256(payload).hexdigest()[:24]


@app.get('/navigation/layout', include_in_schema=False)
def navigation_layout(settings: str = Query(max_length=4096)):
    view = parse_settings(View, settings)
    _, _, w, h, sr, (west, south, east, north), _, _ = geom(view, require_single_zone=False)
    span = (east - west) * view.zoom
    level = round(math.log2(span / view.width))
    metres_per_tile = 512 * 2**level
    cfg = config()
    groups = cfg.get('vector_groups', {})
    if not groups.get('osm') or not navigation_specs(groups):
        raise HTTPException(503, 'Local navigation tiles unavailable')
    return {
        'zone': sr - 32600, 'level': level, 'width': view.width, 'height': round(view.width * h / w),
        'x': (west + east - span) / (2 * metres_per_tile),
        'y': -(south + north + span * h / w) / (2 * metres_per_tile),
        'tilePixels': metres_per_tile * view.width / span,
        'credit': cfg.get('group_attribution', {}).get('osm', '© OpenStreetMap contributors'),
        'revision': navigation_revision(navigation_specs(groups)),
    }


@lru_cache(maxsize=256)
def navigation_tile(zone, level, x, y, specs_json, revision=None):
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
navigation_inflight = {}


async def shared_navigation_tile(*key):
    """Coalesce requests and stop obsolete work once the last waiter leaves."""
    entry = navigation_inflight.get(key)
    if entry is None:
        cancellation = threading.Event()
        async def render_tile():
            async with navigation_slots:
                token=render_cancelled.set(cancellation)
                try:
                    check_render_cancelled()
                    return await run_in_threadpool(navigation_tile, *key)
                finally:
                    render_cancelled.reset(token)

        def finished(done):
            if navigation_inflight.get(key) is entry:
                navigation_inflight.pop(key, None)
            if not done.cancelled():
                done.exception()

        task = asyncio.create_task(render_tile())
        entry={'task':task,'cancel':cancellation,'waiters':0}
        navigation_inflight[key] = entry
        task.add_done_callback(finished)
    entry['waiters']+=1
    try:
        return await asyncio.shield(entry['task'])
    finally:
        entry['waiters']-=1
        if not entry['waiters'] and not entry['task'].done():
            entry['cancel'].set()
            if navigation_inflight.get(key) is entry:
                navigation_inflight.pop(key,None)


async def navigation_until_disconnect(request, *key):
    task=asyncio.create_task(shared_navigation_tile(*key))
    try:
        while not task.done():
            if await request.is_disconnected():
                raise HTTPException(499,'Navigation request disconnected')
            await asyncio.wait((task,),timeout=.15)
        return task.result()
    finally:
        if not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


@app.get('/navigation/tile/{zone}/{level}/{x}/{y}', include_in_schema=False)
async def navigation_tile_get(request: Request, zone: int, level: int, x: int, y: int, v: str = Query(default="", max_length=64)):
    span = 512 * 2**level if 1 <= level <= 8 else 0
    if zone not in (34, 35) or not span or not 150_000 - span <= x * span <= 850_000 or not 5_700_000 <= -y * span <= 6_500_000 + span:
        raise HTTPException(404, 'Tile outside the supported area')
    specs = navigation_specs(config().get('vector_groups', {}))
    if not specs:
        raise HTTPException(503, 'Local navigation tiles unavailable')
    revision=navigation_revision(specs)
    content = await navigation_until_disconnect(request, zone, level, x, y, json.dumps(specs, sort_keys=True), revision)
    return Response(content, media_type='image/jpeg', headers={'Cache-Control': 'private, max-age=300' if v==revision else 'no-store'})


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
            if zone_grid.crosses(sr-32600,bounds):
                zone_grid.draw_raster(d,sr-32600,bounds,W,H,grid_color)
            else:
                for e in range(math.ceil(bounds[0]/1000)*1000,math.floor(bounds[2]/1000)*1000+1,1000):
                    px=(e-bounds[0])/(2*dx)*W;d.line((px,0,px,H),fill=grid_color)
                for n in range(math.ceil(bounds[1]/1000)*1000,math.floor(bounds[3]/1000)*1000+1,1000):
                    py=(bounds[3]-n)/(2*dy)*H;d.line((0,py,W,py),fill=grid_color)
        if attr:d.text((8,H-18),attr.encode('ascii','replace').decode(),fill='black')
        buf=io.BytesIO();im.save(buf,format='PNG');return Response(buf.getvalue(),media_type='image/png',headers={'Cache-Control':'no-store'})
    except ProviderUnavailable as e:raise HTTPException(502,str(e)) from e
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


def parse_job(kind, settings):
    return parse_settings(View if kind == 'viewport' else Sheet, settings)


def render_payload(kind, settings, request, update_stage):
    if kind=='viewport':
        response=viewport(settings,request)
    else:
        response=render_request(settings,kind=='preview',request.state.request_id,include_margin=kind=='preview',full_image=kind=='png',
                                exports=kind=='exports',stage=update_stage if kind=='exports' else None)
    result={'body':response.body,'media_type':response.media_type,'status':200,'full_image':kind in ('png','exports')}
    if kind=='exports':result['print_pdf']=response.print_pdf
    if kind=='preview':
        result['sheet']=sheet(settings)
        result['sheet']['margin_grid']=getattr(response,'margin_grid',False)
        result['print_margin']=getattr(response,'print_margin',None)
    return result


app.include_router(job_router(parse_job, render_payload))
