FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    gdal-bin libgdal-dev build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

ARG VCS_REF=unknown
ARG BUILD_DATE=
ARG APP_VERSION=3.6.0
ENV GEOATLAS_APP_VERSION=${APP_VERSION}
ENV GEOATLAS_GIT_COMMIT=${VCS_REF}
ENV GEOATLAS_BUILD_DATE=${BUILD_DATE}

COPY . .

RUN mkdir -p /app/data /app/geodata/terrain /app/geodata/hydrology

ENV PORT=8000
ENV GEOATLAS_DATA_DIR=/app/data
ENV GEOATLAS_TERRAIN_DIR=/app/geodata/terrain
ENV GEOATLAS_SENTINEL_DIR=/app/geodata/sentinel
ENV GEOATLAS_HYDROLOGY_DIR=/app/geodata/hydrology
ENV DUEL_DATA_DIR=/app/data
ENV ENVIRONMENT=production

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=45s --retries=3 CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/api/health', timeout=3).close()" || exit 1

CMD ["sh", "-c", "uvicorn server:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips=\"${FORWARDED_ALLOW_IPS:-127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16}\" --ws-ping-interval 20 --ws-ping-timeout 20"]
