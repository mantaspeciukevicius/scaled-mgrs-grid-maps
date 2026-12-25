# Scaled MGRS Grid Maps

See the [LarkBox pilot](#larkbox-pilot) and [Geoportal personal-use pilot](#geoportal-personal-use-pilot)
for current setup. The notes below record the earlier Map Print Studio milestones.

## v5 local rendering
Install requirements in a virtual environment. No datasets bundled. Inspect a local extracted GeoPackage, shapefile or FileGDB with `python compose_map.py --inspect PATH`. Configure actual layer and field names in config.json. Example schema below is illustrative, not verified against the national archives. Use separate source entries for each layer. Local data only by default; optional base `aerial`, `topo`, `detail` requires confirmed service permissions. Attribution must include all sources and modifications. Contours require a local DEM in metres with a declared CRS. Run `python compose_map.py --config config.json --output map.pdf`. Tests: `python -m unittest discover -v`. Contours are raster overlays, not labelled yet. No national dataset was downloaded or tested. 

Example config:
```json
{"sources":[{"path":"roads.gpkg","layer":"roads","kind":"road","class_field":"fclass","name_field":"name"}],"dem":null,"interval":10,"attribution":"© OpenStreetMap contributors (ODbL); modified rendering"}
```
Sources: https://download.geofabrik.de/europe/lithuania.html ; https://data.gov.lt/datasets/3424/ ; https://www.openstreetmap.org/copyright

## v6 API
Run `uvicorn api:app --host 127.0.0.1 --port 8000` and open `/docs` for interactive API documentation. POST JSON to `/sheet`, `/preview`, `/pdf`, `/coordinates/encode`, `/coordinates/decode`. Default mode is calibration, not a geographical map. Set MAP_CONFIG to an administrator-owned local configuration file. ALLOW_REMOTE=1 enables remote providers only after permission confirmation. One render at a time per process; keep one worker and do not expose publicly without authentication. No real datasets bundled. No persistent imagery cache.

## v7 browser UI
Run the same uvicorn command and open http://127.0.0.1:8000/. No CDN or JavaScript dependencies. Drag the print preview to move the sheet; this is a server-rendered preview, not a continuous slippy map. GPS and MGRS search, paper/scale controls and PDF download are available. Remote modes remain disabled unless explicitly enabled. Browser interaction has not been end-to-end tested. Keep on a trusted LAN.

## v8 Docker deployment (not executed on LarkBox)
Extract into a new directory, e.g. `/opt/containers/map-print-studio`, then run `cp .env.example .env`, `docker compose config`, `docker compose up -d --build`, `docker compose ps`. Default URL is http://127.0.0.1:8769/ on the server. For remote use, forward with SSH (`ssh -L 8769:127.0.0.1:8769 USER@SERVER`) or integrate with an authenticated reverse proxy. Do not expose directly to the internet. Set MAP_DATA to an existing readable directory (e.g. /srv/storage/map-data); paths inside config.json must start with /data/. The container runs as UID/GID 10001 and needs read access only. Empty config enables calibration mode only. Remote imagery is disabled until reuse permissions are verified. The 3 GB memory, 2 CPU and 512 MB temporary storage limits are provisional; tune after benchmarking. Health checks verify HTTP liveness, not dataset availability. Restart policy handles process exits, not unhealthy status alone. To update, back up config and .env, replace source files and rebuild. To stop: docker compose down. Docker build and runtime were not tested in the authoring environment. No datasets bundled.

## v9 export compatibility
Geoportal metadata returned HTTP temporary image URLs; rewriting them to HTTPS returned 404 in live tests. The renderer now uses the direct HTTPS f=image export after checking f=json extent. Regression tests mock both responses. National dataset downloads remain blocked by DNS in the development container. Remote providers remain disabled by default pending licensing. No deployment performed.

## v10 live evidence
`live_evidence.csv` records six actual remote HTTPS exports (metadata and PNG header, length and SHA-256). `live_probe.py` reproduces the square extent tests. No image bytes are bundled; visual coverage, non-square tiles and full PDF integration remain unverified. Area 2 is a southern candidate, not a confirmed forest site. Remote providers remain disabled by default. No server deployment performed.

## v11 custom sources
GET /sources lists availability. Set approved_remote to a list of individually reviewed base IDs and ALLOW_REMOTE=1. Configure vector_groups as a mapping of grpk/osm to existing dataset specifications, dem and attribution. Custom base and overlays (opacity 0–1) are accepted by preview and PDF. Legacy presets remain unchanged. MGRS grid remains mandatory. Browser interaction and real datasets not tested.

## v12
Independent vector categories: roads, tracks, names, buildings, water, forest. Configure each in `vector_groups` using explicit dataset specs. Example: `{"tracks":[{"path":"/data/osm/roads.gpkg","layer":"roads","kind":"road","class_field":"fclass","include_classes":["track","path","footway"]}]}`. Roads can use `exclude_classes` to avoid duplication. Actual national schema must be inspected before configuration. Names currently render point labels only; polygons are outlines. Browser presets use localStorage and are device/browser-specific. Legacy remote modes now require explicit approved_remote entries, as custom modes already did. Tests use synthetic data; browser interaction and Docker execution remain unverified.

## v13 navigation workspace
POST /viewport accepts the sheet settings plus zoom (0.5–4, ratio of viewport to print extent). It renders a separate 900-pixel-wide navigation image; the print scale and bounds remain unchanged by zoom. The red rectangle represents the selected sheet map area; at zoom below 1 its edges are outside the viewport. Dragging commits a new centre through /move on pointer release. This is server-rendered navigation, not a continuous tile map; no browser automation or live geographic viewport test was performed. Remote source approvals still apply. 28 Python tests and JavaScript syntax check passed.

## v14 offline dataset configuration
Run `python import_data.py inspect /path/to/dataset.gpkg` to list actual layer names, CRS, fields and bounds. GeoTIFF inspection reports dimensions and nodata. Copy `dataset_manifest.example.json`, adjust paths and layer/field names to match inspection, then run `python import_data.py configure manifest.json config.json`. This replaces the configuration atomically and resets remote approvals. Use container-visible paths when generating configuration inside the container. The example schema is illustrative, not verified against a national download. No download or conversion is performed; the existing renderer reads the source directly. Test data is synthetic.

## v15 coordinate validation
252 comparisons across 42 locations and six precisions use PROJ cs2cs and separately implemented MGRS lettering. This is not a third-party MGRS library comparison; both projection implementations use PROJ. Fixed floating-point rounding at longitude 24 degrees by explicit zone comparisons. The full suite includes PDF geometry tests. Run `python -m unittest discover -v`; cs2cs is required for the reference test (Ubuntu proj-bin).

## v16 validation runner
Run `python validate_print.py --approved-source topo` only after confirming source terms. Generates 16 PDFs across Vilnius and Labanoras, with per-file hashes and errors. Live execution blocked by DNS in development environment.

## v17 running-server validation
Run `python smoke_http.py --url http://127.0.0.1:8769` after starting the service. This checks real HTTP responses, eight calibration PDF page dimensions, preview, viewport and invalid input. Tested against a local Uvicorn process (not Docker). Docker is unavailable in the test environment. Default binding is loopback; for access from another device use SSH port forwarding or a trusted LAN binding with firewall restrictions. Do not expose this unauthenticated application publicly. Remote source approval and actual geographic data remain outstanding.

## LarkBox pilot

The deployment uses a local OpenStreetMap base from an indexed Geofabrik
GeoPackage. The browser defaults to it when configured. The two Copernicus
elevation geocells cover the Vilnius and Labanoras validation sheets. For source
terms, coverage and live observations, see [DATA_SOURCES.md](DATA_SOURCES.md).

Build a configuration from the Geofabrik export’s inspected schema:

```bash
python index_geofabrik.py data/pilot/lithuania.gpkg data/pilot/lithuania-indexed.gpkg
python configure_geofabrik.py data/pilot/lithuania-indexed.gpkg config.local.json \
  --dem data/pilot/pilot-elevation.tif --container-data
```

With `MAP_CONFIG_FILE=./config.local.json` and `MAP_DATA=./data`, Compose mounts
the configuration and data read-only. The pilot binds to 127.0.0.1:8769. Access
it on LarkBox or through an authenticated SSH tunnel to port 8769.
The application has no built-in authentication.

```bash
docker compose -p map-print-studio up -d --build --wait
python smoke_http.py
python validate_local_print.py --out validation/maps
```

The verification renders both locations in all eight paper/orientation/scale
combinations and checks page dimensions, both grid axes, the 100 mm ruler and
attribution. The optional `mgrs` package runs the independent reference test, and
`cs2cs` enables the original PROJ CLI comparison. The PDF measurements are
digital. On paper use actual size and measure the printed ruler.

To add the downloaded GRPK FileGDB after extracting it under the dataset mount,
merge its verified layer definitions into the local configuration:

```bash
python configure_grpk.py /srv/storage/map-data/grpk/GRPK_Open_GDB/GRPK.gdb   config.with-grpk.json --config config.local.json   --runtime-path /data/grpk/GRPK_Open_GDB/GRPK.gdb
```

Set `MAP_CONFIG_FILE=./config.with-grpk.json` and
`MAP_DATA=/srv/storage/map-data` for the shared read-only dataset mount.
Use `python validate_local_print.py --base grpk_local --sample --out validation/grpk-maps`
to compare one official vector sheet for each pilot locale. The GRPK forest ride
overlay includes quarter-line and clearing centrelines. The Forest Cadastre
compartment polygons require their own dataset.


## Geoportal personal-use pilot

For the owner-authorized private LarkBox deployment, set `ALLOW_REMOTE=1` in the
local environment and set `"approved_remote": ["aerial", "aerial2", "topo", "detail"]`
in the runtime configuration. The project defaults keep the allowlist empty
until the operator makes this choice. Keep the port bound to localhost for
the personal-use setup.

The Aerial style uses ORT10LT, the Aerial hybrid style adds locally rendered
OpenStreetMap roads, tracks and labels, and TOP50LKS is available in the base
source selector. ORT2LT can be blank outside its coverage. The app reports an
empty ORT2LT export and suggests ORT10LT.

Run `python validate_geoportal_print.py` against the deployment to create and
measure A4 landscape proofs over Vilnius and Labanoras. `--site` and
`--variant` narrow the checks. The output directory is local to the operator.

### Map workspace controls

Drag the map or focus it and use the arrow keys to move the print centre.
Use the zoom buttons, wheel, or plus/minus keys to change the navigation zoom.
The red rectangle shows the print footprint for the selected paper and scale.
After moving the centre, select **Update preview** to render the new sheet.
The PDF button uses the selected centre and print settings.

### Preview diagnostics

Browser requests use read-only GET routes with compact settings and can display
same-origin images in a restricted preview. Existing POST API clients remain
supported. If an app request fails, its browser error includes the operation,
HTTP status and server request ID when available. Run `docker compose logs maps`
and search for that ID. A blocked request stopped by the preview can have no
server request ID.

The Docker logs include method, path, status and duration. For equivalent logging
when running Uvicorn directly, pass `--no-access-log` to omit its separate raw
access log. The app log omits query strings.

With headless Chromium listening on local CDP port 19322, run
`node browser_smoke.mjs http://127.0.0.1:8769 --restricted-preview` to exercise a
mobile-sized page through a local proxy that blocks POST and blob images.

### Startup map and source checks

To preload the default OpenStreetMap view on LarkBox, generate the JPEG from
the local OSM dataset and configure its container path.

```bash
python prepare_startup_map.py /srv/storage/map-data/pilot/startup-osm.jpg
# In the local .env
MAP_STARTUP_IMAGE=/data/pilot/startup-osm.jpg
```

The start page embeds this local frame. Select **Update preview** to render
the printable sheet. Open **Map source checks** at the bottom of the page and
select **Check all maps** to test coverage at the current centre.

The browser starts render jobs and reads the results as small JSON chunks.
The app renders PNGs to a canvas so the preview does not need to navigate
directly to a binary image URL. Recent jobs are held temporarily in memory.
Existing POST and GET API routes continue to return PNG or PDF responses.
Filter Docker logs by the map job ID shown beside a failed source.

### Google Maps Plus Codes

Paste the full Plus Code or the copied address into **Google Maps Plus Code**,
then select **Locate Plus Code**. Short codes with a settlement name use the
local OpenStreetMap settlement layer. A short code by itself uses the current
map centre as its reference. If the settlement cannot be resolved uniquely,
paste the full code. Conversion runs locally using
[Open Location Code](https://github.com/google/open-location-code).
