"""Exact UTM extent, tiled ArcGIS exports, vector grid PDF. No persistent imagery cache."""
import zone_grid
import http.client
import time
import logging
import urllib.error
import argparse, io, math, json, urllib.request, urllib.parse
from pathlib import Path
from contextvars import ContextVar, copy_context
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore
from PIL import Image
from reportlab.pdfgen import canvas
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.lib.colors import Color, black, white
from mgrs_lt import format_centre, squares_on_sheet, zone_for_lon, transform
from north_reference import draw_north_reference
from gps_qr import encode_compact_payload
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.graphics import renderPDF
BASE='https://www.geoportal.lt/arcgis/rest/services/NZT/'
SERVICES={'aerial2':'ORT2LT','aerial':'ORT10LT_2024_2026','topo':'TOP50LKS','detail':'GRPK'}
AERIAL_BASES={'aerial','aerial2','hybrid'}
REMOTE_CREDITS={
    'aerial2':'Geoportal.lt / NŽT / SSVA, ORT2LT',
    'aerial':'Geoportal.lt / NŽT / SSVA, ORT10LT',
    'topo':'Geoportal.lt / NŽT, TOP50LKS',
    'detail':'Geoportal.lt / SSVA, GRPK',
}

def map_source_year(source, configured=None):
    if configured is not None and source in configured:
        return configured[source]
    return '2024–2026' if source in ('aerial','hybrid') else None


class RemoteCoverageError(RuntimeError):
    pass

class RenderCancelled(Exception):
    pass


render_cancelled = ContextVar('render_cancelled', default=None)


def check_render_cancelled():
    event = render_cancelled.get()
    if event is not None and event.is_set():
        raise RenderCancelled()


def geometry(lat,lon,paper,land,scale,dpi=300,*,require_single_zone=False):
    pw,ph={'A4':(210,297),'A3':(297,420)}[paper]
    if land: pw,ph=ph,pw
    w,h=pw-20,ph-30; z=zone_for_lon(lon)
    if z not in (34,35) or not 53<=lat<=57: raise ValueError('Outside supported region')
    sr=32600+z; e,n=transform(z).transform(lon,lat)
    dx,dy=w*scale/2000,h*scale/2000; b=(e-dx,n-dy,e+dx,n+dy)
    inv=transform(z, True)
    for x in (b[0], b[2]):
        for y in (b[1], b[3]):
            corner = zone_for_lon(inv.transform(x,y)[0])
            if require_single_zone and corner != z:
                raise ValueError('Sheet crosses UTM zone boundary; choose smaller extent')
    return pw,ph,w,h,sr,b,round(w*dpi/25.4),round(h*dpi/25.4)
def tiles(b,W,H,limit=1024):
    x0,y0,x1,y1=b
    for top in range(0,H,limit):
        for left in range(0,W,limit):
            right,bottom=min(left+limit,W),min(top+limit,H)
            yield (left,top,right,bottom),(x0+(x1-x0)*left/W,y1-(y1-y0)*bottom/H,x0+(x1-x0)*right/W,y1-(y1-y0)*top/H)
class ProviderUnavailable(RuntimeError):
    """The provider failed before returning a verifiable map."""


class ProviderTransportError(ProviderUnavailable):
    """Retrying a smaller preview cannot resolve a transport failure."""


def _provider_get(url):
    req=urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0','Referer':'https://www.geoportal.lt/'})
    for attempt in range(2):
        check_render_cancelled()
        try:
            with urllib.request.urlopen(req,timeout=60) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            error.close()
            if error.code not in (408, 500, 502, 503, 504) or (error.headers or {}).get('Retry-After'):
                raise
            if attempt: raise
        except (urllib.error.URLError, ConnectionError, TimeoutError, http.client.IncompleteRead):
            if attempt: raise
        logging.getLogger('uvicorn.error').warning('Geoportal request interrupted, retrying once')
        event = render_cancelled.get()
        if event is not None:
            event.wait(.5)
        else:
            time.sleep(.5)


def fetch(service,sr,b,size):
    try:
        return _fetch_verified(service,sr,b,size)
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, RuntimeError) as error:
        logging.getLogger('uvicorn.error').warning('Provider export failed: %s (%s)', SERVICES[service], type(error).__name__)
        failure = ProviderTransportError if isinstance(error,(OSError,http.client.HTTPException)) else ProviderUnavailable
        raise failure(f'{SERVICES[service]} could not supply a verified map. Retry or choose another source.') from error


