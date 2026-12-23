FROM python:3.12-slim AS base
WORKDIR /srv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY alembic.ini pyproject.toml ./
COPY migrations migrations
COPY app app
COPY evals evals
RUN useradd --create-home drivenow && mkdir logs && chown -R drivenow /srv/logs /srv/evals

# Used only by: docker compose run --rm tests
FROM base AS test
COPY requirements-dev.txt .
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY tests tests
USER drivenow
CMD ["pytest", "-p", "no:cacheprovider"]

FROM base AS app
USER drivenow
EXPOSE 8000
# Bring the schema up to date, add demo data if it is switched on, then serve.
CMD ["sh", "-c", "alembic upgrade head && python -m app.cli seed && exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 --no-access-log"]
