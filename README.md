# MGRS Maps LT generator

A self-hosted web app for finding locations in Lithuania and printing maps at
1:10,000, 1:25,000 or 1:50,000. It supports A4 and A3, portrait and landscape, a vector
1 km MGRS grid, and a 100 mm calibration ruler.

[Open MGRS Maps LT generator](https://maps.mantasdev.com/) from Mantas Dev or directly.
Cloudflare may ask you to complete a browser check.

## Make a map

1. **Choose your area.** Drag the navigation map or search by town name,
   Plus Code, MGRS, or decimal latitude and longitude. Check the displayed
   centre and the red print rectangle. Changing the paper, orientation, or
   print scale adjusts the navigation extent around the frame.
2. **Choose the map.** Both a map source and a compatible print style are required.
   The browser starts with TOP50LKS and Topographic when the source is available.
   Custom overlays and saved configurations are available in this step.
3. **Preview and download.** Choose paper, orientation, and scale. The browser
   defaults to 1:50,000. Select **Generate preview** and drag the map if you
   need to fine-tune the centre. Then select **Prepare PDF and PNG**. The download links appear after both files are ready.
   Print the PDF at actual size (100%) and
   measure the calibration ruler. A kilometre measures 20 mm at 1:50,000,
   40 mm at 1:25,000 or 100 mm at 1:10,000.

Print-quality PDF and PNG filenames include the print centre coordinates, the selected town when the centre matches it, and a unique export ID. Both formats share the same filename stem.

### Use a map with GPS

After exporting the print-quality files, select **Use map with GPS**.
Confirm **Use latest map** on the preview screen, or select **Upload another map**.
The PNG transfers directly to the viewer without a manual download.

Open the [GPS viewer](https://maps.mantasdev.com/gps/) directly to upload a
previously generated PNG. Returning visits restore the last saved map and
viewport. Select **Use my location** to show your position and reported
accuracy. Previously enabled tracking resumes if permission remains granted;
**Stop location** disables automatic resumption.

Wait for **Available offline** before leaving coverage. The viewer, map and
navigation work without a network connection after successful local saving.
Location updates stay in the browser. Browser storage may be cleared or evicted,
so retain a copy of the PNG. The viewer requires HTTPS or a loopback connection.
Older PNGs without embedded map coordinates must be generated again.

All four grid edges show two-digit MGRS kilometre labels. A small table in the
upper white margin lists the 100 km MGRS squares in their north-up positions. The white PDF footer
shows the **centre MGRS** at 10 m precision (for example, `35U LA 1234 1234`)
and the **north reference** for the sheet centre. GN is grid
north, TN is true north, and MN is magnetic north. The footer shows the date used to calculate declination and the World Magnetic Model edition.
The app checks [NOAA’s published WMM coefficients](https://www.ncei.noaa.gov/products/world-magnetic-model/wmm-coefficients) at startup and once a day. It calculates declination locally for the sheet centre. If NOAA cannot be reached, the last loaded or bundled model is used within its valid dates. Magnetic north is omitted outside those dates. **Map year** in the footer identifies
a known source edition or extract year. Optional local `source_years` entries
supply known years by source ID. Sources without a verified year omit the field.

The coordinate converter below the print controls converts in either direction
as you type. It covers the app’s Lithuanian map area and leaves the print centre
in place. Decoding displays the cell centre and the MGRS square size, rather
than implying that a coarse reference identifies an exact point.

Town search uses local OpenStreetMap settlement names. House-number search
requires a separate address dataset.

## Map sources

<details>
<summary>Show map sources</summary>

- **OpenStreetMap** uses an indexed local Geofabrik GeoPackage.
- **Official GRPK** uses a local Lithuanian FileGDB in EPSG:3346.
- **Geoportal** can supply ORT10LT aerial imagery, ORT2LT high-resolution imagery,
  TOP50LKS topographic maps, and a remote GRPK base. Remote use is configured
  per deployment. ORT2LT coverage varies by location.
- **Terrain** uses a local elevation raster. The LarkBox Copernicus pilot covers
  the Vilnius, Labanoras and Trakai areas. TOP50LKS already contains contours,
  so the app hides the added-contour controls for that source. If a sheet extends beyond coverage,
  use **Retry without added terrain** to keep the base and other overlays. See [source terms and coverage](DATA_SOURCES.md).

</details>

### Cadastral parcel boundaries

Select **Žemės sklypai** under **Custom overlays** to show registered parcel
boundaries on the print preview and exported PDF and PNG. Adjust the opacity
there. The overlay uses geometry from Registrų centras and SSVA, published as
[INSPIRE Cadastral Parcels](https://data.gov.lt/datasets/3575/) under CC BY 4.0.
Use the boundaries for map reference and consult the official cadastre for
legal boundary information.

For self-hosting, download the GML archive linked from the dataset listing and
run `python scripts/import-parcel-boundaries.py source.zip boundaries.gpkg`
in the application environment. Place the resulting GeoPackage at
`parcels/boundaries.gpkg` under the mounted data directory or set `MAP_PARCELS`
to its container path. The import retains boundary geometry and builds a
spatial index. Refresh the local file by running the same import on a newer
source archive.


## Run locally

Copy `.env.example` to `.env`, set the configuration and data paths, and start
the service. The default configuration supports calibration sheets. To enable
geographic maps, configure a dataset first.

```bash
cp .env.example .env
docker compose up -d --build --wait
```

Open `http://127.0.0.1:8769/` on the host. For a phone on a trusted LAN,
add a port mapping for the server’s LAN address in a local
`compose.override.yaml`, keeping the loopback binding:

```yaml
services:
  maps:
    ports:
      - "192.168.0.37:8769:8000"
```

Replace the example IP with the server’s LAN IP, run `docker compose up -d maps`,
and open that IP on port 8769 from the phone. For remote access, use an
authenticated tunnel. The app has no built-in authentication.

### Configure local data

Install `requirements.txt` in a Python 3.12 virtual environment.
`requirements-lock.txt` records the runtime package versions tested on LarkBox. For a Geofabrik
GeoPackage already downloaded to `data/pilot`:

```bash
python index_geofabrik.py data/pilot/lithuania.gpkg data/pilot/lithuania-indexed.gpkg
python configure_geofabrik.py data/pilot/lithuania-indexed.gpkg config.local.json --container-data
```

Set `MAP_CONFIG_FILE=./config.local.json` and `MAP_DATA=./data` in `.env`.
The dataset mount is read-only. Add `--dem PATH` during configuration for a local
elevation raster. Use `configure_grpk.py --help` to add an extracted official
GRPK FileGDB. Paths in the runtime configuration refer to the container's
`/data` mount.

To preload the wide OpenStreetMap navigation view after the OSM configuration
is running, generate the asset locally and set its container path.

```bash
python prepare_startup_map.py data/pilot/startup-osm.jpg
```

Set `MAP_STARTUP_IMAGE=/data/pilot/startup-osm.jpg` and recreate the service.
The lightweight navigation view omits minor roads and building footprints.
Print styles retain their own detail.

### Enable personal Geoportal use

In the local runtime config, set `"approved_remote": ["aerial", "aerial2", "topo", "detail"]`
for the approved services. Set `ALLOW_REMOTE=1` in `.env` and restart the
service. Consult [DATA_SOURCES.md](DATA_SOURCES.md) for reuse and attribution
details. The repository defaults leave the remote allowlist empty.

## Concurrent use

One print worker handles up to ten outstanding preview or export jobs in
submission order. The interface shows each waiting job's position, from
1 through 9. An additional request receives HTTP 429 until a slot opens.
The limit counts jobs, so multiple tabs can use more than one slot.
Navigation runs separately. See [release verification](RELEASE_VERIFICATION.md)
for the isolated ten-client benchmark.

## Generated file retention

The renderer keeps finished previews and navigation images in memory for up
to three minutes within a 96 MiB budget. PDF and full-size PNG downloads use
anonymous temporary files in the Docker volume `print-exports` for up to
15 minutes. The 512 MiB export budget includes downloads still in progress.
When full, the server declines new exports and keeps existing links valid.
The operating system frees each file after its job and last download release
it, including on server shutdown. A background sweep
removes expired results within 30 seconds. Temporary render files are removed
when the render finishes. The app asks the server to discard its results when
the tab closes or leaves the page. If the browser cannot deliver that request,
expiry still applies. Files saved to your device are yours to keep.

## Verify and troubleshoot

```bash
python -m pip install -r requirements-test.txt
python -m pytest -q
python smoke_http.py
python verify_release.py --sample
python validate_local_print.py --out validation/maps
python validate_geoportal_print.py
```

Run the live Geoportal check with an approved local configuration. The test requirements include the independent `mgrs` implementation. Browser tests use an
isolated Chromium session on CDP port 19322. Install the PROJ command-line
utilities (`proj-bin` on Debian/Ubuntu) for the independent `cs2cs` accuracy
check. Full release acceptance requires this check to run, not skip. The
`--restricted-preview` option in `browser_smoke.mjs` tests delivery through
a proxy that blocks binary map responses.

Open **Map source checks** to test the enabled sources at the current centre.
Filter `docker compose logs maps` by the job ID shown beside a failed render.
The app logs source, status, and timing for render jobs. A private Docker volume
keeps HTTP, render and reported browser errors in `/var/log/map-studio/user-errors.log`.
Ten rotating files cap retention at 100 MB total. Browser reports omit coordinates,
query strings and error text. Requests blocked upstream may never reach the log.

Navigation uses cached local OpenStreetMap tiles and preloads surrounding areas.

For ORT10LT, the area panel displays the provider-reported acquisition date at
the print centre when Geoportal returns an unambiguous date. Dates can vary
within a sheet. The lookup runs separately from rendering and does not
guarantee the imagery is the newest available. Run
`node browser_smoke.mjs http://127.0.0.1:8769 --imagery` for browser coverage of
date refreshes, stale requests, and unavailable metadata.
Physical printer calibration remains pending.

### Reading a print that crosses 24°E

The red dashed line separates UTM zone 34 on the west from zone 35 on the
east. Read each point against the 1 km lines on its own side. Use the
matching MGRS square code above the map. A grid line that meets an unusual
edge carries E for easting or N for northing. The two grids meet at an angle.

The map stays in the centre zone's UTM projection, identified by EPSG in the
footer. The north diagram and grid-to-magnetic angle refer to that zone at
the map centre. The other grid is reprojected, so its physical spacing can
differ slightly from the nominal 20 or 40 mm. For compass work that depends
on a single grid-north direction, print separate sheets within each zone.
Unchecking the MGRS grid removes the boundary and both sets of lines.

See [Release verification](RELEASE_VERIFICATION.md) for LarkBox timings and
[CHANGELOG.md](CHANGELOG.md) for the development history.

### LAN publishing on LarkBox

Keep the base Compose port on loopback for the Cloudflare tunnel. For direct
LAN access, set `MAP_LAN_BIND` to the host's reserved DHCP address and install
`compose.lan.yaml` as `compose.override.yaml` after reviewing any existing
override. This keeps both original Docker bindings and avoids publishing on
every interface. On LarkBox, the homelab recovery timer waits for the configured
address before repairing the service. It verifies both published endpoints
because the in-container health check cannot detect missing host mappings.
The container uses its bundled magnetic model while NOAA refresh retries.

### Vector navigation

The upper navigation map uses local MapLibre vector tiles across Lithuania. V1 raster navigation is used elsewhere, when the local archive is
missing, or when the vector engine fails. Use `?nav=v1` to select V1 for one
session, or set `ENABLE_NAV_V2=0` in the Compose environment to disable V2.
The print preview and exports still use the existing render pipeline.

The archive and atomic active/previous manifest are in the data mount under
`navigation-v2/`. The weekly user systemd timer checks Geofabrik, downloads
a newer GeoPackage only when its revision changes, and builds and validates a
replacement archive before activation. It never writes to the print datasets.
Each archive has a content-addressed URL so an update can leave old browsers
on their existing revision. Older archives are retained for 30 days, and the
active and previous archives are retained regardless of age.

Check the updater logs with `journalctl --user -u mgrs-vector-update.service`.
To roll back to the previous confirmed archive, run
`.venv/bin/python scripts/update-vector-map.py --rollback` on LarkBox.
New page loads pick up the rollback without restarting the web app.
Run `node browser_vector_smoke.mjs http://127.0.0.1:8769` with the Chromium
debugging session running on port 19327 to check V2, PDF export and V1 fallback.
Use an isolated app instance for the WebGL-disabled test.

### Render admission and temporary downloads

Each client can start up to 12 print renders or 30 viewport renders per minute.
Status polling, tile requests, and downloads do not consume those quotas.
Behind a Cloudflare Tunnel, set `MAP_TRUSTED_EDGE_PEER` only to the origin
peer used by the trusted tunnel and keep that ingress isolated from untrusted
clients. The application ignores `CF-Connecting-IP` from other peers.
Leave the setting empty for a direct installation.

A PDF or PNG link grants temporary access to that file. Keep the link
private if the map location is sensitive. Download tokens are separate
from diagnostic job IDs and the application logs request paths without
query strings.

### Device compass

With a map open and GPS location enabled, select **Compass off** to enable the optional device heading indicator. It uses absolute orientation readings, not GPS movement, and stops listening when location is stopped or the page is hidden. Unsupported or stale readings hide the arrow. Sensor accuracy depends on the device and calibration; physical-device verification remains pending.