def _fetch_verified(service,sr,b,size):
    q=dict(bbox=','.join(map(str,b)),bboxSR=sr,imageSR=sr,size=','.join(map(str,size)),format='png32',transparent='false',f='json')
    if service == 'aerial':
        q['layers'] = 'show:6'  # Imagery only; acquisition-date layers are metadata.
    j=json.loads(_provider_get(BASE+SERVICES[service]+'/MapServer/export?'+urllib.parse.urlencode(q)))
    if 'error' in j:raise RuntimeError(j['error'])
    ext=j['extent']; actual=[ext[k] for k in ('xmin','ymin','xmax','ymax')]
    if not all(math.isfinite(value) for value in actual):
        raise ValueError('Invalid export extent')
    if (j.get('width',size[0]),j.get('height',size[1])) != size:
        raise ValueError('Unexpected metadata dimensions')
    # ArcGIS may adjust extent for pixel aspect ratio; reject material shifts.
    tolerance=max((b[2]-b[0])/size[0],(b[3]-b[1])/size[1])*0.6
    if max(abs(a-c) for a,c in zip(actual,b))>tolerance:raise RuntimeError('Unexpected export extent')
    # Geoportal returns HTTP temporary URLs which may not exist over HTTPS.
    # Request the same export directly over HTTPS instead of following them.
    q['f']='image'
    im=Image.open(io.BytesIO(_provider_get(BASE+SERVICES[service]+'/MapServer/export?'+urllib.parse.urlencode(q)))).convert('RGB')
    if im.size!=size:raise RuntimeError('Unexpected image dimensions')
    return im
# Bound concurrent provider exports across simultaneous map requests.
remote_tile_slots = BoundedSemaphore(2)

def mosaic(g,service,loader=fetch):
    *_,sr,b,W,H=g; out=Image.new('RGB',(W,H))
    def load(tile):
        (l,t,r,d),extent=tile
        check_render_cancelled()
        with remote_tile_slots:
            check_render_cancelled()
            image=loader(service,sr,extent,(r-l,d-t))
        return (l,t),image
    iterator=iter(tiles(b,W,H,limit=2048))
    with ThreadPoolExecutor(max_workers=2,thread_name_prefix='remote-tile') as pool:
        pending=[]
        try:
            for tile in iterator:
                check_render_cancelled()
                pending.append(pool.submit(copy_context().run,load,tile))
                if len(pending)==2:
                    position,image=pending.pop(0).result()
                    out.paste(image,position)
            for future in pending:
                check_render_cancelled()
                position,image=future.result()
                out.paste(image,position)
        finally:
            for future in pending: future.cancel()
    check_coverage(out,service)
    return out


def check_coverage(image, service):
    if all(low == high for low, high in image.getextrema()):
        suggestion = 'Try ORT10LT.' if service == 'aerial2' else 'Move the map or choose another source.'
        raise RemoteCoverageError(f'{SERVICES[service]} returned a blank map for this area. {suggestion}')

def draw_square_table(c, page_height, zone, bounds):
    rows = squares_on_sheet(zone, bounds)
    cell_width = 28*mm if any(len(cell)>1 for row in rows for cell in row) else 15*mm
    row_height = 2.45*mm
    left, top = 36*mm, (page_height-0.8)*mm
    c.saveState()
    c.setFont('Helvetica', 5.5)
    c.setLineWidth(.3)
    c.drawString(10*mm, top-1.78*mm, '100 km MGRS squares')
    for index, row in enumerate(rows):
        bottom = top-(index+1)*row_height
        for column, codes in enumerate(row):
            x = left+column*cell_width
            c.rect(x,bottom,cell_width,row_height,fill=0,stroke=1)
            c.drawCentredString(x+cell_width/2,bottom+.62*mm,' / '.join(codes))
    c.restoreState()


def draw_attribution(c, credit, top, map_width, has_image, qr=False):
    """Wrap credits to stay clear of both the north diagram and scale ruler."""
    words = credit.split()
    for size, spacing in ((7, 2.65), (6.5, 2.4), (6, 2.2)):
        lines = []
        remaining = words.copy()
        baseline = top
        while remaining and baseline >= 2.4:
            reserved = (102 if baseline <= 6.5 else 77 if has_image else 0) + (16 if qr else 0)
            width = (map_width - reserved) * mm
            line = remaining.pop(0)
            while remaining and c.stringWidth(line + ' ' + remaining[0], 'Helvetica', size) <= width:
                line += ' ' + remaining.pop(0)
            lines.append((baseline, line))
            baseline -= spacing
        if not remaining:
            break

    c.setFont('Helvetica', size)
    for baseline, line in lines:
        c.drawString(10*mm, baseline*mm, line)
    if remaining:
        # Keep the complete attribution accessible on sheets with unusually long credits.
        c.setSubject(credit)
        c.drawString(10*mm, 1.5*mm, 'Additional source credits in PDF document properties.')


