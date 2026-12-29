from pathlib import Path
import math
import sys
from pmtiles.reader import MmapSource,Reader

sites={
    'Vilnius':(54.6872,25.2797),'Kaunas':(54.8985,23.9036),'Klaipėda':(55.7033,21.1443),
    'Šiauliai':(55.9349,23.3137),'Panevėžys':(55.7348,24.3575),'Labanoras':(55.265,25.775),
    'Nida':(55.3086,21.0062),'Druskininkai':(54.015,23.987),'Visaginas':(55.598,26.438),
}
with Path(sys.argv[1]).open('rb') as file:
    reader=Reader(MmapSource(file))
    header=reader.header()
    assert header['min_zoom']==8 and header['max_zoom']==15
    names={l['id'] for l in reader.metadata()['vector_layers']}
    assert {'land','water','streams','roads','buildings','places','rail'}<=names
    for name,(lat,lon) in sites.items():
        sizes=[]
        for z in (9,12,15):
            n=2**z
            x=int((lon+180)/360*n)
            y=int((1-math.asinh(math.tan(math.radians(lat)))/math.pi)/2*n)
            tile=reader.get(z,x,y)
            assert tile,(name,z)
            sizes.append(len(tile))
        print(name,sizes)
    print('Tiles:',header['addressed_tiles_count'])
