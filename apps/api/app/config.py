"""Settings from environment variables, or from the one .env file at the top of the repository.

Error messages name the variable and never include its value.
"""

import os
from decimal import Decimal
from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import Field, SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.reading.prices import PRICES

# The one .env file at the top of the repository, unless SPENDPILOT_ENV_FILE names another, as
# `make demo` does with demo/.env.demo for the local stack.
ENV_FILE = Path(
    os.environ.get("SPENDPILOT_ENV_FILE") or Path(__file__).resolve().parents[3] / ".env"
)


class SetupError(Exception):
    """Something in the configuration is missing or wrong. Safe to print."""


class _FromEnv(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_ignore_empty=True,
        extra="ignore",
        hide_input_in_errors=True,
        populate_by_name=True,
    )


class Settings(_FromEnv):
    """What the API and worker need. The owner's database URL is deliberately absent."""

    database_url: SecretStr = Field(alias="DATABASE_URL")
    supabase_url: str = Field(alias="NEXT_PUBLIC_SUPABASE_URL")
    supabase_secret_key: SecretStr = Field(alias="SUPABASE_SECRET_KEY")
    cors_origins: str = Field(default="http://localhost:3000", alias="CORS_ORIGINS")
    # Where exchange rates come from. Empty turns fetching off, as in tests.
    fx_rates_url: str = Field(default="https://api.frankfurter.dev", alias="FX_RATES_URL")
    # Where the browser reaches storage, when not at NEXT_PUBLIC_SUPABASE_URL. The demo gives
    # "/storage/v1": the web app's own address passes it on, so one address serves everything.
    storage_link_base: str | None = Field(default=None, alias="STORAGE_LINK_BASE")
    # When the app is shared by a public link (make share): a file of the only emails that may
    # join, one a line. No file lets anyone sign up, as on this Mac alone; an empty one, nobody new.
    sign_up_emails_file: Path | None = Field(default=None, alias="SIGN_UP_EMAILS_FILE")
    deployment_user_ids_file: Path | None = Field(default=None, alias="DEPLOYMENT_USER_IDS_FILE")
    # The Gmail inbox for receipts by email. Empty hides the address from the Receipts screen.
    mail_address: str | None = Field(default=None, alias="MAIL_ADDRESS")
    # The sample company's three made-up people sign in with this. Unset: they have no login.
    # Never written to a file or a log: make demo passes it on from the shell.
    sample_login_password: SecretStr | None = Field(default=None, alias="SAMPLE_LOGIN_PASSWORD")

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def token_issuer(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/auth/v1"


class ReaderSettings(_FromEnv):
    """What reading a document needs. Only the worker and make eval load these."""

    llm_provider: Literal["openai"] = Field(alias="LLM_PROVIDER")
    openai_api_key: SecretStr = Field(alias="OPENAI_API_KEY")
    reader_model: str = Field(alias="LLM_READER_MODEL")
    strong_model: str = Field(alias="LLM_STRONG_MODEL")
    monthly_limit_usd: Decimal = Field(alias="LLM_MONTHLY_LIMIT_USD", ge=0)
    # A file that counts every call made from this computer, and where to stop. The Makefile sets
    # both for development.
    ledger_file: Path | None = Field(default=None, alias="LLM_LEDGER_FILE")
    ledger_limit_usd: Decimal = Field(default=Decimal(0), alias="LLM_LEDGER_LIMIT_USD", ge=0)

    @field_validator("reader_model", "strong_model")
    @classmethod
    def _has_a_price(cls, name: str) -> str:
        if name not in PRICES:
            raise ValueError("Add this model's price to app/reading/prices.py first.")
        return name

    @property
    def monthly_limit_micros(self) -> int:
        return int(self.monthly_limit_usd * 1_000_000)

    @property
    def ledger_limit_micros(self) -> int:
        return int(self.ledger_limit_usd * 1_000_000)


class MailSettings(_FromEnv):
    """What receiving receipts by email needs. Only app/mail.py loads these."""

    mail_address: str = Field(alias="MAIL_ADDRESS")
    # A Gmail app password, never the account's own password.
    mail_app_password: SecretStr = Field(alias="MAIL_APP_PASSWORD")
    mail_host: str = Field(default="imap.gmail.com", alias="MAIL_HOST")


class MigrationSettings(_FromEnv):
    migration_database_url: SecretStr = Field(alias="MIGRATION_DATABASE_URL")


def load[T: _FromEnv](kind: type[T]) -> T:
    try:
        return kind()
    except ValidationError as error:
        names = ", ".join(sorted({str(item["loc"][0]) for item in error.errors()}))
        raise SetupError(
            f"Missing or invalid in .env: {names}. Run python3 scripts/check_env.py to see "
            "which variables are set."
        ) from None


def load_settings() -> Settings:
    return load(Settings)


def load_reader_settings() -> ReaderSettings:
    return load(ReaderSettings)


def load_mail_settings() -> MailSettings:
    return load(MailSettings)


def load_migration_settings() -> MigrationSettings:
    return load(MigrationSettings)


def allowed_emails(path: Path | None) -> frozenset[str] | None:
    """The emails that may sign up, or None when anyone may. Read each time: make share edits it."""
    if path is None or not path.is_file():
        return None
    lines = path.read_text(encoding="utf-8").splitlines()
    return frozenset(
        line.strip().lower() for line in lines if line.strip() and not line.startswith("#")
    )


def deployment_user_ids(path: Path | None) -> frozenset[UUID] | None:
    """Load the deployment's Supabase user IDs once, before the API starts."""
    if path is None:
        return None
    try:
        lines = (line.strip() for line in path.read_text(encoding="utf-8-sig").splitlines())
        return frozenset(UUID(line) for line in lines if line and not line.startswith("#"))
    except (OSError, ValueError):
        raise SetupError(
            "DEPLOYMENT_USER_IDS_FILE must be a readable file with one Supabase user ID per line."
        ) from None
