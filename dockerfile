# Build from the repository root:
#   docker build -f dockerfile -t deadlinex-backend .
# Run with runtime configuration (do not bake secrets into this image):
#   docker run -p 8080:8080 deadlinex-backend

FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    UPLOAD_DIR=/data/uploads \
    MODEL_DIR=/data/models

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# Install pinned dependencies separately to preserve Docker layer caching.
COPY backend/requirements.txt ./requirements.txt
RUN python -m pip install --upgrade pip \
    && python -m pip install -r requirements.txt \
    && python -m pip check

COPY backend/requirements-ml.txt ./requirements-ml.txt
RUN python -m pip install -r requirements-ml.txt

# Copy the application package.
COPY backend/app/ ./app/
COPY backend/scripts/ ./scripts/

# Copy Alembic configuration and database migrations.
COPY backend/alembic.ini ./alembic.ini
COPY backend/migrations/ ./migrations/

# Run the API as an unprivileged user. /data keeps uploads, reports and trained models.
RUN groupadd --system app \
    && useradd --system --gid app --home-dir /app app \
    && mkdir -p /data/uploads /data/models \
    && chown -R app:app /app /data
USER app

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.getenv('PORT', '8080') + '/api/health', timeout=4)"

# Render forwards the outer quotes of the original Docker Command to sh -c.
# Recognize that exact override and the default API command. Pass other
# commands (including the Compose worker) through without re-parsing them.
COPY <<'EOF' /usr/local/bin/docker-entrypoint.sh
#!/bin/sh
set -e
if [ "${RENDER_SERVICE_TYPE:-}" = web ]; then
    api='uvicorn app.main:app --host 0.0.0.0 --port 8080'
    case "$*" in
        "$api"|"/bin/sh -c \"alembic upgrade head && exec $api\"")
            python -m app.deploy  # migrations, and the first administrator in an empty database
            exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8080}"
            ;;
    esac
fi
exec "$@"
EOF

ENTRYPOINT ["/bin/sh", "/usr/local/bin/docker-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
