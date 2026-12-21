"""Export my data: every row is there, adds up, and can't run as a formula."""

import csv
import io
from typing import Any

import pytest

from app.export import Number, sheet
from tests.conftest import MakePerson, Person
from tests.desk import Desk
from tests.splitter import shares, split_charge
from tests.teller import STATEMENT, bring_in, charge_called, open_account, type_sample_rates


@pytest.fixture
def boss(owner: MakePerson) -> Person:
    return owner("Northstar Labs", "PKR")


def table(response: Any) -> list[dict[str, str]]:
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    return list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))


def test_text_cannot_run_as_a_formula_but_a_refund_is_a_number() -> None:
    text = sheet([["=1+1", Number("-10.50"), 'He said "hi"']])
    assert text == '\ufeff"\'=1+1",-10.50,"He said ""hi"""\r\n'


def test_a_receipt_that_is_not_saved_has_no_cost_yet(boss: Person, desk: Desk) -> None:
    desk.add_and_read(boss, "03-clifton-grill.jpg")
    (row,) = table(boss.get("/v1/export/receipts.csv"))
    assert row["Paid to"] == "Clifton Grill House"
    assert row["Status"] == "To check"
    assert row["Cost"] == ""
    assert (row["Original amount"], row["Original currency"]) == ("23650.00", "PKR")


def test_bank_payments_say_whether_they_have_a_receipt(boss: Person) -> None:
    bring_in(boss, open_account(boss), STATEMENT)
    type_sample_rates(boss)
    project = boss.post("/v1/projects", {"name": "Office"}).json()
    charge = charge_called(boss, "CLOUDHARBOR")
    split = split_charge(boss, charge["id"], shares((project["id"], 10_000)))
    assert split.status_code == 200, split.text
    rows = table(boss.get("/v1/export/bank.csv"))
    (cloud,) = [row for row in rows if "CLOUDHARBOR" in row["Bank text"]]
    assert cloud["Status"] == "Counted without a receipt"
    assert len(rows) > 1
    assert {row["Status"] for row in rows} <= {
        "Counted without a receipt",
        "No receipt",
        "Money in",
    }


def test_a_member_gets_only_their_own_receipts(boss: Person, desk: Desk, member_of: Any) -> None:
    desk.add_and_read(boss, "03-clifton-grill.jpg")
    member = member_of(boss)
    assert table(member.get("/v1/export/receipts.csv")) == []
    assert member.get("/v1/export/bank.csv").status_code == 403
