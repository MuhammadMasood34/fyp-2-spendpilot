"""Money coming in on a bank statement is never spending; one proof file settles one payment."""

import pytest

from tests.conftest import MakePerson, Person
from tests.desk import SAMPLES, Desk
from tests.teller import bring_in, open_account

STATEMENT = """Date,Description,Debit (PKR),Credit (PKR)
05/12/2026,IBFT IN SOUK TRADERS 55120983,,22963.60
12/12/2026,PROFIT ON DEPOSIT,,412.35
14/12/2026,OFFICE INTERNET,18500,
"""
PROOF = "21-paynest-souk-paid.png"


@pytest.fixture
def boss(owner: MakePerson) -> Person:
    person = owner("Northstar Labs", "PKR")
    bring_in(person, open_account(person), STATEMENT)
    return person


def test_money_in_is_never_spending_nor_a_missing_receipt(boss: Person) -> None:
    home = boss.get("/v1/home?month=2026-12-01").json()
    assert home["spent"]["amount_minor"] == 0
    check = boss.get("/v1/bank-check").json()
    assert [row["name"] for row in check["missing"]] == ["Office Internet"]
    assert check["flags"] == []


def test_the_same_proof_twice_is_already_used(boss: Person, desk: Desk) -> None:
    project = boss.post("/v1/projects", {"name": "Souk Market"}).json()
    content = (SAMPLES / "fake-check" / PROOF).read_bytes()
    first = desk.add(boss, PROOF, content, kind="payment", project_id=project["id"])
    document_id = first.json()["document"]["id"]
    desk.read(boss, document_id, PROOF)
    assert boss.get(f"/v1/payments/{document_id}").json()["state"] == "arrived"
    again = desk.add(boss, PROOF, content, kind="payment", project_id=project["id"])
    assert again.status_code in (200, 201), again.text
    listed = boss.get("/v1/payments").json()["rows"]
    assert [row["state"] for row in listed].count("arrived") == 1, "one file settles one payment"
