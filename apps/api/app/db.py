"""Connections, and the settings that tell row-level security who is asking."""

import time
from uuid import UUID

from sqlalchemy import URL, Engine, create_engine, event, make_url, text
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.exc import ArgumentError, DBAPIError, DisconnectionError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import ConnectionPoolEntry

from app.config import SetupError

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}

# A connection used this recently is trusted. Asking "are you there?" costs a trip to the database,
# and the Inbox asks for progress every second.
TRUSTED_SECONDS = 30
# Notice a connection that died without a word, as when the computer slept, within about a minute,
# instead of waiting on it forever.
KEEPALIVES = {
    "keepalives": 1,
    "keepalives_idle": 30,
    "keepalives_interval": 10,
    "keepalives_count": 3,
}


def parse_url(raw: str, variable: str) -> URL:
    """Check the shape of a connection string. Errors never repeat any part of it."""
    if "[" in raw and "PASSWORD" in raw.upper():
        raise SetupError(
            f"{variable} still contains the password placeholder. Replace the part in square "
            "brackets, brackets included, with the real password."
        )
    try:
        url = make_url(raw)
    except (ArgumentError, ValueError):
        raise SetupError(
            f"{variable} is not a valid connection string. It should start with postgresql:// "
            "and the password should contain only letters and digits."
        ) from None
    if url.get_backend_name() not in {"postgresql", "postgres"} or not url.host:
        raise SetupError(
            f"{variable} is not a Postgres connection string. Copy it from Connect > Session "
            "pooler in Supabase."
        )
    if url.port == 6543:
        raise SetupError(
            f"{variable} uses port 6543, the transaction pooler. The job queue needs the session "
            "pooler: use port 5432."
        )
    url = url.set(drivername="postgresql+psycopg")
    if url.host not in LOCAL_HOSTS and "sslmode" not in url.query:
        url = url.update_query_dict({"sslmode": "require"})
    return url


def make_engine(raw: str, *, variable: str, pool_size: int = 5) -> Engine:
    """Keep one idle session while allowing up to pool_size concurrent checkouts."""
    engine = create_engine(
        parse_url(raw, variable),
        pool_size=1,
        max_overflow=pool_size - 1,
        connect_args={"connect_timeout": 10, **KEEPALIVES},
        hide_parameters=True,
    )

    @event.listens_for(engine, "checkin")
    def remember_when(_: object, record: ConnectionPoolEntry) -> None:
        record.info["used_at"] = time.monotonic()

    @event.listens_for(engine, "checkout")
    def check_if_idle(connection: DBAPIConnection, record: ConnectionPoolEntry, _: object) -> None:
        """Like pool_pre_ping, but only for a connection that has been idle for a while."""
        used_at = record.info.get("used_at")
        if used_at is None or time.monotonic() - used_at < TRUSTED_SECONDS:
            return
        try:
            connection.cursor().execute("select 1")
            connection.rollback()
        except Exception:
            raise DisconnectionError from None

    return engine


def make_sessions(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)


def explain_connection_error(variable: str, error: Exception) -> str:
    """Say what to check without quoting the driver, whose message can include the user and host."""
    original = getattr(error, "orig", None) or error
    message = str(original).lower()
    if "password authentication failed" in message or "wrong password" in message:
        why = "The password was refused. Check the password in it, and that it has no symbols."
    elif "tenant or user not found" in message or "enotfound" in message:
        why = (
            "The pooler does not know this user or project. The user part must be the role, a dot, "
            "then the project reference, and the host must be this project's own pooler."
        )
    elif "role" in message and "does not exist" in message:
        why = "The role in it does not exist. Create spendpilot_app in the Supabase SQL Editor."
    elif "resolve" in message or "name or service" in message or "nodename" in message:
        why = "The host name cannot be found. Copy the host again from Connect > Session pooler."
    elif "timeout" in message or "timed out" in message:
        why = (
            "The server did not answer. Check the host and port, and that the Supabase project is "
            "not paused."
        )
    elif "connection refused" in message:
        why = "Nothing is listening at that host and port. Check both."
    elif "database" in message and "does not exist" in message:
        why = "The database name at the end is wrong. On Supabase it is postgres."
    elif "max clients" in message or "too many connections" in message:
        why = "Every connection is in use. Stop other copies of the app and try again."
    elif "ssl" in message:
        why = "The secure connection failed. Check the host."
    else:
        why = "The connection failed for a reason this app does not recognize. Check every part."
    return f"Could not connect using {variable}. {why}"


_ROLE_CHECK = text("""
    select r.rolsuper or r.rolbypassrls as skips_security,
           to_regclass('public.projects') is not null
               and to_regclass('public.procrastinate_jobs') is not null as migrated,
           coalesce((
               select bool_or(pg_has_role(current_user, c.relowner, 'MEMBER'))
               from pg_class c
               where c.relnamespace = 'public'::regnamespace and c.relkind in ('r', 'p')
           ), false) as owns_tables
    from pg_roles r where r.rolname = current_user
""")


def check_database(engine: Engine, variable: str = "DATABASE_URL") -> None:
    """Refuse to run as a role that row-level security does not apply to."""
    try:
        with engine.connect() as connection:
            row = connection.execute(_ROLE_CHECK).one()
    except DBAPIError as error:
        raise SetupError(explain_connection_error(variable, error)) from None
    if row.skips_security or row.owns_tables:
        raise SetupError(
            f"{variable} connects as a role that bypasses row-level security, so organizations "
            "would not be kept apart. Use the spendpilot_app role here. The owner role belongs "
            "only in MIGRATION_DATABASE_URL."
        )
    if not row.migrated:
        raise SetupError("The database has no tables yet. Run make migrate.")


def act_as(
    session: Session,
    *,
    auth_id: UUID | None = None,
    user_id: UUID | None = None,
    org_id: UUID | None = None,
    invitation_hash: str | None = None,
) -> None:
    """Tell row-level security who is asking, until this transaction ends."""
    given = {
        name: str(value)
        for name, value in {
            "auth_id": auth_id,
            "user_id": user_id,
            "org_id": org_id,
            "invitation_hash": invitation_hash,
        }.items()
        if value is not None
    }
    if given:
        settings = ", ".join(f"set_config('app.{name}', :{name}, true)" for name in given)
        session.execute(text(f"select {settings}"), given)
