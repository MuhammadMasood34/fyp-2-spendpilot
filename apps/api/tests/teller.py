"""Imports statements and types rates the way an owner does."""

import json
from typing import Any

from tests.conftest import Person
from tests.desk import SAMPLES

STATEMENT = (SAMPLES / "bank-statement.csv").read_bytes()
RATE_DATES = ("2026-11-04", "2026-12-01", "2026-12-08")


def open_account(person: Person, currency: str = "PKR", name: str = "Company card") -> str:
    made = person.post("/v1/accounts", {"name": name, "currency": currency, "last4": "4242"})
    assert made.status_code == 201, made.text
    account_id: str = made.json()["id"]
    return account_id


def send(person: Person, step: str, account: str, file: bytes | str, mapping: Any = None) -> Any:
    content = file.encode() if isinstance(file, str) else file
    return person.request(
        "POST",
        f"/v1/statements/{step}",
        params={"account_id": account, "mapping": json.dumps(mapping) if mapping else ""},
        content=content,
        headers={"Content-Type": "text/csv"},
    )


def preview(person: Person, account: str, file: bytes | str, mapping: Any = None) -> Any:
    response = send(person, "preview", account, file, mapping)
    assert response.status_code == 200, response.text
    return response.json()


def bring_in(person: Person, account: str, file: bytes | str, mapping: Any = None) -> Any:
    """Preview, then import with the mapping the preview came back with."""
    mapping = preview(person, account, file, mapping)["mapping"]
    response = send(person, "import", account, file, mapping)
    assert response.status_code == 200, response.text
    return response.json()


def type_rate(person: Person, on: str, rate: str = "281.5", **more: Any) -> Any:
    body = {"on": on, "base": "USD", "quote": "PKR", "rate": rate, "source": "Sample data", **more}
    return person.post("/v1/fx-rates", body)


def type_sample_rates(person: Person, *, without: str = "") -> None:
    for day in RATE_DATES:
        if day != without:
            assert type_rate(person, day).status_code == 201


def charges(person: Person, query: str = "") -> Any:
    response = person.get(f"/v1/charges?limit=100{query}")
    assert response.status_code == 200, response.text
    return response.json()


def charge_called(person: Person, text: str, day: str = "") -> Any:
    (found,) = [
        item
        for item in charges(person)["items"]
        if text in item["description"] and item["posted_on"].endswith(day)
    ]
    return found


def document(person: Person, document_id: str) -> Any:
    response = person.get(f"/v1/documents/{document_id}")
    assert response.status_code == 200, response.text
    return response.json()


def confirm(person: Person, opened: Any, charge_id: str | None = None) -> Any:
    """Confirm the proposed charge, or the one given."""
    receipt = opened["receipt"]
    return person.post(
        "/v1/matches",
        {
            "receipt_id": receipt["id"],
            "charge_id": charge_id or opened["bank"]["match"]["charge"]["id"],
            "version": receipt["version"],
        },
    )
