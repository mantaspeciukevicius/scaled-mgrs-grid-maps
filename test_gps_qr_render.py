import io
import pytest
import pymupdf
from PIL import Image
from render import geometry, pdf
from gps_qr import decode_payload
from api import georeference_png

@pytest.mark.parametrize('paper', ['A4','A3'])
@pytest.mark.parametrize('landscape', [False, True])
@pytest.mark.parametrize('lon', [21.1,25.28])
def test_rendered_qr(tmp_path, paper, landscape, lon):
    zxing = pytest.importorskip('zxingcpp')
    g = geometry(54.9,lon,paper,landscape,25000)
    path=tmp_path/'map.pdf'
    pdf(path,g,25000,54.9,lon,'topo',Image.new('RGB',(64,64),'#b6a69a'))
    with pymupdf.open(path) as doc:
        raw=doc[0].get_pixmap(dpi=300).tobytes('png')
    image=Image.open(io.BytesIO(georeference_png(raw,g)))
    import json
    original=json.loads(image.info['MGRS-Map'])
    width,height=image.size
    crop=image.crop((int(width*.90),int(height*.90),width,height))
    code=zxing.read_barcode(crop)
    assert code is not None
    assert len(code.text)==26 and code.text.isdigit()
    recovered=decode_payload(code.text,width,height)
    assert recovered['epsg']==original['epsg']
    assert recovered['bounds']==pytest.approx(original['bounds'],abs=.5)
    assert recovered['frame']==pytest.approx(original['frame'],abs=.5)
    compressed=io.BytesIO()
    crop.save(compressed,format='JPEG',quality=65)
    assert zxing.read_barcode(Image.open(compressed)).text==code.text
