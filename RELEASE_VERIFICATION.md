# Release verification
See the [off-centre junction and grid checks](checks/junctions/README.md) for the 2026-12-28 PDF measurements.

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

## Ten-user queue test

Run this against an idle, disposable container with the local Lithuanian OSM
layers configured. It fills the print queue, so keep it off the public instance.
The example uses this project's LarkBox paths and the deployed image.

```bash
docker compose build maps
docker run -d --rm --name mgrs-ten-check -p 127.0.0.1:18769:8000 \
  --cpus=2 --memory=3g --pids-limit=128 --read-only --cap-drop ALL \
  --security-opt no-new-privileges --tmpfs /tmp:size=512m,mode=1777 \
  --tmpfs /var/log/map-studio:size=10m,uid=10001,gid=10001 \
  --mount type=bind,src=/srv/storage/map-data,dst=/data,readonly \
  --mount type=bind,src="$PWD/data/pilot/config.container-grpk.json",dst=/config/config.json,readonly \
  --mount type=volume,dst=/var/lib/map-exports \
  -e MAP_EXPORT_DIR=/var/lib/map-exports -e MAP_CONFIG=/config/config.json \
  -e MAP_ERROR_LOG_DIR=/var/log/map-studio -e MAP_STARTUP_IMAGE=/data/pilot/startup-osm.jpg \
  map-print-studio-maps:latest
curl --retry 10 --retry-connrefused --retry-delay 1 -fsS http://127.0.0.1:18769/health
python verify_concurrency.py
docker stop mgrs-ten-check
```

Ten independent HTTP clients submit previews together, then submit exports
together. Each retries its own submission with the same key. The test probes
the queue limit, tracks positions, and requests six navigation tiles during
the preview round. After all exports finish, ten clients retrieve their
files concurrently. Validation checks centre references, scale, grid spacing,
page size, calibration ruler, source attribution and pixel equality between
each PNG and its PDF rendered at 300 DPI. Timing includes polling delays.

### LarkBox results, 2026-12-28

With two CPUs and 3 GiB, the ten-client run took 125.8 seconds and used
122.4 CPU seconds. Peak container memory reached 1,120.4 MiB. All 120 health
requests succeeded, with a maximum response time of 1.21 seconds.

| Local OpenStreetMap round | First ready | Last ready |
| --- | ---: | ---: |
| 10 previews | 11.21 s | 65.19 s |
| 10 export pairs | 8.09 s | 55.49 s |

Both rounds rejected the eleventh job with HTTP 429. All ten PDF and PNG
pairs passed validation. Six navigation tiles took 9.65 seconds cold and
51 ms for the median repeat batch. These timings cover direct HTTP on the
host with a mixture of A4 and A3 sheets in both zones. Remote providers,
Cloudflare, mobile network latency and physical printers remain unmeasured
by this benchmark.


## Generation recovery checks, 28 December 2026

- A geometry sweep covered 800 near-corner crossings at 24°E, including both paper sizes, orientations and scales.
- At 56°N, 24°E a live TOP50LKS preview and PDF succeeded with 34U, 34V, 35U and 35V references. A local OSM sheet at 56°N, 23.315°E showed both latitude bands.
- Local GRPK at Klaipėda and TOP50LKS at 54.85545, 23.94803 generated previews.
- At Labanoras, ORT2LT returned a blank map. Mobile Chromium switched to local OpenStreetMap through the recovery button, displayed the preview and enabled export.
- Simulated disconnects and provider limits are covered by `node --test test_polling.mjs` and `python -m pytest test_provider_recovery.py`.

## GPS viewer release — 2027-01-02

Candidate 509d9fd: 115 tests passed, 1 skipped, 259 subtests passed;
one existing Starlette deprecation warning. Chromium checks covered generated
map transfer, direct upload, invalid input, viewport and tracking restoration,
portrait/landscape layout, offline import and pending-map recovery.
Samsung A55 / Brave: saved map, layout, exact viewport, offline reload,
live GPS acquisition and reacquisition after offline reload passed.
Offline network emulation was removed after testing.

### Final production acceptance — stage 1/8 (2027-01-02)

PASS: Samsung A55 Brave loaded both public URLs through Cloudflare after initial verification. Generator v0.17.0; GPS viewer Available offline. Both local endpoints HTTP 200; health ok. Scripted public curl HTTP 403, TLS verification successful. No security settings changed. Stage 2 pending.

### Final production acceptance — stage 2/8 (2027-01-02)

