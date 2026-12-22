FROM python:3.12-slim

WORKDIR /srv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

COPY requirements.txt requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY alembic.ini pyproject.toml ./
COPY migrations migrations
COPY app app
COPY evals evals

RUN useradd --create-home drivenow && mkdir logs && chown drivenow logs
USER drivenow

EXPOSE 8000
# Bring the schema up to date, add demo data if it is switched on, then serve.
CMD ["sh", "-c", "alembic upgrade head && python -m app.cli seed && exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 --no-access-log"]
