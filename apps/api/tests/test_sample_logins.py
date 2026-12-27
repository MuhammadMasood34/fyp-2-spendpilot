"""The sample people's logins: made or updated with the password from the setting, never logged."""

import json
import logging
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

from app.sample_people import PEOPLE, SignIns, sign_ins

PASSWORD = SecretStr(uuid4().hex)  # Made up for this test only.


def test_without_the_setting_there_are_no_logins() -> None:
    assert sign_ins("http://localhost", "key", None) is None
    assert sign_ins("http://localhost", "key", SecretStr("")) is None


def test_missing_logins_are_made_and_existing_ones_get_the_password() -> None:
    existing = str(uuid4())
    calls: list[tuple[str, str, dict[str, object]]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else {}
        calls.append((request.method, request.url.path, body))
        if request.method == "GET":
            return httpx.Response(200, json={"users": [{"id": existing, "email": PEOPLE[0].email}]})
        if request.method == "PUT":
            return httpx.Response(200, json={"id": existing})
        return httpx.Response(200, json={"id": str(uuid4())})

    found = SignIns("http://auth", "key", PASSWORD, httpx.MockTransport(answer)).ensure()
    assert set(found) == {person.email for person in PEOPLE}
    assert str(found[PEOPLE[0].email]) == existing
    assert [(method, path) for method, path, _ in calls] == [
        ("GET", "/auth/v1/admin/users"),
        ("PUT", f"/auth/v1/admin/users/{existing}"),
        ("POST", "/auth/v1/admin/users"),
        ("POST", "/auth/v1/admin/users"),
    ]
    for _, _, body in calls[1:]:
        assert body["password"] == PASSWORD.get_secret_value()
        assert body["email_confirm"] is True


def test_when_the_service_fails_the_company_is_still_made_and_nothing_secret_is_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text=request.content.decode() or "broken")

    with caplog.at_level(logging.WARNING):
        found = SignIns("http://auth", "key", PASSWORD, httpx.MockTransport(answer)).ensure()
    assert found == {}
    assert "sample logins were not set up" in caplog.text
    assert PASSWORD.get_secret_value() not in caplog.text
