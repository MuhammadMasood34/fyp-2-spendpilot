"""Client invoices: one cost on one active invoice, cancelling frees it, and only money that arrived
in the bank pays one. A payment screenshot alone never does."""

from typing import Any

import pypdfium2 as pdfium  # type: ignore[import-untyped]
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.db import act_as
from tests.conftest import MakePerson, Person
from tests.desk import SAMPLES, Desk
from tests.teller import bring_in, open_account

# Two costs that come to Rs 22,963.60, the amount on the sample payment proof.
COSTS = """Date,Description,Debit (PKR),Credit (PKR)
13/12/2026,CODEVAULT TEAM,20876,
14/12/2026,PIXELBENCH SUBSCRIPTION,2087.60,
"""
# The bank shows the client's payment arrive.
MONEY_IN = """Date,Description,Debit (PKR),Credit (PKR)
05/12/2026,IBFT IN SOUK TRADERS 55120983,,22963.60
13/12/2026,OFFICE INTERNET,18500,
"""
PROOF = "21-paynest-souk-paid.png"
DECEMBER = "2026-12-01"


@pytest.fixture
def boss(owner: MakePerson) -> Person:
    return owner("Northstar Labs", "PKR")


@pytest.fixture
def project(boss: Person) -> Any:
    client = boss.post("/v1/clients", {"name": "Souk Traders"}).json()
    made = boss.post("/v1/projects", {"name": "Souk Market", "client_id": client["id"]}).json()
    bring_in(boss, open_account(boss), COSTS)
    for row in boss.get("/v1/bank-check").json()["missing"]:
        counted = boss.post(
            f"/v1/charges/{row['charge_id']}/no-receipt", {"project_id": made["id"]}
        )
        assert counted.status_code == 200, counted.text
    return made


def invoice(boss: Person, project: Any, fee: int = 0) -> Any:
    return boss.post(
        f"/v1/projects/{project['id']}/invoices", {"month": DECEMBER, "fee_percent": fee}
    )


def proof(boss: Person, desk: Desk, project: Any) -> str:
    content = (SAMPLES / "fake-check" / PROOF).read_bytes()
    added = desk.add(boss, PROOF, content, kind="payment", project_id=project["id"])
    assert added.status_code == 201, added.text
    document_id: str = added.json()["document"]["id"]
    desk.read(boss, document_id, PROOF)
    return document_id


def test_an_invoice_keeps_its_lines_and_takes_them_off_the_bill(boss: Person, project: Any) -> None:
    made = invoice(boss, project, fee=10)
    assert made.status_code == 201, made.text
    body = made.json()
    assert (body["label"], body["state"], len(body["lines"])) == ("INV-0001", "unpaid", 2)
    assert body["costs"]["amount_minor"] == 2_296_360
    assert body["total"]["amount_minor"] == 2_296_360 + 229_636
    bill = boss.get(f"/v1/projects/{project['id']}/bill?month={DECEMBER}").json()
    assert (bill["lines"], bill["on_invoice"]) == ([], 2)


def test_a_cost_is_on_only_one_active_invoice_and_cancelling_frees_it(
    boss: Person, project: Any
) -> None:
    first = invoice(boss, project).json()
    again = invoice(boss, project)
    assert again.status_code == 409
    assert again.json()["code"] == "nothing_to_bill"
    cancelled = boss.post(f"/v1/invoices/{first['id']}/cancel", {"version": first["version"]})
    assert cancelled.json()["state"] == "cancelled"
    second = invoice(boss, project)
    assert second.status_code == 201, second.text
    assert second.json()["label"] == "INV-0002"
    assert second.json()["total"] == first["total"]


