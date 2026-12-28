from datetime import date
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pymupdf
from PIL import Image

import magnetic_model
from north_reference import north_angles
from render import geometry, pdf


def test_declination_depends_on_date_and_expires():
    args = (54.6872, 25.2797, 32635)
    early = north_angles(*args, date(2025, 1, 1))
    late = north_angles(*args, date(2029, 12, 31))
    assert early[0] == late[0]
    assert early[2] == late[2] == 'WMM-2025'
    assert early[1] != late[1]
    assert north_angles(*args, date(2030, 1, 1))[1:] == (None, None)


def test_refresh_validates_and_loads_coefficients(monkeypatch):
    from pygeomag import GeoMag

    archive = BytesIO()
    bundled = Path(__import__('pygeomag').__file__).parent / 'wmm' / 'WMM_2025.COF'
    with ZipFile(archive, 'w') as package:
        package.writestr('data/WMM.COF', bundled.read_bytes())
    monkeypatch.setattr(magnetic_model, 'downloaded_model', None)

    def fake_read(url):
        if url == magnetic_model.NOAA:
            return b'<a href="/files/WMM2025COF.zip">Coefficients</a>'
        assert url == 'https://www.ncei.noaa.gov/files/WMM2025COF.zip'
        return archive.getvalue()

    monkeypatch.setattr(magnetic_model, 'read_noaa', fake_read)
    assert magnetic_model.refresh_magnetic_model() == 'WMM-2025'
    expected = GeoMag().calculate(54.6872, 25.2797, 0, 2027).d
    assert magnetic_model.model_for_year(2027).calculate(54.6872, 25.2797, 0, 2027).d == expected


def test_pdf_shows_declination_date_and_model(monkeypatch, tmp_path):
    class FixedDate(date):
        @classmethod
        def today(cls):
            return cls(2027, 4, 5)

    monkeypatch.setattr('north_reference.date', FixedDate)
    path = tmp_path / 'map.pdf'
    g = geometry(54.6872, 25.2797, 'A4', True, 50000)
    pdf(path, g, 50000, 54.6872, 25.2797, 'topo', Image.new('RGB', (32, 32)))
    with pymupdf.open(path) as document:
        assert 'Decl. date 2027-04-05 | WMM-2025' in document[0].get_text()


def test_refresh_loop_retries_then_returns_to_daily_schedule(monkeypatch):
    import asyncio
    import api

    delays = []
    outcomes = iter((OSError("temporary DNS failure"), OSError("still offline"), "WMM-2025"))

    async def refresh_in_thread(_):
        result = next(outcomes)
        if isinstance(result, Exception):
            raise result
        return result

    class Finished(Exception):
        pass

    async def sleep(delay):
        delays.append(delay)
        if len(delays) == 3:
            raise Finished

    monkeypatch.setattr(api.asyncio, "to_thread", refresh_in_thread)
    monkeypatch.setattr(api.asyncio, "sleep", sleep)
    try:
        asyncio.run(api.refresh_magnetic_models())
    except Finished:
        pass
    assert delays == [30, 120, 86400]


def test_declination_matches_noaa_wmm2025_reference():
    # NOAA WMM2025testvalues.pdf, main field at zero ellipsoidal height.
    from magnetic_model import declination_for

    for year, lat, lon, expected in (
        (2025.0, 80, 0, 1.28),
        (2025.0, 0, 120, -0.16),
        (2025.0, -80, -120, 68.78),
        (2027.5, 80, 0, 2.59),
        (2027.5, 0, 120, -0.24),
        (2027.5, -80, -120, 68.49),
    ):
        actual, model = declination_for(lat, lon, year)
        assert model == "WMM-2025"
        assert abs(actual - expected) <= 0.005
