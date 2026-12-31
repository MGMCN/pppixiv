FROM python:3.12-slim

LABEL maintainer="MGMCN"
LABEL org.opencontainers.image.title="pppixiv"
LABEL org.opencontainers.image.description="Self-hosted Pixiv illustration browser and batch downloader"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=5000 \
    DOWNLOAD_DIR=/APP/Illusts \
    DATA_DIR=/APP/data \
    MAX_WORKERS=4 \
    UGOIRA_FORMAT=gif \
    LOG_LEVEL=INFO

WORKDIR /APP

COPY requirements.txt /APP/requirements.txt
RUN pip install --no-cache-dir -r /APP/requirements.txt

COPY . /APP
RUN mkdir -p /APP/Illusts /APP/data

EXPOSE 5000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import os, urllib.request; p = os.getenv('PORT', '5000'); urllib.request.urlopen(f'http://127.0.0.1:{p}/health', timeout=3)" || exit 1

# Single Gunicorn worker with threads preserves in-memory SSE task state and token refresh scheduling.
CMD ["sh", "-c", "gunicorn --workers 1 --threads 8 --timeout 120 --bind 0.0.0.0:${PORT:-5000} 'app.wsgi:create_app()'"]
