FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libexpat1 fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt requirements-lock.txt ./
RUN pip install --only-binary=:all: --no-binary=openlocationcode -r requirements.txt && groupadd -g 10001 maps && useradd -u 10001 -g maps -M maps
COPY *.py ./
COPY static ./static
RUN install -d -o 10001 -g 10001 /var/log/map-studio /var/lib/map-exports
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn","api:app","--host","0.0.0.0","--port","8000","--workers","1","--no-access-log"]
