# syntax=docker/dockerfile:1
FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
RUN groupadd --system lms && useradd --system --gid lms --home /app lms \
 && mkdir -p /var/lib/lms/uploads /var/lib/lms/reports /var/lib/lms/models && chown -R lms:lms /var/lib/lms
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY alembic.ini pyproject.toml ./
COPY migrations ./migrations
COPY app ./app
USER lms
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health').status==200 else 1)"
# Override CMD for: Celery worker (celery -A app.controllers.tasks worker -Q default|ml),
# Celery Beat (celery -A app.controllers.tasks beat), migrations (alembic upgrade head && python -m app.seed roles).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*", "--no-server-header"]