def draw_gps_qr(c, g):
    pw, ph, w, h, epsg, bounds, *_ = g
    ppm = 300 / 25.4
    reference = {'version': 1, 'epsg': epsg, 'bounds': bounds,
                 'frame': [10*ppm, 10*ppm, w*ppm, h*ppm]}
    payload = encode_compact_payload(reference, math.ceil(pw*ppm), math.ceil(ph*ppm))
    size = 16*mm
    widget = QrCodeWidget(payload, barLevel='H', barBorder=4, barWidth=size, barHeight=size)
    drawing = Drawing(size, size)
    drawing.add(widget)
    c.saveState()
    c.setFillColor(white)
    c.rect((pw-17)*mm, mm, size, size, fill=1, stroke=0)
    renderPDF.draw(drawing, c, (pw-17)*mm, mm)
    c.restoreState()


def pdf(path,g,scale,lat,lon,service,image=None,attribution=None,grid=True,source_year=None):
    pw,ph,w,h,sr,b,W,H=g; x0,y0,x1,y1=b
    c=canvas.Canvas(str(path),pagesize=(pw*mm,ph*mm)); X=lambda e:(10+(e-x0)*1000/scale)*mm; Y=lambda n:(20+(n-y0)*1000/scale)*mm
    if image:c.drawImage(ImageReader(image),10*mm,20*mm,w*mm,h*mm)
    else:
        c.setFillColor(Color(.94,.95,.94));c.rect(10*mm,20*mm,w*mm,h*mm,fill=1,stroke=0)
        c.setFillColor(black);c.setFont('Helvetica-Bold',15);c.drawCentredString(pw*mm/2,ph*mm/2,'CALIBRATION ONLY - NO MAP DATA')
    c.setStrokeColor(Color(.15,.25,.35));c.setLineWidth(.5);c.setFont('Helvetica',6);c.setFillColor(black)
    dual = grid and zone_grid.crosses(sr-32600,b)
    if grid:
        c.setStrokeAlpha(.76)
        if service in AERIAL_BASES:
            c.setStrokeAlpha(.95)
            c.setStrokeColor(Color(1,.93,.55))
            c.setLineWidth(.7)
        if dual:
            zone_grid.draw_pdf(c,sr-32600,b,X,Y)
        else:
            for e in range(math.ceil(x0/1000)*1000,math.floor(x1/1000)*1000+1,1000):
                label=f'{e//1000%100:02d}'
                c.line(X(e),Y(y0),X(e),Y(y1))
                c.drawCentredString(X(e),Y(y1)+3,label)
                c.drawCentredString(X(e),Y(y0)-2.4*mm,label)
            for n in range(math.ceil(y0/1000)*1000,math.floor(y1/1000)*1000+1,1000):
                label=f'{n//1000%100:02d}'
                c.line(X(x0),Y(n),X(x1),Y(n))
                c.drawRightString(X(x0)-3,Y(n)-2,label)
                c.drawString(X(x1)+3,Y(n)-2,label)
    c.setStrokeAlpha(1)
    if grid and image and not dual:
        draw_square_table(c,ph,sr-32600,b)
    footer_top=15.4 if grid else 17.5
    if image:draw_north_reference(c,(pw-26)*mm,(6 if grid else 7)*mm,lat,lon,sr)
    c.setStrokeColor(Color(.15,.25,.35));c.setLineWidth(.5)
    c.rect(10*mm,20*mm,w*mm,h*mm,fill=0,stroke=1);c.setFont('Helvetica',8)
    year=source_year or map_source_year(service)
    edition=f' | Map year {year}' if image and year else ''
    footer_width=(w-93 if image else w)*mm
    centre_mgrs=format_centre(lat,lon)
    orientation = '' if image else ' | Grid north up'
    details=f'1:{scale:,} | EPSG:{sr} | Centre MGRS: {centre_mgrs}{orientation}{edition}'
    lines=simpleSplit(details,'Helvetica',8,footer_width)
    for i,line in enumerate(lines):
        c.drawString(10*mm,(footer_top-i*2.7)*mm,line)
    credit=(attribution or REMOTE_CREDITS.get(service,'Map imagery')) if image else 'No geographic imagery.'
    credit_text='Print actual size (100%). '+credit
    credit_top=footer_top-len(lines)*2.7
    draw_attribution(c, credit_text, credit_top, w, bool(image), qr=bool(image))
    right = pw-26 if image else pw-10
    c.line((right-100)*mm,4*mm,right*mm,4*mm);c.drawRightString(right*mm,5*mm,'100 mm')
    if image:draw_gps_qr(c,g)
    c.save()
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--lat',type=float,default=54.6872);p.add_argument('--lon',type=float,default=25.2797);p.add_argument('--paper',choices=['A4','A3'],default='A4');p.add_argument('--landscape',action='store_true');p.add_argument('--scale',type=int,choices=[10000,25000,50000],default=25000);p.add_argument('--layer',choices=SERVICES,default='topo');p.add_argument('--calibration',action='store_true');p.add_argument('--output',default='map.pdf');a=p.parse_args();g=geometry(a.lat,a.lon,a.paper,a.landscape,a.scale);pdf(a.output,g,a.scale,a.lat,a.lon,a.layer,None if a.calibration else mosaic(g,a.layer))
