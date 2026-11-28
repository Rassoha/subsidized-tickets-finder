# Single image for all application services (api, bot, worker, beat).
# Playwright Chromium + its system libraries are installed here so the
# worker can render the protected airline sites; the api/bot containers
# just carry the extra ~400 MB unused.

FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers

WORKDIR /srv/app

COPY pyproject.toml ./
COPY app ./app
RUN pip install --no-cache-dir -e . playwright==1.65.2 \
    && playwright install --with-deps chromium

COPY alembic.ini ./
COPY alembic ./alembic
COPY scripts ./scripts
COPY migrations ./migrations

# Non-root runtime user (the Playwright cache dir must be writable).
RUN useradd -m appuser && chown -R appuser /srv/app /opt/pw-browsers
USER appuser

# Default: the REST API. Individual services override the command.
CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
