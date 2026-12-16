"""Alembic runs as the owner role, from MIGRATION_DATABASE_URL. The app never uses that role."""

import sys

from alembic import context
from sqlalchemy.exc import DBAPIError

from app.config import SetupError, load_migration_settings
from app.db import explain_connection_error, make_engine
from app.models import Base

VARIABLE = "MIGRATION_DATABASE_URL"


def database_url() -> str:
    given = context.config.attributes.get("database_url")
    if given is not None:
        return str(given)
    return load_migration_settings().migration_database_url.get_secret_value()


def run() -> None:
    engine = make_engine(database_url(), variable=VARIABLE, pool_size=1)
    try:
        connection = engine.connect()
    except DBAPIError as error:
        raise SetupError(explain_connection_error(VARIABLE, error)) from None
    with connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
            revision = context.get_context().get_current_revision()
    engine.dispose()
    if context.config.attributes.get("database_url") is None:
        print(f"The database is at migration {revision}.")


if context.is_offline_mode():
    sys.exit("Offline migrations are not supported. Run make migrate.")

try:
    run()
except SetupError as problem:
    if context.config.attributes.get("database_url") is not None:
        raise
    sys.exit(f"\n{problem}\n")
