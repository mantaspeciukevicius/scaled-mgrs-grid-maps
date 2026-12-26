"""MGRS conversion restricted to Lithuania's UTM zones and latitude bands."""
import re
from math import ceil, floor
from functools import lru_cache
from pyproj import Transformer
COLS=('ABCDEFGH','JKLMNPQR','STUVWXYZ')
ROWS='ABCDEFGHJKLMNPQRSTUV'
@lru_cache(None)
def transform(zone, inverse=False):
    a,b=4326,32600+zone
    return Transformer.from_crs(b if inverse else a,a if inverse else b,always_xy=True)
def zone_for_lon(lon):
    if 18<=lon<24:return 34
    if 24<=lon<30:return 35
    raise ValueError("Outside supported longitude range")
def band(lat):
    if 48<=lat<56:return 'U'
    if 56<=lat<64:return 'V'
    raise ValueError('Outside supported latitude bands')
def encode(lat,lon,precision=5):
    if not 0<=precision<=5 or not isinstance(precision,int):raise ValueError('Precision must be 0..5')
    zone=zone_for_lon(lon)
    if zone not in (34,35) or not 53<=lat<=57:raise ValueError('Outside supported Lithuanian region')
    e,n=transform(zone).transform(lon,lat)
    col=COLS[(zone-1)%3][floor(e/100000)-1]; row=ROWS[(floor(n/100000)+(5 if zone%2==0 else 0))%20]
    d=10**(5-precision)
    suffix='' if not precision else f'{floor(e%100000/d):0{precision}d}{floor(n%100000/d):0{precision}d}'
    return f'{zone}{band(lat)}{col}{row}{suffix}'
def squares_on_sheet(zone, bounds):
    """Return rows north to south, with every latitude-band code in each square."""
    west, south, east, north = bounds
    size = 100_000
    inverse = transform(zone, True)
    columns = range(floor(west / size), ceil(east / size))
    rows = []
    for row in reversed(range(floor(south / size), ceil(north / size))):
        bottom, top = max(south, row*size), min(north, (row+1)*size)
        cells = []
        for column in columns:
            left, right = max(west, column*size), min(east, (column+1)*size)
            # Within a UTM zone, latitude along a fixed northing is monotonic
            # on either side of the central meridian.
            samples = (left, min(right, max(left, 500_000)), right)
            low = min(inverse.transform(x, bottom)[1] for x in samples)
            high = max(inverse.transform(x, top)[1] for x in samples)
            letters = COLS[(zone-1)%3][column-1] + ROWS[(row+(5 if zone%2==0 else 0))%20]
            bands = (['V'] if high>56 else []) + (['U'] if low<56 else [])
            cells.append(tuple(f'{zone}{letter}{letters}' for letter in bands))
        rows.append(cells)
    return rows


def format_centre(lat, lon):
    reference = encode(lat, lon, precision=4)
    return f'{reference[:3]} {reference[3:5]} {reference[5:9]} {reference[9:]}'


def decode(ref):
    """Return cell center, southwest UTM corner and cell size; boundary cells may straddle bands."""
    m=re.fullmatch(r'(34|35)([UV])([A-HJ-NP-Z])([A-HJ-NP-V])(\d{0,10})', ''.join(ref.upper().split()))
    if not m:raise ValueError('Invalid or unsupported MGRS')
    z,b,c,r,d=m.groups(); z=int(z); cols=COLS[(z-1)%3]
    if c not in cols or len(d)%2:raise ValueError('Invalid column or precision')
    p=len(d)//2; size=10**(5-p)
    e=(cols.index(c)+1)*100000+int(d[:p] or '0')*size
    n=((ROWS.index(r)-(5 if z%2==0 else 0))%20)*100000+int(d[p:] or '0')*size
    for k in range(5):
        y=n+k*2000000
        corners=[transform(z,True).transform(x,yy) for x in (e,e+size) for yy in (y,y+size)]
        lats=[v[1] for v in corners]; lons=[v[0] for v in corners]
        low=48 if b=='U' else 56; west=(z-1)*6-180
        if max(lats)>=max(low,53) and min(lats)<min(low+8,57) and max(lons)>=west and min(lons)<west+6:
            lon,lat=transform(z,True).transform(e+size/2,y+size/2)
            return dict(lat=lat,lon=lon,zone=z,easting=e,northing=y,cell_m=size)
    raise ValueError('Cell outside supported region')
