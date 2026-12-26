"""Load official World Magnetic Model coefficients outside the render path."""
import io
import math
import re
import tempfile
from threading import Lock
from pathlib import Path, PurePosixPath
from urllib.parse import urljoin, urlsplit
from urllib.request import urlopen
from zipfile import ZipFile

from pygeomag import GeoMag

NOAA = 'https://www.ncei.noaa.gov/products/world-magnetic-model/wmm-coefficients'
NOAA_HOST = 'www.ncei.noaa.gov'
MAX_DOWNLOAD = 1024 * 1024
MAX_COEFFICIENTS = 32 * 1024
MODEL_LINK = re.compile(r'''href=["']([^"']*/WMM\d{4}COF\.zip)["']''', re.IGNORECASE)

bundled_model = GeoMag()
bundled_model.life_span  # Load coefficients before concurrent rendering.
downloaded_model = None
calculation_lock = Lock()


def read_noaa(url):
    with urlopen(url, timeout=10) as response:
        location = urlsplit(response.geturl())
        if location.scheme != 'https' or location.hostname != NOAA_HOST:
            raise ValueError('Unexpected NOAA download location')
        data = response.read(MAX_DOWNLOAD + 1)
    if len(data) > MAX_DOWNLOAD:
        raise ValueError('NOAA download exceeds size limit')
    return data


def refresh_magnetic_model():
    """Fetch and validate NOAA's published standard WMM coefficient archive."""
    global downloaded_model
    page = read_noaa(NOAA).decode('utf-8')
    match = MODEL_LINK.search(page)
    if not match:
        raise ValueError('Standard WMM archive link missing from NOAA page')
    url = urljoin(NOAA, match.group(1))
    location = urlsplit(url)
    if location.scheme != 'https' or location.hostname != NOAA_HOST:
        raise ValueError('Unexpected WMM archive host')

    with ZipFile(io.BytesIO(read_noaa(url))) as archive:
        entry = next((entry for entry in archive.infolist()
                      if PurePosixPath(entry.filename).name.upper() == 'WMM.COF'), None)
        if entry is None or entry.file_size > MAX_COEFFICIENTS:
            raise ValueError('WMM coefficient file missing or too large')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'WMM.COF'
            path.write_bytes(archive.read(entry))
            candidate = GeoMag(coefficients_file=str(path))
            epoch, end = candidate.life_span
            if (candidate.model != f'WMM-{int(epoch)}' or end - epoch != 5
                    or epoch < bundled_model.life_span[0]
                    or (downloaded_model and epoch < downloaded_model.life_span[0])):
                raise ValueError('Unexpected WMM model or epoch')
            if not math.isfinite(candidate.calculate(54.6872, 25.2797, 0, epoch).d):
                raise ValueError('WMM coefficients failed validation')
    downloaded_model = candidate
    return candidate.model


def model_for_year(year):
    for model in (downloaded_model, bundled_model):
        if model is not None:
            start, end = model.life_span
            if start <= year < end:
                return model
    return None


def declination_for(lat, lon, year):
    model = model_for_year(year)
    if model is None:
        return None, None
    # GeoMag reuses a working matrix between calculations.
    with calculation_lock:
        return model.calculate(lat, lon, 0, year).d, model.model
