# Development changelog

## GPS map viewer

- Open the existing print-quality PNG in a separate GPS viewer.
- Save the latest map offline and import georeferenced exports locally.
- Transfer generated PNGs directly and confirm the map using a thumbnail.
- Restore saved maps, viewport and opted-in GPS tracking on returning visits.
- Provide responsive upload and navigation controls and verify offline assets.
- Recover pending generated maps after an offline reload.

## Cadastral parcel overlay

- Add optional Lithuanian parcel boundaries with adjustable opacity for print previews and PDF and PNG exports.
- Import the official INSPIRE archive into an indexed GeoPackage and add dataset attribution to exports.

## Recoverable map generation failures

- Retry an interrupted Geoportal read once, keeping the original tile extent and dimensions. Honour access denials, rate limits and Retry-After.
- Reject invalid metadata and detect an empty print rectangle even if its surrounding preview has imagery.
- Offer an explicit local OpenStreetMap preview when the selected remote source fails. Keep the centre, scale, paper and selected overlays.
- Resume polling after brief connection failures and reuse the original request key if the browser loses the start response.

## Dual-zone MGRS sheets

Allow previews and downloads across 24°E. Draw the native 1 km grids of UTM
zones 34 and 35 clipped to the meridian, identify west and east MGRS squares
and state the north diagram's reference zone. Include the same split in the
map shown during preview adjustments.

## Ten simultaneous print requests

Raise the shared print queue to one running and nine waiting jobs. Keep the
existing CPU, memory, storage and navigation limits. Add an isolated HTTP
benchmark for queue order, retry handling, concurrent downloads and cleanup.

## Frontend delivery

Minify scripts and CSS in a separate Docker build stage and serve negotiated gzip variants. Compress the homepage including its unchanged startup image. Local development still serves readable source files.

## Adaptive queue polling

Preview and export status checks slow down to 1.5, 2.25 and 3 seconds at positions 2, 3 and 4. Active jobs and the first waiting job retain 750 ms checks. Cancellation interrupts the wait.

## Local vector rendering

Project, validate and clip local features in batches of up to 128, preserving drawing order, clipping geometry and labels.

## Export storage

Separate temporary PDF and PNG storage from the preview cache. Stream downloads
in chunks and preserve existing export links when the preview cache fills.

## Direct preview delivery

Browsers now load the compact JPEG directly. Blocked or unreadable images fall back to the existing HTML and chunked delivery paths.

## Preview thumbnail reuse

The inline preview and image link share one JPEG per job. Thumbnails expire with the preview and are discarded first under memory pressure.

## Render retries

Preview and export retries reuse the original job while it is retained. Each new action gets an independent key.

## Built-in contours and error retention

- Hide added contours on TOP50LKS and ignore conflicting contour flags in old presets. Keep a private rolling log for API, render, and browser errors with a 100 MB total cap.

## Trakai elevation coverage

- Added the N54 E024 Copernicus elevation tile to the LarkBox dataset. Previews outside coverage now offer a retry that removes only the added elevation contours and hillshade.

## Release verification

- Added a repeatable live verification command and published the LarkBox timings, source coverage probes, and exact-scale print checks for Vilnius and Labanoras.

## Magnetic declination

- Check NOAA for standard World Magnetic Model coefficients at startup and daily. Use the sheet centre and print date to compute declination locally, and show both the calculation date and model edition on the map.

## Render and navigation maintenance

- Moved render queues and result delivery into a dedicated API module and separated the browser navigation tile code. Recorded verified runtime dependency versions and added a test dependency list.

## Mobile map controls

- Added pinch-to-zoom without changing print scale, refreshed navigation after moving the print preview, and kept map controls available during file preparation. Added map loading badges and an expiry notice for download links.

## Print readability

- Size local road, track and contour strokes in millimetres. Place settlement labels before street labels and use alternative positions to avoid collisions. Use DejaVu Sans for Lithuanian characters. Label longer index contours with a light halo and wrap source credits clear of the north diagram and scale ruler.

## Render performance

- Separated viewport and print queues, bounded retained render results at completion, and added cancellation checkpoints in remote imagery and local overlay rendering.

## Local navigation tiles

- Added a bounded cache of local OpenStreetMap navigation tiles. The browser preloads surrounding tiles for dragging and falls back to the original viewport endpoint if visible tiles cannot load. Print rendering keeps its existing map sources and scale.

## 2026-12-25 — LarkBox local map pilot

