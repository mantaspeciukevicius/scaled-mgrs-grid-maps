# Development changelog

## 2026-12-25 — LarkBox local map pilot

- Preserved the transferred v17 source as the root Git commit. The original automated suite ran with 31 passes and one skip because the PROJ CLI was absent.
- Added a dedicated OpenStreetMap base, Geofabrik schema configuration, spatial-index preparation and a two-geocell Copernicus elevation pilot.
- Filled forest, water and building polygons. Added separate terrain and transport styles, street and settlement labels with overlap checks, and index contour labels. Sized map labels using millimetres so export resolution preserves their physical size.
- Added built-in map styles, live image movement during drag, and a grid toggle. The map still requests a new single viewport image after movement.
- Wrapped PDF attribution in the print footer, kept the grid vector and added a live-data PDF measurement utility.
- Added independent GEOTRANS-backed MGRS checks for 252 zone, band and precision combinations.
- Built and started the loopback-only Compose pilot. Added the runtime `libexpat1` dependency required by the GIS wheels.
- Recorded boundaries on verified source permissions and coverage in [DATA_SOURCES.md](DATA_SOURCES.md). Outstanding work includes official Geoportal imagery integration and print comparisons, GRPK and forest cadastre ingest, finer ground elevation, continuous tile navigation, authentication and physical printer calibration.
