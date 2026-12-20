import json
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.auth import TokenVerifier
from app.config import Settings, SetupError, deployment_user_ids
from app.errors import ApiError
from app.main import create_app
from tests.conftest import MakePerson, Signer, Urls


def ask(api: TestClient, token: str | None) -> Any:
    return api.get("/v1/me", headers={"Authorization": f"Bearer {token}"} if token else {})


def test_a_good_token_signs_you_in_and_remembers_you(api: TestClient, signer: Signer) -> None:
    claims = signer.claims(uuid4(), "Sana@Example.com")
    first = ask(api, signer.sign(claims))
    assert first.status_code == 200
    assert first.json()["email"] == "sana@example.com"
    assert first.json()["organizations"] == []
    assert ask(api, signer.sign(claims)).json()["id"] == first.json()["id"]


def test_no_token_is_refused(api: TestClient) -> None:
    response = ask(api, None)
    assert response.status_code == 401
    assert response.json() == {"code": "not_signed_in", "message": "Sign in to continue."}


def test_deployment_allowlist_also_checks_existing_accounts(
    api: TestClient, urls: Urls, signer: Signer, tmp_path: Path
) -> None:
    existing = signer.sign(signer.claims(uuid4(), "existing@example.com"))
    assert ask(api, existing).status_code == 200

    approved_id = uuid4()
    approved = signer.sign(signer.claims(approved_id, "approved@example.com"))
    allowlist = tmp_path / "approved-user-ids.txt"
    allowlist.write_text(f"# Reviewers\n{approved_id}\n", encoding="utf-8")
    settings = Settings(
        _env_file=None,
        database_url=SecretStr(urls.app),
        supabase_url=signer.url,
        supabase_secret_key=SecretStr("sb_secret_test"),
        deployment_user_ids_file=allowlist,
    )
    with TestClient(create_app(settings)) as restricted:
        assert ask(restricted, approved).status_code == 200
        denied = ask(restricted, existing)
        assert denied.status_code == 403
        assert denied.json()["code"] == "not_on_the_list"


def test_deployment_allowlist_fails_closed(tmp_path: Path) -> None:
    allowlist = tmp_path / "approved-user-ids.txt"
    with pytest.raises(SetupError, match="DEPLOYMENT_USER_IDS_FILE"):
        deployment_user_ids(allowlist)

    allowlist.write_text("invalid-id\n", encoding="utf-8")
    with pytest.raises(SetupError, match="DEPLOYMENT_USER_IDS_FILE"):
        deployment_user_ids(allowlist)

    allowlist.write_text("# No accounts approved\n", encoding="utf-8")
    assert deployment_user_ids(allowlist) == frozenset()


@pytest.mark.parametrize(
    "change",
    [
        {"exp": int(time.time()) - 60},
        {"aud": "other"},
        {"iss": "https://elsewhere.example/auth/v1"},
        {"role": "anon"},
        {"role": "service_role"},
        {"is_anonymous": True},
        {"email": ""},
        {"sub": "not-a-uuid"},
    ],
)
def test_a_signed_but_wrong_token_is_refused(
    api: TestClient, signer: Signer, change: dict[str, Any]
) -> None:
    token = signer.sign(signer.claims(uuid4(), "x@example.com", **change))
    assert ask(api, token).status_code == 401


@pytest.mark.parametrize("claim", ["exp", "sub", "aud", "iss"])
def test_a_token_missing_a_claim_is_refused(api: TestClient, signer: Signer, claim: str) -> None:
    claims = signer.claims(uuid4(), "x@example.com")
    del claims[claim]
    assert ask(api, signer.sign(claims)).status_code == 401


def test_a_token_from_another_key_is_refused(api: TestClient, signer: Signer) -> None:
    other = ec.generate_private_key(ec.SECP256R1())
    claims = signer.claims(uuid4(), "x@example.com")
    for kid in ("test", "unknown"):
        token = jwt.encode(claims, other, algorithm="ES256", headers={"kid": kid})
        assert ask(api, token).status_code == 401


def test_shared_secret_and_unsigned_tokens_are_refused(api: TestClient, signer: Signer) -> None:
    claims = signer.claims(uuid4(), "x@example.com")
    secret = jwt.encode(claims, "a-shared-secret-of-a-good-length!", algorithm="HS256")
    unsigned = jwt.encode(claims, "", algorithm="none")
    for token in (secret, unsigned, "rubbish", "a.b.c"):
        assert ask(api, token).status_code == 401


def test_when_the_keys_cannot_be_fetched_it_is_not_your_fault(signer: Signer) -> None:
    verifier = TokenVerifier("http://127.0.0.1:9/auth/v1")
    with pytest.raises(ApiError) as caught:
        verifier.verify(signer.sign(signer.claims(uuid4(), "x@example.com")))
    assert caught.value.status == 503


def test_a_changed_email_address_is_picked_up(api: TestClient, signer: Signer) -> None:
    auth_id = uuid4()
    ask(api, signer.sign(signer.claims(auth_id, "old@example.com")))
    after = ask(api, signer.sign(signer.claims(auth_id, "new@example.com")))
    assert after.json()["email"] == "new@example.com"


def test_only_the_web_app_may_call_from_a_browser(api: TestClient) -> None:
    def origin(url: str) -> str | None:
        response = api.options(
            "/v1/me", headers={"Origin": url, "Access-Control-Request-Method": "GET"}
        )
        allowed: str | None = response.headers.get("access-control-allow-origin")
        return allowed

    assert origin("http://localhost:3000") == "http://localhost:3000"
    assert origin("https://evil.example") is None


def test_health_needs_no_sign_in(api: TestClient) -> None:
    response = api.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}
    assert response.headers["x-content-type-options"] == "nosniff"


def test_errors_never_repeat_what_was_sent(person: MakePerson) -> None:
    secret = "4111111111111111"
    response = person().post("/v1/organizations", {"name": "x", "base_currency": secret})
    assert response.status_code == 422
    assert secret not in response.text
    assert set(response.json()) == {"code", "message", "field"}
    assert json.loads(response.text)["field"] == "base_currency"
