"""Tests run against a throwaway Postgres in Docker, set up the way Supabase is.

The owner role is not a superuser, the app role is restricted, and Supabase's browser roles exist
with their usual default access. Nothing here reads .env.
"""

import json
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

import jwt
import psycopg
import pytest
from alembic import command
from alembic.config import Config
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db import make_engine, make_sessions
from app.main import create_app

if TYPE_CHECKING:
    from tests.desk import Desk

API = Path(__file__).parents[1]
IMAGE = "postgres:17-alpine"


@dataclass(frozen=True)
class Urls:
    admin: str
    owner: str
    app: str


def _docker(*args: str) -> str:
    return subprocess.run(["docker", *args], check=True, capture_output=True, text=True).stdout


def migrate(owner_url: str, revision: str = "head", *, down: bool = False) -> None:
    config = Config(str(API / "alembic.ini"))
    config.attributes["database_url"] = owner_url
    (command.downgrade if down else command.upgrade)(config, revision)


def prepare_database(admin_url: str, name: str) -> Urls:
    """Create an empty database owned by a role like Supabase's postgres."""
    with psycopg.connect(admin_url, autocommit=True) as connection:
        for role, options in (
            ("spendpilot_owner", "login createrole password 'owner'"),
            ("spendpilot_app", "login password 'app'"),
            ("anon", "nologin"),
            ("authenticated", "nologin"),
            ("service_role", "nologin bypassrls"),
        ):
            if not connection.execute(
                "select 1 from pg_roles where rolname = %s", [role]
            ).fetchone():
                connection.execute(f"create role {role} {options}".encode())
        connection.execute(f"create database {name} owner spendpilot_owner".encode())
    base, _, _ = admin_url.rpartition("/")
    host = base.partition("@")[2]
    with psycopg.connect(f"{base}/{name}", autocommit=True) as connection:
        connection.execute("grant all on schema public to spendpilot_owner")
        for kind in ("tables", "sequences"):
            connection.execute(
                "alter default privileges for role spendpilot_owner in schema public "
                f"grant all on {kind} to anon, authenticated, service_role".encode()
            )
    return Urls(
        admin=f"{base}/{name}",
        owner=f"postgresql://spendpilot_owner:owner@{host}/{name}",
        app=f"postgresql://spendpilot_app:app@{host}/{name}",
    )


@pytest.fixture(scope="session")
def admin_url() -> Iterator[str]:
    container = _docker(
        "run", "--detach", "--rm", "--publish", "127.0.0.1::5432",
        "--env", "POSTGRES_PASSWORD=admin", "--tmpfs", "/var/lib/postgresql/data",
        "--label", "spendpilot=tests", IMAGE, "-c", "fsync=off",
    ).strip()  # fmt: skip
    try:
        port = _docker("port", container, "5432/tcp").strip().rpartition(":")[2]
        url = f"postgresql://postgres:admin@127.0.0.1:{port}/postgres"
        deadline = time.monotonic() + 60
        while True:
            try:
                psycopg.connect(url, connect_timeout=2).close()
                break
            except psycopg.OperationalError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.2)
        yield url
    finally:
        _docker("stop", "--time", "1", container)


@pytest.fixture(scope="session")
def urls(admin_url: str) -> Urls:
    made = prepare_database(admin_url, "spendpilot_test")
    migrate(made.owner)
    return made


@pytest.fixture(scope="session")
def app_engine(urls: Urls) -> Iterator[Engine]:
    engine = make_engine(urls.app, variable="DATABASE_URL")
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def app_sessions(app_engine: Engine) -> sessionmaker[Session]:
    """Sessions as the restricted role, with nothing set about who is asking."""
    return make_sessions(app_engine)


SECRET_KEY = "sb_secret_test"


