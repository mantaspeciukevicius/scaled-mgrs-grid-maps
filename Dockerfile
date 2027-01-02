FROM node:22-alpine AS frontend
WORKDIR /build
RUN npm install --no-audit --no-fund --ignore-scripts esbuild@0.25.12 maplibre-gl@6.23.1 pmtiles@4.5.0 proj4@2.23.1 jsqr@1.4.0
COPY build_frontend.mjs ./
COPY static ./static
RUN cp node_modules/maplibre-gl/dist/maplibre-gl.mjs node_modules/maplibre-gl/dist/maplibre-gl-worker.mjs node_modules/maplibre-gl/dist/maplibre-gl-shared.mjs static/vector/
RUN cp node_modules/maplibre-gl/dist/maplibre-gl.css static/vector/ \
    && cp node_modules/maplibre-gl/LICENSE.txt static/vector/maplibre-license.txt \
    && cp node_modules/pmtiles/dist/pmtiles.js static/vector/
RUN cp node_modules/proj4/dist/proj4.js static/gps-projection.js \
    && cp node_modules/proj4/LICENSE.md static/gps-projection-license.txt \
    && cp node_modules/jsqr/dist/jsQR.js static/gps2-qr-library.js \
    && cp node_modules/jsqr/LICENSE static/gps2-qr-license.txt \
    && node build_frontend.mjs

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libexpat1 fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt requirements-lock.txt ./
RUN pip install --only-binary=:all: --no-binary=openlocationcode -r requirements.txt && groupadd -g 10001 maps && useradd -u 10001 -g maps -M maps
COPY *.py ./
COPY --from=frontend /build/static ./static
RUN install -d -o 10001 -g 10001 /var/log/map-studio /var/lib/map-exports
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn","api:app","--host","0.0.0.0","--port","8000","--workers","1","--no-access-log","--no-proxy-headers"]
