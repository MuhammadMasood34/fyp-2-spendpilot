"""Configuration mistakes: the message names the variable and never shows its value."""

import asyncio
from contextlib import ExitStack
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.pool import QueuePool

from app.config import MigrationSettings, ReaderSettings, Settings, SetupError, load_settings
from app.db import check_database, make_engine, parse_url
from app.jobs import make_queue
from tests.conftest import Urls


@pytest.mark.parametrize(
    ("url", "hint"),
    [
        ("postgresql://postgres:[YOUR-PASSWORD]@host.example:5432/postgres", "placeholder"),
        ("not a url s3cret", "postgresql://"),
        ("https://s3cret.supabase.co", "not a Postgres"),
        ("postgresql://u:s3cret@host.example:6543/postgres", "5432"),
    ],
)
def test_a_malformed_url_is_explained(url: str, hint: str) -> None:
    with pytest.raises(SetupError) as caught:
        parse_url(url, "DATABASE_URL")
    message = str(caught.value)
    assert "DATABASE_URL" in message
    assert hint in message
    assert "s3cret" not in message
    assert "host.example" not in message


def test_remote_databases_need_encryption() -> None:
    assert parse_url("postgresql://u:p@db.example:5432/x", "V").query["sslmode"] == "require"
    assert "sslmode" not in parse_url("postgresql://u:p@localhost:5432/x", "V").query


def test_busy_database_sessions_are_released_when_returned(urls: Urls) -> None:
    engine = make_engine(urls.app, variable="DATABASE_URL", pool_size=3)
    try:
        assert isinstance(engine.pool, QueuePool)
        with ExitStack() as active:
            sessions = [active.enter_context(engine.connect()) for _ in range(3)]
            backend_pids = {session.scalar(text("select pg_backend_pid()")) for session in sessions}
            assert len(backend_pids) == 3
        assert engine.pool.checkedin() == 1
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    ("change", "hint"),
    [
        (("app:app@", "app:s3cret@"), "password was refused"),
        (("/spendpilot_test", "/s3cret"), "database name"),
        (("127.0.0.1", "s3cret.invalid"), "host name cannot be found"),
    ],
)
def test_a_failed_connection_is_explained(urls: Urls, change: tuple[str, str], hint: str) -> None:
    engine = make_engine(urls.app.replace(*change), variable="DATABASE_URL", pool_size=1)
    with pytest.raises(SetupError) as caught:
        check_database(engine)
    engine.dispose()
    message = str(caught.value)
    assert "DATABASE_URL" in message
    assert hint in message
    assert "s3cret" not in message


def test_missing_variables_are_named(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in ("DATABASE_URL", "NEXT_PUBLIC_SUPABASE_URL", "SUPABASE_SECRET_KEY", "CORS_ORIGINS"):
        monkeypatch.delenv(name, raising=False)
    env = tmp_path / ".env"
    env.write_text("DATABASE_URL=\nNEXT_PUBLIC_SUPABASE_URL=\n")
    monkeypatch.setitem(Settings.model_config, "env_file", env)
    with pytest.raises(SetupError, match="DATABASE_URL, NEXT_PUBLIC_SUPABASE_URL, SUPABASE_SECRET"):
        load_settings()


def test_the_app_never_loads_the_owner_database_url() -> None:
    owner_only = {field.alias for field in MigrationSettings.model_fields.values()}
    assert owner_only == {"MIGRATION_DATABASE_URL"}
    assert not owner_only & {field.alias for field in Settings.model_fields.values()}


def test_settings_do_not_show_secrets() -> None:
    settings = Settings(
        _env_file=None,
        database_url=SecretStr("postgresql://u:s3cret@h/d"),
        supabase_url="u",
        supabase_secret_key=SecretStr("sb_s3cret"),
    )
    assert "s3cret" not in repr(settings)
    reading = ReaderSettings(
        _env_file=None,
        llm_provider="openai",
        openai_api_key=SecretStr("sk-s3cret"),
        reader_model="gpt-6-luna",
        strong_model="gpt-6.1-terra",
        monthly_limit_usd=Decimal(5),
    )
    assert "s3cret" not in repr(reading)


def test_the_worker_runs_a_job_as_the_restricted_role(urls: Urls) -> None:
    async def run() -> int:
        app = make_queue(urls.app)
        async with app.open_async():
            job = await app.configure_task("system:ping").defer_async(note="hello")
            await app.run_worker_async(
                queues=["default"], wait=False, install_signal_handlers=False
            )
            return job

    job = asyncio.run(run())
    with psycopg.connect(urls.admin) as connection:
        row = connection.execute(
            "select status::text, attempts from procrastinate_jobs where id = %s", [job]
        ).fetchone()
    assert row == ("succeeded", 1)
