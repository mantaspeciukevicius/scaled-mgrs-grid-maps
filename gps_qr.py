"""M1 compact GPS QR payload. No rendering or runtime dependencies."""
import math
import re

SCALE = 10000
PAPERS = [(210,297),(297,210),(297,420),(420,297)]

def paper_frame(index):
    pw, ph = PAPERS[index]
    ppm = 300 / 25.4
    width, height = math.ceil(pw*ppm), math.ceil(ph*ppm)
    return [round(10*ppm/width*SCALE), round(10*ppm/height*SCALE),
            round((pw-10)*ppm/width*SCALE), round((ph-20)*ppm/height*SCALE)]

def encode_compact_payload(reference, width, height):
    legacy = encode_payload(reference, width, height)
    zone, west, south, east, north, *frame = map(int, legacy.split(',')[1:])
    index = next((i for i in range(4) if paper_frame(i)==frame), None)
    if index is None:
        return legacy
    return '2' + str(index*2+zone-34) + ''.join(f'{v:06d}' for v in (west,south-5700000,east,north-5700000))


def decode_payload(payload, width, height):
    if isinstance(payload, str) and re.fullmatch(r'2[0-7][0-9]{24}', payload):
        code = int(payload[1])
        west, south, east, north = [int(payload[i:i+6]) for i in range(2,26,6)]
        payload = ','.join(map(str, ['M1',34+code%2,west,south+5700000,east,north+5700000,*paper_frame(code//2)]))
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
