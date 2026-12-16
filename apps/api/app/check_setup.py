"""Tries every value in .env that Phase 0 needs. Run it with: make doctor

It names the variable to check and why. It never prints a value.
"""

import sys
from collections.abc import Callable

import httpx
from pydantic import Field, SecretStr
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.config import MigrationSettings, Settings, SetupError, load
from app.db import check_database, explain_connection_error, make_engine


class _WebSettings(Settings):
    publishable_key: SecretStr = Field(alias="NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY")


def _signing_keys() -> str:
    settings = load(Settings)
    variable = "NEXT_PUBLIC_SUPABASE_URL"
    if not settings.supabase_url.startswith(("https://", "http://127.0.0.1", "http://localhost")):
        raise SetupError(f"{variable} should start with https:// and end with .supabase.co")
    try:
        response = httpx.get(f"{settings.token_issuer}/.well-known/jwks.json", timeout=10)
        keys = response.json()["keys"]
    except (httpx.HTTPError, httpx.InvalidURL):
        raise SetupError(f"Nothing answered at {variable}. Check it for typing mistakes.") from None
    except (ValueError, KeyError):
        raise SetupError(
            f"{variable} answered, but not like Supabase. Use the project URL with nothing after "
            ".supabase.co"
        ) from None
    if not any(key.get("alg") in {"ES256", "RS256"} for key in keys):
        raise SetupError(
            "Supabase still signs tokens with the legacy shared secret. Open JWT signing keys in "
            "the project settings and make an ES256 key the current one."
        )
    return "Signing keys found"


def _sign_in() -> str:
    settings = load(_WebSettings)
    key = settings.publishable_key.get_secret_value()
    variable = "NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY"
    if key.startswith("sb_secret_"):
        raise SetupError(
            f"{variable} holds the secret key, and this value is sent to every browser. Put the "
            "publishable key here, and replace the secret key in Supabase if the web app has run."
        )
    try:
        response = httpx.get(f"{settings.token_issuer}/settings", headers={"apikey": key})
    except (httpx.HTTPError, httpx.InvalidURL, UnicodeEncodeError):
        raise SetupError(f"Could not use {variable}. Copy it again.") from None
    if response.status_code != 200:
        raise SetupError(f"Supabase refused {variable}. Copy it again from Settings > API Keys.")
    if not response.json().get("mailer_autoconfirm"):
        return "Key accepted, but Confirm email is ON, so sign-up will wait for an email"
    return "Key accepted, and Confirm email is off"


def _owner_database() -> str:
    variable = "MIGRATION_DATABASE_URL"
    url = load(MigrationSettings).migration_database_url.get_secret_value()
    engine = make_engine(url, variable=variable, pool_size=1)
    try:
        with engine.connect() as connection:
            row = connection.execute(
                text(
                    "select current_user = 'spendpilot_app' as restricted, "
                    "exists(select from pg_roles where rolname = 'spendpilot_app') as ready"
                )
            ).one()
    except DBAPIError as error:
        raise SetupError(explain_connection_error(variable, error)) from None
    finally:
        engine.dispose()
    if row.restricted:
        raise SetupError(
            f"{variable} uses the restricted role. It needs the owner, whose user starts with "
            "postgres."
        )
    if not row.ready:
        raise SetupError(
            "The role spendpilot_app does not exist. Create it in the Supabase SQL Editor: see "
            "docs/PROGRESS.md, In Supabase, step 5."
        )
    return "Connected as the owner, and spendpilot_app exists"


def _app_database() -> str:
    url = load(Settings).database_url.get_secret_value()
    engine = make_engine(url, variable="DATABASE_URL", pool_size=1)
    try:
        check_database(engine)
    finally:
        engine.dispose()
    return "Connected as the restricted role, and the tables exist"


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("Supabase address", _signing_keys),
    ("Supabase sign-in", _sign_in),
    ("Owner database", _owner_database),
    ("App database", _app_database),
]


def main() -> None:
    failed = False
    for name, check in CHECKS:
        try:
            print(f"  ok    {name}: {check()}")
        except SetupError as problem:
            failed = True
            print(f"  FAIL  {name}: {problem}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