- Preserved the transferred v17 source as the root Git commit. The original automated suite ran with 31 passes and one skip because the PROJ CLI was absent.
- Added a dedicated OpenStreetMap base, Geofabrik schema configuration, spatial-index preparation and a two-geocell Copernicus elevation pilot.
- Filled forest, water and building polygons. Added separate terrain and transport styles, street and settlement labels with overlap checks, and index contour labels. Sized map labels using millimetres so export resolution preserves their physical size.
- Added built-in map styles, live image movement during drag, and a grid toggle. The map still requests a new single viewport image after movement.
- Wrapped PDF attribution in the print footer, kept the grid vector and added a live-data PDF measurement utility.
- Added independent GEOTRANS-backed MGRS checks for 252 zone, band and precision combinations.
- Built and started the loopback-only Compose pilot. Added the runtime `libexpat1` dependency required by the GIS wheels.
- Integrated the complete CC BY 4.0 GRPK FileGDB in EPSG:3346 as an independent local base. Added selectable forest outlines, forest rides and quarter lines, and wetlands.
- Mounted the durable dataset volume read-only and verified automatic restart. Added Chromium coverage for map controls, saved settings and PDF download.
- Recorded boundaries on verified source permissions and coverage in [DATA_SOURCES.md](DATA_SOURCES.md). Outstanding work included forest cadastre polygon ingest, finer ground elevation, continuous tile navigation, authentication and physical printer calibration.


## 2026-12-25 — Private Geoportal pilot

- Enabled the four Geoportal source IDs on the owner's localhost deployment after they confirmed personal use. Shared defaults retain an empty allowlist.
- Increased the ArcGIS export tile limit to 2048 pixels, reduced export round trips and retained extent and image-size checks.
- Added a high-contrast aerial grid and a coverage message for blank ORT2LT exports. Unified service attribution for the custom and legacy rendering paths.
- Added a repeatable HTTP proof generator for aerial, hybrid and topographic comparisons.

## 2026-12-25 — Map workspace navigation

- Panning moves the print centre and refreshes the workspace image. The old print preview is cleared and can be regenerated with Update preview.
- Added arrow-key panning and wheel or plus/minus zoom on the focused map. A wheel burst requests one viewport after the gesture settles. The print scale stays independent.
- Retained the translated image until its replacement decodes, and restored the previous view after a failed navigation request.

## 2026-12-25 — Computer preview compatibility and diagnostics

- Added bounded GET browser routes for read-only rendering and navigation. The POST API remains available for existing clients.
- Added same-origin image and PDF delivery for browser previews that restrict blob URLs. The workspace renders before the print preview, and an up-to-date workspace image can be reused.
- Added response request IDs and server logs with method, path, status and elapsed time. The Docker process omits query strings from its request logs. Browser errors identify the affected action and include the HTTP status and request ID when available.
- Added a mobile-sized Chromium smoke mode using a local test proxy that returns “Blocked” for POST and a Content Security Policy that blocks blob images.

## 2026-12-25 — Immediate map and source diagnostics

- Embed a locally rendered OpenStreetMap viewport in the LarkBox home page. The saved frame can be displayed as soon as the browser executes the page script.
- Deliver interactive renders through asynchronous JSON jobs with bounded chunks. Canvas rendering handles restrictive previews, and errors identify the selected source and map job.
- Add a collapsed Map source checks section. It requests a small render of each enabled base at the current print centre and reports real coverage errors.

## 2026-12-25 — Plus Code search and preview polling

- Added local Google Maps Plus Code search. It accepts full codes and short codes with a copied settlement label or with the current centre as the reference.
- Added a unique URL for each render status check so preview intermediaries cannot reuse a pending response by path. Source diagnostics wait up to 45 seconds per map and completed results are traceable in the server logs.

## 2026-12-25 — Responsive map loading

- Give map moves, render starts and every result part distinct paths so a preview cache that ignores query parameters cannot reuse a previous result.
- Show the source being loaded beside the workspace and keep the last map visible during a render. Make map waits and the source-check sweep cancellable from the page.
- Use smaller source coverage checks at the current centre, limit the wait per source, and log when all parts of a job have been served.

## 2026-12-25 — Print delivery through Computer Preview

- Transfer print previews and PDFs in smaller, ordered slices. Retry filtered requests and reduce slice size when the preview blocks a response. Show progress and distinguish delivery failures from render failures.
- Retain completed PDFs for up to fifteen minutes within the existing in-memory result budget so a known job can be recovered.

## 2026-12-25 — Map-first print layout

- Move the preloaded navigation map above the print settings and add a compact location search for Plus Codes, MGRS and decimal coordinates.
- Keep print rendering separate from navigation. Choose a print style to reveal the preview, with source selection and custom overlays in a collapsed section.
- Use a lighter local OpenStreetMap render for the navigation workspace. Print previews and exports retain their full map styles.

## 2026-12-25 — Compact print preview delivery

- Deliver a compact on-screen preview in a single HTML response. Keep chunked delivery as a fallback and retain full resolution for PDF export.

## 2026-12-25 — Native print links and consistent navigation detail

- Show a direct PDF download link as soon as the server finishes rendering. Keep the existing chunked download available.
- Offer a direct JPEG preview link and use a native image when the preview browser accepts it, with the canvas display as a fallback.
- Render live navigation at the same raster width as the preloaded map so labels and line weights remain consistent on phones.