PASS: public generator in Samsung A55 Brave generated a real preview and
print-quality export, transferred the PNG to GPS viewer, displayed the
thumbnail and choice, retained the choice on simulated file-picker cancel,
and activated/saved the generated map. A valid alternative PNG supplied
through browser file-input automation loaded; a PNG without map coordinates
was rejected; reload restored the saved map. All these assertions passed.
Native Android file-picker selection remains a physical stage 3 check;
CDP path-based upload failed with a file permission error, while supplying
actual PNG bytes through the file input passed. No application changes.

### Final production acceptance — stage 3/8 (2027-01-02)

PASS: actual Samsung A55 Brave public GPS viewer acquired live GPS
(reported accuracy +/-9 m), zoomed in/out, rotated to landscape and back
using Android display settings, and reacquired live GPS after offline reload
using browser network emulation. Network and rotation settings restored.
Native Android photo picker selected the test PNG and returned to Available
offline. IndexedDB contained the exact 471054-byte PNG with SHA-256
722adebffd107ff8c053c8de86839d41aed27bd765c4c5f33e0baeec440d9867,
matching the original. No application changes.

### Final production acceptance — stage 4/8 (2027-01-02)

Resolved Starlette 1.11.2 TestClient deprecation by pinning httpx2 2.18.4,
httpcore2 2.18.4 and truststore 0.10.5 in requirements-test.txt only.
Existing runtime httpx and runtime lock unchanged. Dependency resolution
and pip check passed. Full pytest with StarletteDeprecationWarning treated
as an error: 115 passed, 1 skipped, 259 subtests passed, zero warnings.
The existing skipped test is reserved for stage 5 review.

### Final production acceptance — stage 5/8 (2027-01-02)

The skipped test required PROJ CLI cs2cs. Extracted Ubuntu proj-bin 9.7.1
and required libraries/data into /tmp/mgrs-stage5-proj without system changes;
ran full pytest with that PATH, LD_LIBRARY_PATH and PROJ_DATA: 116 passed,
511 subtests passed, zero skips or warnings. Documented proj-bin prerequisite.
Reviewed existing browser_smoke.mjs changes: retain assertions for map-contained
zoom controls, visible print format and positive navigation distance scale.
Default browser smoke against production origin passed, including these checks.

### Final production acceptance — stage 6/8 (2027-01-02)

Full Python regression: 116 passed, 511 subtests, no skips or warnings;
JavaScript: 10 passed. Production HTTP smoke: 18 checks passed, including
all 12 A3/A4 portrait/landscape calibration PDF combinations at 1:10,000,
1:25,000 and 1:50,000, page dimensions and grid spacing. Test retries respect
existing render admission limits. Browser default, restricted preview, imagery,
Geoportal, GRPK and all-source checks passed; restricted proxy corrected to
forward authentication/idempotency headers. Pinch and preview UX passed.
GPS transfer, alternate upload, cancellation, invalid PNG, pending offline
recovery, saved viewport/tracking, four layouts, independent PROJ position
accuracy within one PNG pixel, rotation and offline upload passed with fresh
export fixtures and current confirmation workflow. Vector V2 touch drag,
preview/PDF export and deliberate WebGL-disabled V1 fallback passed in
Chromium with Xvfb and software ANGLE; headless EGL initialization failure
was a test environment limitation. No production application or security
changes. Temporary test resources retained for stage 7 cleanup.

### Final production acceptance — stage 7/8 (2027-01-02)

Removed two GPS candidate containers, two isolated browser containers and
only their anonymous browser volumes, plus 12 GPS candidate image tags.
Removed temporary PROJ test dependencies and expiring PNG/token fixtures;
archived regression scripts and logs in ~/Documents/mgrs-acceptance-20270102
(private directory). Preserved all production rollback tags, including
map-print-studio-maps:pre-gps-20270102 (5a721e101ed4), shared map data,
production export and error-log volumes. Production container ID unchanged
(043659e2c02c), healthy, version 0.17.0; origin / and /gps/ HTTP 200.
Cloudflared remained running. No global Docker prune or production restart.

### Final production acceptance — stage 8/8 (2027-01-02)

Release closure: stages 1–7 accepted; production version 0.17.0 healthy,
Cloudflare tunnel running, origin generator, GPS viewer and health HTTP 200.
Public TLS certificate verification succeeds; non-browser curl receives HTTP
403 from Cloudflare, consistent with stage 1. Actual public Samsung Brave
browser acceptance was completed in stages 1–3; no security settings changed.
Final changes since deployed main are documentation and test-only files;
no production rebuild or restart required. Publish acceptance commits to
both main and gps-viewer-candidate by fast-forward only. Multiple offline
maps and installable PWA remain deferred. Preserve existing /gps/ URL and
pre-GPS rollback image. Acceptance evidence archived on LarkBox.
