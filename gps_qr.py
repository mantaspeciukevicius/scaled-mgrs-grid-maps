"""M1 compact GPS QR payload. No rendering or runtime dependencies."""
import math
import re

SCALE = 10000

def decode_payload(payload, width, height):
    if not isinstance(payload, str) or len(payload) >= 60 or not re.fullmatch(r'M1,(34|35)(,[0-9]{1,7}){8}', payload):
        raise ValueError('Invalid M1 payload')
    zone, west, south, east, north, left, top, right, bottom = map(int, payload.split(',')[1:])
    if not (0 < width <= 6000 and 0 < height <= 6000 and width * height <= 30_000_000
            and 100000 <= west < east <= 900000
            and 5700000 <= south < north <= 6500000
            and 0 <= left < right <= SCALE and 0 <= top < bottom <= SCALE):
        raise ValueError('Invalid M1 bounds')
    return {'version': 1, 'epsg': 32600 + zone,
            'bounds': [west, south, east, north],
            'frame': [left * width / SCALE, top * height / SCALE,
                      (right-left) * width / SCALE, (bottom-top) * height / SCALE]}

def encode_payload(reference, width, height):
    if reference['version'] != 1 or reference['epsg'] not in (32634, 32635):
        raise ValueError('Unsupported reference')
    x, y, w, h = reference['frame']
    if not (width > 0 and height > 0 and 0 <= x < x+w <= width and 0 <= y < y+h <= height):
        raise ValueError('Invalid frame')
    values = [*reference['bounds'], x, y, w, h]
    if not all(math.isfinite(v) for v in values):
        raise ValueError('Nonfinite reference')
    payload = ','.join(map(str, ['M1', reference['epsg']-32600,
        *map(round, reference['bounds']), round(x/width*SCALE), round(y/height*SCALE),
        round((x+w)/width*SCALE), round((y+h)/height*SCALE)]))
    decode_payload(payload, width, height)
    return payload