## 2026-12-25 — Inline print image and early PDF link

- Display the working native print-image URL in the preview layout, with canvas fallback. Both surfaces support dragging the print centre.
- Show the direct PDF download link as soon as the job starts. Opening it while the PDF renders displays a short waiting page that refreshes automatically.

## 2026-12-25 — North references and map year

- Add grid, true and magnetic north to geographic print sheets. The legend uses the projection convergence and local WMM2025 declination for the date of export.
- Print the source map year when known. Set optional `source_years` in the local configuration, keyed by source ID. ORT10LT's edition range comes from the configured service.

## 2026-12-25 — Embedded print preview

- Kept the decoded print preview on the draggable canvas so the embedded viewer does not have to display a second image request. The direct JPEG link remains available.

## 2026-12-25 — Print preview positioning

- Render a margin around browser print previews and use it to show the selected map moving beneath the sheet frame during drag.
- Move the grid, true and magnetic north references into the white print footer.

## 2026-12-25 — Full-size image and town search

- Remove the legacy mode label from the browser while preserving older saved settings and API requests.
- Offer an on-demand 300 DPI PNG next to the lightweight preview link.
- Add local settlement lookup with accent-insensitive matching and a choice of results.

## 2026-12-25 — Three-step dark interface

- Group location, required map choices, and print preview and download into three numbered sections.
- Show the current print centre in the first section and apply a dark theme to the controls and page.

## 2026-12-25 — Print file readiness

- Prepare the PDF and full-size PNG from one map render. Show each preparation stage on the map page and reveal the file links only after both are ready.
- Clear previously prepared links when the print centre or settings change.

- Add a collapsible source list to the app footer and GitHub README.

- Show two-digit MGRS labels on the printed kilometre grid and a spaced 10 m centre MGRS reference in the footer.
- Repeat easting labels on the bottom edge and northing labels on the right edge, above and beside the print footer.

- Put TOP50LKS first and select Topographic by default when available. Mark the required fields and use a spaced 10 m MGRS reference below the preview.

- Number the preview and export actions, match their colors and style the ready PNG link as a compact button.

- Show the elevation contour interval only when contours are selected, and show known edition or extract years in the map source menu.

- Sweep expired render jobs in the background and request early cleanup when the map tab closes or leaves the page.

- Add a north-up table of the 100 km MGRS squares in the upper print margin, including both latitude-band codes where needed.

- Rename the app to MGRS Maps LT generator and resize the navigation print rectangle when paper, orientation or scale changes.

- Keep the red print frame proportional to the navigation view and redraw the map extent when paper, orientation or scale changes.

- Add an annotated Google Maps location-help dialog and a link to the project below the map sources.

- Replace expanded coordinate controls with a live two-way MGRS converter below the print workflow.

- Highlight the preview action when settings are valid and show export preparation after the preview is generated.

## 2026-12-28

- Show printed ground dimensions and advisory border, coastal and elevation coverage.
- Add browser geolocation, reuse decoded navigation tiles and show estimated print queue wait.
- Collapse request diagnostics under Technical details.
- Check all eight print layouts across 100 km grid squares plus four border and two coastal sheets with `verify_edges.py`.
- Add a dedicated fullscreen preview button with zoom controls and preserve dragging on the inline preview.
- Add shareable links for the print area and settings. Opening a link restores the settings without starting a print render.
- Check zero-height magnetic declination against six published NOAA WMM2025 reference values.
- Keep ORT10LT provider-reported acquisition dates current as the print centre changes. Reuse the current lookup when zoom or paper settings leave the centre unchanged.
- Expand Chromium checks for the Forest preset, overlay compatibility, both map drags, shared settings, and imagery date refresh and cancellation.
- Retry a transient ORT10LT acquisition-date failure once at the same print centre, with cancellation when the centre or source changes.
- Enable vector navigation for the Vilnius and Labanoras pilot areas, with the centred, UTM-aligned print outline and automatic V1 raster fallback. The lower print preview and export renderer are unchanged.
- Extend upper-map vector coverage across Lithuania. Publish validated tile revisions atomically and retain the previous revision for rollback.
- Restore major place and district labels in the upper vector map at overview zooms. Give the capital and cities priority over smaller places.
- Version the upper-map modules and label assets together so clients load a matching set. Show district labels at the phone overview zoom.
- Widen the lower print preview on phones and label the Expand control.
- Show a clear update state after preview dragging and invalidate stale file links and pending exports.
- Shorten the area instructions and fold the grid-north explanation into map help.
- Handle pinch zoom and one-finger panning inside the expanded preview while preserving normal page zoom. Label the preview and print-quality export separately.
- Limit print and navigation render starts per client while leaving polling and map tiles outside those quotas. Protect export results and direct PDF/PNG links with a separate expiring download token.
