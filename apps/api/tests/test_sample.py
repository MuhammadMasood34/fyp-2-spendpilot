"""The sample company: made-up data, kept apart, read from recorded answers, reset on request."""

from typing import Any
from uuid import UUID

import pytest

from app import sample
from tests.conftest import MakePerson, Person, Urls
from tests.test_reading import rows


@pytest.fixture(scope="module")
def visitor(person: MakePerson) -> Person:
    """Someone who opened the sample company. Made once: reading ten receipts takes a moment."""
    made = person()
    opened = made.post("/v1/sample")
    assert opened.status_code == 201, opened.text
    made.org_id = UUID(opened.json()["id"])
    return made


def test_it_is_clearly_a_sample_and_kept_apart(visitor: Person) -> None:
    listed = visitor.get("/v1/me").json()["organizations"]
    assert [(item["name"], item["is_sample"], item["role"]) for item in listed] == [
        ("Northstar Labs (sample)", True, "owner")
    ]
    again = visitor.post("/v1/sample")
    assert again.status_code == 200, "asking again opens the same one"
    assert again.json()["id"] == str(visitor.org_id)


def test_it_is_read_from_recorded_answers_without_the_demo_receipts(visitor: Person) -> None:
    inbox: list[Any] = []
    for done in ("false", "true"):
        inbox += visitor.get(f"/v1/documents?done={done}&limit=100").json()["items"]
    names = sorted(item["file_name"] for item in inbox)
    assert names == sorted(path.name for path in sample.receipts())
    assert "03-clifton-grill.jpg" not in names
    assert "05-zipway-ride-photo.jpg" not in names
    assert len(names) == 10
    assert {item["status"] for item in inbox} <= {"ready", "needs_review", "approved", "duplicate"}
    # The untrusted invoice was read as data, like any other.
    assert any(item["vendor_name"] == "Northgate Supplies" for item in inbox)


def test_it_keeps_its_made_up_rate_and_values_every_charge(visitor: Person) -> None:
    rates = visitor.get("/v1/fx-rates?limit=100").json()["items"]
    assert {(rate["rate"], rate["source"]) for rate in rates} == {("281.5", "Sample data")}
    charges = visitor.get("/v1/charges?limit=100").json()
    assert charges["waiting_for_rate"] == 0
    rows = sum(
        len((sample.SAMPLES / name).read_text().strip().splitlines()) - 1
        for name in (sample.STATEMENT, sample.HISTORY)
    )
    assert len(charges["items"]) == rows, "every row of both files but the titles"


def test_its_overview_opens_on_its_latest_month(visitor: Person) -> None:
    seen = visitor.get("/v1/overview").json()
    assert seen["month"] == "2026-12-01"
    assert seen["total"]["amount_minor"] > 0
    assert {project["name"] for project in seen["projects"]} == {
        "Harbor",
        "Fleetline",
        "Souk",
        "Internal",
    }


def test_your_own_company_can_never_be_reset(owner: MakePerson) -> None:
    boss = owner("Real Books Ltd", "USD")
    refused = boss.post("/v1/sample/reset")
    assert refused.status_code == 403
    assert refused.json()["code"] == "not_sample"


def test_a_member_cannot_reset_it(visitor: Person, member_of: Any) -> None:
    member = member_of(visitor)
    refused = member.post("/v1/sample/reset")
    assert refused.status_code == 403
    assert refused.json()["code"] == "no_permission"


def test_a_reset_starts_again_and_keeps_the_old_one_untouched(
    person: MakePerson, urls: Urls
) -> None:
    someone = person()
    first = someone.post("/v1/sample").json()
    someone.org_id = UUID(first["id"])
    reset = someone.post("/v1/sample/reset")
    assert reset.status_code == 201, reset.text
    assert reset.json()["id"] != first["id"]
    listed = someone.get("/v1/me").json()["organizations"]
    assert [item["id"] for item in listed] == [reset.json()["id"]]
    # Nothing was deleted, and the reset is in the old one's history.
    assert rows(urls, "select count(*) from documents where org_id = %s", first["id"]) == [(10,)]
    assert rows(
        urls,
        "select action from audit_events where org_id = %s and action = 'sample.reset'",
        first["id"],
    ) == [("sample.reset",)]
    again = someone.post("/v1/sample/reset")
    assert again.status_code == 409, "the old copy can't be reset twice"


def test_a_sample_receipt_is_read_again_from_its_recorded_answers(
    visitor: Person, urls: Urls
) -> None:
    """It has no job in the queue. Waiting a moment is normal; a long wait offers a replay."""
    inbox = visitor.get("/v1/documents?done=false&limit=100").json()["items"]
    chosen = next(item for item in inbox if item["file_name"] == "12-untrusted-invoice.pdf")
    document_id = chosen["id"]
    rows(
        urls,
        "update documents set status = 'uploaded', created_at = now() where id = %s returning id",
        document_id,
    )
    assert visitor.get(f"/v1/documents/{document_id}/events").json()["slow"] is False
    assert visitor.post(f"/v1/documents/{document_id}/retry").status_code == 409
    rows(
        urls,
        "update documents set created_at = now() - interval '31 seconds' "
        "where id = %s returning id",
        document_id,
    )
    assert visitor.get(f"/v1/documents/{document_id}/events").json()["slow"] is True
    again = visitor.post(f"/v1/documents/{document_id}/retry")
    assert again.status_code == 200, again.text
    assert rows(urls, "select id from procrastinate_jobs where lock = %s", document_id) == []
    read = visitor.get(f"/v1/documents/{document_id}").json()
    assert read["status"] != "uploaded"
    assert read["receipt"]["vendor"]["name"] == "Northgate Supplies"


def test_a_sample_receipt_can_be_approved_with_a_rule(visitor: Person) -> None:
    """The demo's step: Modelyard, split by its lines, always, approved."""
    inbox = visitor.get("/v1/documents?done=false&limit=100").json()["items"]
    found = [item for item in inbox if item["vendor_name"] == "Modelyard AI"]
    assert found, [item["vendor_name"] for item in inbox]
    document = visitor.get(f"/v1/documents/{found[0]['id']}").json()
    receipt = document["receipt"]
    splitting = document["bank"]["splitting"]
    lines = splitting["suggestion"]["lines"]
    approved = visitor.post(
        f"/v1/receipts/{receipt['id']}/approve",
        {
            "version": receipt["version"],
            "charge_id": splitting["charge_id"],
            "split": {
                "method": "by_line",
                "parts": [
                    {"project_id": line["project_id"], "weight": line["weight"]} for line in lines
                ],
            },
            "always": True,
        },
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"