def test_the_database_refuses_a_cost_on_two_active_invoices(
    boss: Person, project: Any, app_sessions: Any
) -> None:
    """Even code that skips the app's own check can't put one cost on two issued invoices."""
    first = invoice(boss, project).json()
    with (  # noqa: PT012 - the commit is what fails
        pytest.raises(DBAPIError, match="only one issued client statement"),
        app_sessions() as session,
        session.begin(),
    ):
        act_as(session, org_id=boss.org_id)
        made = session.scalar(
            text(
                "insert into client_statements (org_id, project_id, period, state, "
                "markup_bp, number) values (:org, :project, :period, 'issued', 0, 99) "
                "returning id"
            ),
            {"org": boss.org_id, "project": project["id"], "period": DECEMBER},
        )
        session.execute(
            text(
                "insert into client_statement_lines (org_id, statement_id, split_line_id) "
                "select org_id, :made, split_line_id from client_statement_lines "
                "where statement_id = :first"
            ),
            {"made": made, "first": first["id"]},
        )


def test_a_screenshot_never_pays_an_invoice_only_the_bank_does(
    boss: Person, project: Any, desk: Desk
) -> None:
    made = invoice(boss, project).json()
    document_id = proof(boss, desk, project)
    seen = boss.get(f"/v1/payments/{document_id}").json()
    assert seen["state"] == "waiting"  # the statement doesn't cover 4 December yet
    assert [(item["label"], item["suggested"]) for item in seen["invoices"]] == [("INV-0001", True)]
    linked = boss.post(f"/v1/payments/{document_id}/invoice", {"statement_id": made["id"]})
    assert linked.json()["invoice_label"] == "INV-0001"
    still = boss.get(f"/v1/projects/{project['id']}/invoices").json()
    assert (still["invoices"][0]["state"], still["invoices"][0]["paid"]["amount_minor"]) == (
        "unpaid",
        0,
    )
    assert still["client_paid"]["amount_minor"] == 0
    # The bank statement shows the money arrived.
    bring_in(boss, open_account(boss, name="Current account"), MONEY_IN)
    assert boss.get(f"/v1/payments/{document_id}").json()["state"] == "arrived"
    paid = boss.get(f"/v1/projects/{project['id']}/invoices").json()
    assert paid["invoices"][0]["state"] == "paid"
    assert paid["invoices"][0]["left"]["amount_minor"] == 0
    assert paid["client_paid"]["amount_minor"] == 2_296_360
    assert paid["spent"]["amount_minor"] == 2_296_360
    assert paid["left_after_purchases"]["amount_minor"] == 0


def test_the_pdf_holds_the_number_and_total(boss: Person, project: Any) -> None:
    made = invoice(boss, project).json()
    response = boss.get(f"/v1/invoices/{made['id']}/pdf")
    assert response.status_code == 200
    assert response.content.startswith(b"%PDF")
    document = pdfium.PdfDocument(response.content)
    words = document[0].get_textpage().get_text_range()
    assert "INV-0001" in words
    assert "Souk Traders" in words
    assert "22,963.60" in words


def test_another_company_cannot_see_or_touch_an_invoice(
    boss: Person, project: Any, owner: MakePerson, desk: Desk
) -> None:
    made = invoice(boss, project).json()
    document_id = proof(boss, desk, project)
    other = owner("Other Studio", "PKR")
    for method, path, body in (
        ("GET", f"/v1/projects/{project['id']}/invoices", None),
        ("POST", f"/v1/projects/{project['id']}/invoices", {"fee_percent": 0}),
        ("POST", f"/v1/invoices/{made['id']}/cancel", {"version": made["version"]}),
        ("GET", f"/v1/invoices/{made['id']}/pdf", None),
        ("POST", f"/v1/payments/{document_id}/invoice", {"statement_id": made["id"]}),
    ):
        response = other.request(method, path, json=body)
        assert response.status_code == 404, (method, path, response.text)
    # Their own payment can't be pointed at our invoice either.
    theirs = proof(other, desk, other.post("/v1/projects", {"name": "Mine"}).json())
    stolen = other.post(f"/v1/payments/{theirs}/invoice", {"statement_id": made["id"]})
    assert stolen.status_code == 404
    assert boss.get(f"/v1/invoices/{made['id']}/pdf").status_code == 200
