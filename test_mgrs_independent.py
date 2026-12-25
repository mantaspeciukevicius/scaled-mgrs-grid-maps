"""Cross-check against the mgrs package's compiled GEOTRANS-based implementation."""
import unittest

from mgrs_lt import decode, encode, transform

try:
    import mgrs
except ImportError:
    mgrs = None


@unittest.skipUnless(mgrs, 'Optional mgrs reference package unavailable')
class IndependentMGRS(unittest.TestCase):
    def test_grid_refs_and_cell_centres(self):
        reference = mgrs.MGRS()
        for lat in (53.9, 54.6872, 55.7, 55.999999, 56, 56.000001, 56.4):
            for lon in (21.14, 23.999999, 24, 24.000001, 25.2797, 26.5):
                for precision in range(6):
                    with self.subTest(lat=lat, lon=lon, precision=precision):
                        expected = reference.toMGRS(lat, lon, MGRSPrecision=precision)
                        self.assertEqual(encode(lat, lon, precision), expected)
                        cell = decode(expected)
                        ref_lat, ref_lon = reference.toLatLon(expected)
                        x, y = transform(cell['zone']).transform(ref_lon, ref_lat)
                        # GEOTRANS versions may return the southwest corner or centre.
                        offset = x - cell['easting']
                        self.assertLess(min(abs(offset), abs(offset-cell['cell_m']/2)), .01)
                        self.assertAlmostEqual(y - cell['northing'], offset, delta=.01)
