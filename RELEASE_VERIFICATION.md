# Release verification

The 2026-12-26 checks exercised revision `4f78d82` on the LarkBox Intel N100.
The running container had a two-CPU quota and a 3 GiB memory limit.

## Reproduce the checks

```bash
python -m pip install -r requirements-test.txt
python -m pytest -q -rs
python smoke_http.py
python verify_release.py --container map-print-studio-maps-1
```

Omit `--container` when testing a remote service or an installation without
Docker. Add `--sample` to check one TOP50LKS paper and scale combination at
each of the two test locations. Use `--resume` after an interrupted run to
keep completed checks. Run the render checks sequentially on an idle
service because the print renderer accepts one active job. Results and
generated PDFs are written to the local, Git-ignored `validation/release/`
directory.

## Public and browser checks

The Mantas Dev homepage returned HTTP 200 and contained the generator link.
The generator's public share image returned HTTP 200 with a JPEG. The public
generator returned a Cloudflare Managed Challenge to both the automated HTTP
client and headless Chromium. The end-to-end rendering checks therefore ran
against the deployed LarkBox origin. Chromium loaded that origin and showed
the preloaded navigation canvas and the topographic source.

## Automated checks

The Python suite passed 45 tests and 259 subtests. The PROJ CLI test was
skipped because the CLI was absent. The independent GEOTRANS MGRS comparisons
ran. Dependency consistency passed with `pip check` inside the deployment
image.

## Navigation benchmark

| Vilnius navigation, six JPEG tiles | Wall time |
| --- | ---: |
| First batch | 9.84 s |
| Median of three repeat batches | 11 ms |

The benchmark uses six concurrent HTTP requests to the local origin in each
batch. It measures the server and local transfer time. Browser painting and
internet latency are outside that measurement. The first uncached area can
still take several seconds. The browser has a preloaded Vilnius view while
new tiles load.

## Source coverage

All seven configured source choices returned a PNG at the Vilnius test point.
Six returned a PNG at the Labanoras test point. ORT2LT returned a uniform image
there and the app responded with HTTP 422 and suggested ORT10LT. These checks
use a 320-pixel viewport at each point. They test availability at those
locations, with nationwide coverage outside the scope of the probes.

## Rendering benchmark

| Render through the live origin | Wall time |
| --- | ---: |
| TOP50LKS A4 PDF, eight sheets | 10.93–23.85 s |
| TOP50LKS A3 PDF, eight sheets | 19.99–48.40 s |
| Vilnius OpenStreetMap A4 preview and PDF | 21.17 s / 22.44 s |
| Labanoras OpenStreetMap A4 with contours, preview and PDF | 1.69 s / 4.38 s |

The highest reported container memory peak was 608.4 MiB during the
Labanoras contour PDF. This is the cgroup high-water mark since the container
started and includes any other work done by that container. Geoportal
request time contributes to the wall times, which vary with provider response.
The Labanoras and Vilnius local render timings use different areas and overlays.

## Print checks

All sixteen TOP50LKS sheets passed across Vilnius and Labanoras. Each
location was tested in both paper sizes, orientations and printing scales.
Digital checks verified page size, vector grid spacing of 40 mm or 20 mm,
the 100 mm calibration ruler, centre MGRS, source credit and declination date.
Both OpenStreetMap PDF samples passed these checks as well. The Vilnius and
Labanoras TOP50LKS A4 landscape proofs were visually inspected.

All 14 HTTP smoke checks passed on the live origin after the benchmark. The
full mobile Chromium workflow had also passed before the magnetic model
update on the same frontend build, including preview, touch movement,
zoom during export and both download formats.

Physical printer measurements and an interactive public browser session
past Cloudflare remain unverified.
