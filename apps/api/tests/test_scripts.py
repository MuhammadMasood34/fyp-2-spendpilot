"""The scripts that handle .env: what they pass on, and what they print."""

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

SCRIPTS = Path(__file__).parents[3] / "scripts"


def load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_web_app_gets_only_public_variables(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text(
        "NEXT_PUBLIC_API_URL=http://localhost:8000\n"
        'DATABASE_URL="postgresql://s3cret"\n'
        "export OPENAI_API_KEY=s3cret\n"
        "# SOMETHING=s3cret\n"
    )
    web_env = load("web_env")
    shell = {"PATH": "/bin", "OPENAI_API_KEY": "s3cret-from-shell"}
    result = web_env.environment(web_env.read(env), shell)
    assert result == {"PATH": "/bin", "NEXT_PUBLIC_API_URL": "http://localhost:8000"}


def test_the_env_check_never_prints_a_value(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = tmp_path / ".env"
    env.write_text("DATABASE_URL=s3cret\nSUPABASE_SECRET_KEY=\nNEXT_PUBLIC_API_URL= # s3cret\n")
    assert load("check_env").main(["check_env", str(env)]) == 1
    printed = capsys.readouterr().out
    assert "s3cret" not in printed
    assert "set      DATABASE_URL" in printed
    assert "MISSING  SUPABASE_SECRET_KEY" in printed
    assert "MISSING  NEXT_PUBLIC_API_URL" in printed
