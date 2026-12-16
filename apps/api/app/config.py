"""Settings from environment variables, or from the one .env file at the top of the repository.

Error messages name the variable and never include its value.
"""

from pathlib import Path

from pydantic import Field, SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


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
    cors_origins: str = Field(default="http://localhost:3000", alias="CORS_ORIGINS")

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def token_issuer(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/auth/v1"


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


def load_migration_settings() -> MigrationSettings:
    return load(MigrationSettings)