class Signer:
    """Stands in for Supabase: signs tokens, serves the public key, and keeps files.

    files holds what is in the private bucket, by path.
    """

    def __init__(self) -> None:
        self.key = ec.generate_private_key(ec.SECP256R1())
        public = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(self.key.public_key()))
        body = json.dumps(
            {"keys": [{**public, "kid": "test", "use": "sig", "alg": "ES256"}]}
        ).encode()
        files: dict[str, bytes] = {}
        self.files = files
        objects = "/storage/v1/object"

        class Handler(BaseHTTPRequestHandler):
            def answer(self, status: int, content: bytes = b"{}") -> None:
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)

            def sent(self) -> bytes:
                return self.rfile.read(int(self.headers.get("Content-Length", 0)))

            def trusted(self) -> bool:
                return self.headers.get("apikey") == SECRET_KEY

            def do_GET(self) -> None:
                path = self.path.removeprefix(f"{objects}/receipts/")
                if self.path == "/auth/v1/.well-known/jwks.json":
                    self.answer(200, body)
                elif path in files and self.trusted():
                    self.answer(200, files[path])
                else:
                    self.answer(404)

            def do_POST(self) -> None:
                sent = self.sent()
                if not self.trusted():
                    self.answer(403)
                elif self.path.startswith(f"{objects}/upload/sign/receipts/"):
                    url = self.path.removeprefix("/storage/v1") + "?token=signed"
                    self.answer(200, json.dumps({"url": url}).encode())
                elif self.path == f"{objects}/sign/receipts":
                    asked = json.loads(sent)
                    links = [
                        {"path": path, "signedURL": f"/object/sign/receipts/{path}?token=signed"}
                        if path in files
                        else {"path": path, "signedURL": None}
                        for path in asked["paths"]
                    ]
                    self.answer(200, json.dumps(links).encode())
                else:
                    files[self.path.removeprefix(f"{objects}/receipts/")] = sent
                    self.answer(200)

            def do_PUT(self) -> None:
                """The browser's upload: no key, only the link it was given."""
                path, _, token = self.path.partition("?token=")
                sent = self.sent()
                if token == "signed":
                    files[path.removeprefix(f"{objects}/upload/sign/receipts/")] = sent
                self.answer(200 if token == "signed" else 403)

            def do_DELETE(self) -> None:
                for path in json.loads(self.sent())["prefixes"]:
                    files.pop(path, None)
                self.answer(200)

            def log_message(self, format: str, *args: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def claims(self, auth_id: UUID, email: str, /, **changes: Any) -> dict[str, Any]:
        now = int(time.time())
        return {
            "sub": str(auth_id),
            "email": email,
            "role": "authenticated",
            "aud": "authenticated",
            "iss": f"{self.url}/auth/v1",
            "iat": now,
            "exp": now + 3600,
            "user_metadata": {"name": "Test Person"},
            **changes,
        }

    def sign(self, claims: dict[str, Any]) -> str:
        return jwt.encode(claims, self.key, algorithm="ES256", headers={"kid": "test"})


@pytest.fixture(scope="session")
def signer() -> Iterator[Signer]:
    made = Signer()
    yield made
    made.server.shutdown()
    made.server.server_close()


def make_api_client(urls: Urls, signer: Signer) -> TestClient:
    settings = Settings(
        _env_file=None,
        database_url=SecretStr(urls.app),
        supabase_url=signer.url,
        supabase_secret_key=SecretStr(SECRET_KEY),
        cors_origins="http://localhost:3000",
        # Tests never call the rate service. A test that needs rates gives the app a fake source.
        fx_rates_url="",
    )
    return TestClient(create_app(settings))


@pytest.fixture(scope="session")
def api(urls: Urls, signer: Signer) -> Iterator[TestClient]:
    with make_api_client(urls, signer) as client:
        yield client


@dataclass
class Person:
    api: TestClient
    email: str
    auth_id: UUID
    token: str
    org_id: UUID | None = None

    def request(self, method: str, path: str, **options: Any) -> Any:
        headers = {"Authorization": f"Bearer {self.token}", **options.pop("headers", {})}
        if self.org_id is not None:
            headers.setdefault("X-Org-Id", str(self.org_id))
        return self.api.request(method, path, headers=headers, **options)

    def get(self, path: str, **options: Any) -> Any:
        return self.request("GET", path, **options)

    def post(self, path: str, json: Any = None, **options: Any) -> Any:
        return self.request("POST", path, json=json, **options)

    def patch(self, path: str, json: Any = None, **options: Any) -> Any:
        return self.request("PATCH", path, json=json, **options)


type MakePerson = Callable[..., Person]


@pytest.fixture(scope="session")
def person(api: TestClient, signer: Signer) -> MakePerson:
    """A signed-in person with no organization."""

    def make(email: str | None = None) -> Person:
        auth_id = uuid4()
        email = email or f"{auth_id.hex[:12]}@example.com"
        return Person(api, email, auth_id, signer.sign(signer.claims(auth_id, email)))

    return make


@pytest.fixture(scope="session")
def owner(person: MakePerson) -> MakePerson:
    """A signed-in person who has just created an organization."""

    def make(name: str = "Northstar Labs", currency: str = "USD") -> Person:
        made = person()
        response = made.post(
            "/v1/organizations",
            {"name": name, "base_currency": currency, "timezone": "Asia/Karachi"},
        )
        assert response.status_code == 201, response.text
        made.org_id = UUID(response.json()["id"])
        return made

    return make


def invite(boss: Person, email: str, role: str = "member") -> Any:
    response = boss.post("/v1/invitations", {"email": email, "role": role})
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture(scope="session")
def member_of(person: MakePerson) -> Callable[[Person], Person]:
    """Someone who joined an existing organization as a member."""

    def make(boss: Person) -> Person:
        made = person()
        token = invite(boss, made.email)["token"]
        response = made.post("/v1/invitations/accept", {"token": token})
        assert response.status_code == 200, response.text
        made.org_id = boss.org_id
        return made

    return make


@pytest.fixture
def desk(
    signer: Signer, app_sessions: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> "Desk":
    """Adds and reads sample receipts. The date is fixed, because the samples will grow old."""
    from tests.desk import Desk

    monkeypatch.setattr("app.reading.job.today_in", lambda *_: date(2026, 12, 17))
    return Desk(signer, app_sessions)
