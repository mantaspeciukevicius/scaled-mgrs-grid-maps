"""Render queues, result retention and browser download routes."""
from collections import defaultdict, deque
from statistics import median
import base64
import io
import re
import logging
import os
import tempfile
from weakref import WeakSet
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from render_admission import admit_render
from secrets import compare_digest, token_urlsafe
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from render import RenderCancelled, check_render_cancelled, render_cancelled

from user_error_log import error_log

logger = logging.getLogger('uvicorn.error')


# Short JSON responses let the browser render through previews that time out
# slow HTTP requests or reject binary responses.
jobs={}
jobs_lock=threading.Lock()
executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='map-render')
viewport_executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='map-viewport')
MAX_RESULT_BYTES=96*1024*1024
MAX_EXPORT_BYTES=512*1024*1024
MAX_JOBS=24
CHUNK_SIZE=96*1024
JOB_TTL=180
PDF_JOB_TTL=900
RenderKind=Literal['viewport','preview','pdf','png','exports']


def live_job(key):
    """Look up a job while holding jobs_lock, dropping expired results."""
    job = jobs.get(key)
    if job is not None and 'finished' in job and time.monotonic() - job['finished'] >= job['ttl']:
        del jobs[key]
        return None
    return job


def expire_render_jobs(now):
    for key,job in list(jobs.items()):
        finished=job.get('finished')
        if finished is not None and now-finished>=job['ttl']:
            del jobs[key]


# Include downloads still open after a browser cleanup request.
open_exports = WeakSet()


class ExportFile:
    """Anonymous file shared by a job and any downloads still in progress."""
    def __init__(self, data):
        self.file = tempfile.TemporaryFile(dir=os.getenv('MAP_EXPORT_DIR') or None)
        self.size = self.file.write(data)
        self.file.flush()
        if self.size != len(data):
            raise OSError('Incomplete export write')
        open_exports.add(self)

    def __len__(self):
        return self.size

    def __getitem__(self, region):
        # Independent offsets allow simultaneous downloads of the same file.
        start, stop, _ = region.indices(self.size)
        return os.pread(self.file.fileno(), stop - start, start)

    def chunks(self):
        for start in range(0, self.size, CHUNK_SIZE):
            yield self[start:start+CHUNK_SIZE]


def store_export(result):
    size = len(result['body']) + len(result.get('print_pdf', b''))
    # Only the single print worker creates exports. Cleanup can only free space.
    with jobs_lock:
        expire_render_jobs(time.monotonic())
        used = sum(map(len, open_exports))
    if used + size > MAX_EXPORT_BYTES:
        return {'status':507, 'detail':'Print storage is full. Try again in a few minutes.'}
    try:
        for field in ('body', 'print_pdf'):
            if field in result:
                result[field] = ExportFile(result[field])
    except OSError:
        logger.exception('Temporary export storage unavailable')
        return {'status':507, 'detail':'Could not save print files. Please try again later.'}
    result['export_bytes'] = size
    return result


def result_bytes(job):
    if job.get('export_bytes'):
        return 0
    return sum(len(job.get(key) or b'') for key in ('body', 'print_margin', 'print_pdf', 'thumbnail'))


def make_thumbnail(body):
    from PIL import Image

    with Image.open(io.BytesIO(body)) as raster:
        raster.thumbnail((1200,1200),Image.Resampling.LANCZOS)
        rgb=raster.convert('RGB')
        for quality in (80,70,60):
            output=io.BytesIO()
            rgb.save(output,format='JPEG',quality=quality,optimize=True)
            if output.tell()<=200*1024:
                break
    return output.getvalue()


def trim_finished_jobs(reserved_slots=0):
    retained = sum(map(result_bytes, jobs.values()))
    oldest_first = sorted(jobs.items(), key=lambda item: item[1].get('finished', float('inf')))
    for _, job in oldest_first:
        if retained <= MAX_RESULT_BYTES:
            break
        retained -= len(job.pop('thumbnail', b''))
    for key, job in oldest_first:
        if len(jobs) + reserved_slots <= MAX_JOBS and retained <= MAX_RESULT_BYTES:
            break
        if 'finished' in job and not job.get('export_bytes'):
            retained -= result_bytes(job)
            del jobs[key]


class RenderCleanup(BaseModel):
    tokens:dict[str,str]=Field(max_length=64)


# Only successful print jobs contribute, without user or location data.
durations = defaultdict(lambda: deque(maxlen=20))


def estimated_wait(job_id, now):
    """Called under jobs_lock. Estimate time until this job starts."""
    seconds = 0
    for key, entry in jobs.items():
        if key == job_id:
            break
        if entry.get('queue') != 'print' or 'finished' in entry or entry['cancel'].is_set():
            continue
        category = entry['category']
        samples = durations.get(category)
        typical = median(samples) if samples else (8 if category[0] == 'preview' else 20)
        elapsed = max(0, now - entry.get('started_at', now))
        seconds += max(1, typical - elapsed)
    return max(1, round(seconds))


