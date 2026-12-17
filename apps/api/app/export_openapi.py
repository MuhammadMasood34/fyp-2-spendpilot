"""Print the API description, for generating the TypeScript client. Needs no .env."""

import json

from pydantic import SecretStr

from app.config import Settings
from app.main import create_app


def main() -> None:
    settings = Settings(
        _env_file=None,
        database_url=SecretStr("postgresql://none@localhost/none"),
        supabase_url="http://localhost",
        supabase_secret_key=SecretStr("none"),
    )
    print(json.dumps(create_app(settings).openapi(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
