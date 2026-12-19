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
    assert "01-cloudharbor-dec.pdf" not in names
    assert len(names) == 6
    # A person saved each of them, as on the Receipts screen.
    assert {item["status"] for item in inbox} == {"approved"}


def test_it_keeps_its_made_up_rate_and_values_every_charge(visitor: Person) -> None:
    rates = visitor.get("/v1/fx-rates?limit=100").json()["items"]
    assert {(rate["rate"], rate["source"]) for rate in rates} == {("281.5", "Sample data")}
    charges = visitor.get("/v1/charges?limit=100").json()
    assert charges["waiting_for_rate"] == 0
    rows = len((sample.SAMPLES / sample.STATEMENT).read_text().strip().splitlines()) - 1
    cash = 1  # the tea, paid in cash
    assert len(charges["items"]) == rows + cash, "every row of the file but the titles"


def test_its_overview_opens_on_its_latest_month(visitor: Person) -> None:
    seen = visitor.get("/v1/overview").json()
    assert seen["month"] == "2026-12-01"
    assert seen["total"]["amount_minor"] > 0
    assert {project["name"] for project in seen["projects"]} == {
        "Harbor Clinics",
        "Fleetline",
        "Souk Market",
        "Our office",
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
    assert rows(urls, "select count(*) from documents where org_id = %s", first["id"]) == [(6,)]
    assert rows(
        urls,
        "select action from audit_events where org_id = %s and action = 'sample.reset'",
        first["id"],
    ) == [("sample.reset",)]
    again = someone.post("/v1/sample/reset")
    assert again.status_code == 409, "the old copy can't be reset twice"


def test_only_three_bank_payments_have_no_receipt_besides_the_demo_ones(visitor: Person) -> None:
    check = visitor.get("/v1/bank-check").json()
    missing = sorted(row["name"] for row in check["missing"])
    assert missing == [
        "Clifton Grill",
        "Cloudharbor",
        "Codevault Team",
        "Office Internet",
        "Vidcall Pro",
    ]
    assert check["found"] == []