def render_job(job_id,kind,settings,request,render_payload):
    source=settings.base or settings.mode
    started=time.perf_counter()
    with jobs_lock:
        cancellation = jobs[job_id]['cancel']
        if cancellation.is_set():
            del jobs[job_id]
            return
        jobs[job_id]['started'] = True
        jobs[job_id]['started_at'] = started
        jobs[job_id]['stage'] = 'Rendering map'

    def update_stage(message):
        with jobs_lock:
            jobs[job_id]['stage']=message

    token = render_cancelled.set(cancellation)
    try:
        check_render_cancelled()
        result = render_payload(kind, settings, request, update_stage)
        if kind in ('exports', 'png', 'pdf') and result['status'] == 200 and not cancellation.is_set():
            result = store_export(result)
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
            if kind != 'viewport' and result['status']==200:
                durations[jobs[job_id]['category']].append(time.perf_counter()-started)
            jobs[job_id].update(result,finished=time.monotonic())
            trim_finished_jobs()
    if not cancellation.is_set() and result['status'] >= 400:
        detail = ' '.join(str(result.get('detail') or '').split())[:300]
        error_log.warning('render job=%s kind=%s source=%s status=%s detail=%s',
                          job_id, kind, source, result['status'], detail)
    logger.info('map job id=%s kind=%s source=%s status=%s ms=%.0f',
                job_id,kind,source,result['status'],(time.perf_counter()-started)*1000)


