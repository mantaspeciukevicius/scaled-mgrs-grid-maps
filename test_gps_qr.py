import pytest
from gps_qr import encode_payload, decode_payload

@pytest.mark.parametrize('zone', [34, 35])
@pytest.mark.parametrize('size', [(2480,3508),(3508,2480)])
def test_roundtrip(zone, size):
    width,height=size
    ref={'version':1,'epsg':32600+zone,'bounds':[580000.2,6060000.4,585000.1,6065000.3],
         'frame':[118.11,118.11,width-236.22,height-354.33]}
    payload=encode_payload(ref,width,height)
    assert len(payload)<60
    result=decode_payload(payload,width,height)
    assert result['epsg']==ref['epsg']
    assert result['bounds']==pytest.approx(ref['bounds'],abs=.5)
    assert result['frame']==pytest.approx(ref['frame'],abs=.4)
    resized=decode_payload(payload,width/2,height/2)
    assert resized['frame']==pytest.approx([v/2 for v in result['frame']])

@pytest.mark.parametrize('payload', ['M2,35,580000,6060000,585000,6065000,400,300,9600,9200',
    'M1,36,580000,6060000,585000,6065000,400,300,9600,9200',
    'M1,35,585000,6060000,580000,6065000,400,300,9600,9200',
    'M1,35,580000,6060000,585000,6065000,9600,300,400,9200',
    'M1,35,580000,6060000,585000,6065000,400,300,10001,9200',''])
def test_invalid(payload):
    with pytest.raises(ValueError):
        decode_payload(payload,2480,3508)
