"""Alembic entry point. Uses the same settings and models as the application."""

from alembic import context

from app.config import Settings
from app.db import make_engine
from app.models import Base

# Tests pass their own database URL. Otherwise the application's setting is used.
database_url = context.config.get_main_option("sqlalchemy.url") or Settings().database_url

with make_engine(database_url).connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
