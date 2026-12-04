from alembic import context
from sqlalchemy import create_engine

from buycycle.config import Settings
from buycycle.core.db.engine import sqlite_url
from buycycle.core.db.models import Base

url = context.config.get_main_option("sqlalchemy.url") or sqlite_url(Settings().database_path)

if context.is_offline_mode():
    context.configure(url=url, target_metadata=Base.metadata, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    with create_engine(url).connect() as connection:
        context.configure(
            connection=connection, target_metadata=Base.metadata, render_as_batch=True
        )
        with context.begin_transaction():
            context.run_migrations()
