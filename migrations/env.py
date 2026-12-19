"""Alembic entry point (connects alembic to our db and tells it how to execute migrations).

Migrations are plain SQL (op.execute), so there is no model metadata to compare."""
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

config = context.config
# `make migrate` sets up logging from alembic.ini. The tests run migrations inside their own process
# and turn this off (configure_logger=False), so the app's JSON logging is left exactly as it was.
if config.config_file_name and config.attributes.get("configure_logger", True):
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def database_url() -> str:
    # The tests pass the test database's URL in explicitly; otherwise use the service's DATABASE_URL.
    url = config.get_main_option("sqlalchemy.url")
    if not url:
        from app.config import get_settings

        url = get_settings().database_url
    # SQLAlchemy picks the driver from the URL scheme; we use psycopg 3, same as the app.
    return url.replace("postgresql://", "postgresql+psycopg://", 1)


def run_migrations() -> None:
    engine = create_engine(database_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        # transaction_per_migration: each migration commits on its own, so a failure leaves
        # the database at the last good revision instead of half-way through one.
        context.configure(connection=connection, transaction_per_migration=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    raise SystemExit("Offline (SQL script) mode is not supported; run against a database.")
run_migrations()
#this is the bridge between alembic and our db