def job_router(parse_job, render_payload):
    router = APIRouter()

    def job_started(job_id,job):
        payload={'job':job_id,'cleanup_token':job['cleanup_token'].decode()}
        if job.get('download_token'):
            payload['download_token']=job['download_token']
        return JSONResponse(payload,status_code=202,headers={'Cache-Control':'no-store'})

    def authorized(job,token):
        expected=job.get('download_token')
        return bool(expected and token and len(token)==len(expected) and token.isascii()
                    and compare_digest(expected,token))

    @router.post('/map-render/cleanup',include_in_schema=False)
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


    @router.get('/map-render/start/{kind}',include_in_schema=False)
    @router.get('/map-render/start/{kind}/{attempt}',include_in_schema=False)
    def start_render(kind:RenderKind,request:Request,settings:str=Query(max_length=4096),attempt:str|None=None):
        # Each user action gets a random secret independent of the gateway retry URL.
        key = request.headers.get('Idempotency-Key')
        if key is not None and not re.fullmatch(r'[0-9a-f]{32}', key):
            raise HTTPException(400, 'Invalid render request key')
        parsed = parse_job(kind, settings)
        job_id=request.state.request_id
        with jobs_lock:
            expire_render_jobs(time.monotonic())
            # Match before admission, even when the last free slot went to this job.
            if key is not None:
                for existing_id, existing in jobs.items():
                    if existing.get('request_key') != key:
                        continue
                    if existing['submission'] != (kind, settings) or existing['cancel'].is_set():
                        raise HTTPException(409, 'Render request changed or cancelled')
                    return job_started(existing_id,existing)
            queue = 'viewport' if kind == 'viewport' else 'print'
            limit = 2 if queue == 'viewport' else 10
            if sum(job['queue'] == queue and 'finished' not in job for job in jobs.values()) >= limit:
                raise HTTPException(429,'The map queue is full. Try again shortly.')
            trim_finished_jobs(reserved_slots=1)
            if len(jobs) >= MAX_JOBS:
                raise HTTPException(429, 'All map slots are busy. Try again shortly.')
            admit_render(request,queue)
            cleanup_token=token_urlsafe(24)
            jobs[job_id]={'ttl':PDF_JOB_TTL if kind in ('pdf','png','exports') else JOB_TTL,
                          'stage':'Waiting for renderer','cleanup_token':cleanup_token.encode(),
                          'queue':queue,'category':(kind,parsed.base or parsed.mode,parsed.paper),'cancel':threading.Event()}
            if kind in ('pdf','png','exports'):
                jobs[job_id]['download_token']=token_urlsafe(32)
            if key is not None:
                jobs[job_id].update(request_key=key, submission=(kind, settings))
            worker = viewport_executor if kind == 'viewport' else executor
            jobs[job_id]['future'] = worker.submit(render_job,job_id,kind,parsed,request,render_payload)
            return job_started(job_id,jobs[job_id])


    @router.get('/map-render/result/{job_id}',include_in_schema=False)
    @router.get('/map-render/result/{job_id}/poll/{poll}',include_in_schema=False)
    @router.get('/map-render/result/{job_id}/part/{part}',include_in_schema=False)
    @router.get('/map-render/result/{job_id}/slice/{offset}/{length}/{attempt}',include_in_schema=False)
    def render_result(job_id:str,request:Request,part:int|None=None,poll:int|None=None,
                      offset:int|None=None,length:int|None=None,attempt:str|None=None):
        if len(job_id)!=12 or any(char not in '0123456789abcdef' for char in job_id):
            raise HTTPException(404,'Map job not found')
        with jobs_lock:
            job=live_job(job_id)
            if job is None or (job.get('download_token') and not authorized(job,request.headers.get('X-Map-Download-Token'))):
                raise HTTPException(404,'Map job expired or not found')
            if 'finished' not in job:
                result={'state':'pending','stage':job['stage']}
                if not job.get('started') and 'queue' in job:
                    waiting = [key for key, entry in jobs.items()
                               if entry.get('queue') == job['queue'] and 'finished' not in entry
                               and not entry.get('started') and not entry['cancel'].is_set()]
                    if job_id in waiting:
                        result['queue_position'] = waiting.index(job_id) + 1
                        if job['queue']=='print':
                            result['wait_seconds']=estimated_wait(job_id,time.perf_counter())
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


    @router.get('/print-margin/{job_id}',include_in_schema=False)
    def print_margin(job_id:str):
        with jobs_lock:
            job=live_job(job_id)
            if not job or job.get('download_token') or not job.get('print_margin'):
                raise HTTPException(404,'Surrounding print map unavailable')
            body=job['print_margin']
        return Response(body,media_type='image/jpeg',headers={'Cache-Control':'no-store'})


    @router.get('/print-view/{job_id}/{attempt}',include_in_schema=False)
    @router.get('/print-image/{job_id}/{attempt}',include_in_schema=False)
    def compact_print_view(job_id:str,attempt:str,request:Request):
        """Serve the same compact JPEG directly or embedded in HTML."""

        with jobs_lock:
            job=live_job(job_id)
            if not job or job.get('download_token') or not job.get('sheet'):
                raise HTTPException(404,'Print preview expired or not found')
            body=job['body']
            thumbnail_lock=job.setdefault('thumbnail_lock',threading.Lock())
        # Serialize only callers for the same preview. Never encode under jobs_lock.
        with thumbnail_lock:
            with jobs_lock:
                thumbnail=job.get('thumbnail')
            if thumbnail is None:
                thumbnail=make_thumbnail(body)
                with jobs_lock:
                    # Optional thumbnails must never displace a downloadable file.
                    if (live_job(job_id) is job and
                            sum(map(result_bytes, jobs.values())) + len(thumbnail) <= MAX_RESULT_BYTES):
                        job['thumbnail']=thumbnail
        if request.url.path.startswith('/print-image/'):
            return Response(thumbnail,media_type='image/jpeg',headers={'Cache-Control':'no-store'})
        encoded=base64.b64encode(thumbnail).decode('ascii')
        logger.info('compact print preview served id=%s bytes=%s',job_id,len(thumbnail))
        return HTMLResponse(
            f'<!doctype html><title>Print preview</title><script type="application/json" id="print-image">"{encoded}"</script>',
            headers={'Cache-Control':'no-store'},
        )

    @router.get('/print-file/{job_id}/map.pdf',include_in_schema=False)
    @router.get('/print-file/{job_id}/map.png',include_in_schema=False)
    def print_file(job_id:str,request:Request):
        is_png=request.url.path.endswith('.png')
        media_type='image/png' if is_png else 'application/pdf'
        label='PNG' if is_png else 'PDF'
        with jobs_lock:
            job=live_job(job_id)
            if not job or not authorized(job,request.query_params.get('token')):
                raise HTTPException(404,f'{label} expired or not found. Generate it again to get a new link.')
            if 'finished' not in job:
                return HTMLResponse(
                    '<!doctype html><meta name="viewport" content="width=device-width">'
                    f'<meta http-equiv="refresh" content="3"><title>Preparing {label}</title>'
                    f'<p>LarkBox is preparing your {label}. This page will retry in three seconds.</p>',
                    headers={'Cache-Control':'no-store'},
                )
            if job and job.get('status',200)!=200:
                raise HTTPException(job['status'],job['detail'])
            body=None
            if job:
                if not is_png and job.get('print_pdf'):
                    body=job['print_pdf']
                elif job.get('media_type')==media_type and (not is_png or job.get('full_image')):
                    body=job['body']
            if body is None:
                raise HTTPException(404,f'{label} expired or not found. Generate it again to get a new link.')
        logger.info('direct %s served id=%s bytes=%s',label,job_id,len(body))
        headers = {'Cache-Control':'no-store', 'Content-Length':str(len(body))}
        name = request.query_params.get('name', '')
        if not re.fullmatch(r'map_(?:[A-Za-z0-9_]{1,60}_)?[0-9]{2}\.[0-9]{6}_[0-9]{2}\.[0-9]{6}_[a-f0-9]{12}', name) or not name.endswith('_' + job_id):
            name = 'map'
        headers['Content-Disposition'] = f'{"inline" if is_png else "attachment"}; filename="{name}{".png" if is_png else ".pdf"}"'
        if isinstance(body, ExportFile):
            return StreamingResponse(body.chunks(), media_type=media_type, headers=headers)
        return Response(body, media_type=media_type, headers=headers)

    return router
