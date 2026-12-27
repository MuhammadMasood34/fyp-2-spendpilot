"""Correcting a receipt before saving: a handwritten 6 read as a 1 is fixed by a person, and the
corrected value is what the bank match, the receipt check and the history use."""

from typing import Any

import httpx2
import pytest
from sqlalchemy import text

from app.db import act_as
from tests.conftest import MakePerson, Person
from tests.desk import Desk, answer
from tests.teller import bring_in, open_account

RIDE = "04-zipway-ride.pdf"
STATEMENT = """Date,Description,Debit (PKR),Credit (PKR)
09/12/2026,ZIPWAY RIDES KHI,3850,
14/12/2026,PROFIT ON DEPOSIT,,412.35
"""


def misread_year(form: dict[str, Any]) -> None:
    """The model read 2021, and said it wasn't sure of the date."""
    form["issued_on"] = "2021-12-09"
    for note in form["notes"]:
        if note["field"] == "issued_on":
            note["legible"] = "partly"


@pytest.fixture
def boss(owner: MakePerson) -> Person:
    person = owner("Northstar Labs", "PKR")
    bring_in(person, open_account(person), STATEMENT)
    return person


@pytest.fixture
def project(boss: Person) -> Any:
    return boss.post("/v1/projects", {"name": "Fleetline"}).json()


def read(boss: Person, desk: Desk) -> str:
    added = desk.add(boss, RIDE)
    assert added.status_code == 201, added.text
    document_id: str = added.json()["document"]["id"]
    desk.read(boss, document_id, RIDE, change=misread_year)
    return document_id


def view(boss: Person, document_id: str) -> Any:
    found = boss.get(f"/v1/documents/{document_id}/plain")
    assert found.status_code == 200, found.text
    return found.json()


def fix(boss: Person, document_id: str, **values: Any) -> Any:
    now = view(boss, document_id)
    done = boss.patch(f"/v1/receipts/{now['receipt_id']}", {"version": now["version"], **values})
    assert done.status_code == 200, done.text
    return view(boss, document_id)


def save(boss: Person, document_id: str, project: Any) -> Any:
    now = view(boss, document_id)
    return boss.post(
        f"/v1/receipts/{now['receipt_id']}/save",
        {
            "version": now["version"],
            "shares": [{"project_id": project["id"], "share_bp": 10_000}],
            "equal": True,
            "charge_id": now["charge_id"],
        },
    )


def charge_id(boss: Person) -> str:
    (row,) = [row for row in boss.get("/v1/bank-check").json()["missing"]]
    found: str = row["charge_id"]
    return found


def test_a_corrected_date_is_used_for_bank_matching(boss: Person, desk: Desk) -> None:
    bank_payment = charge_id(boss)
    document_id = read(boss, desk)
    before = view(boss, document_id)
    assert before["on"] == "2021-12-09"
    assert before["charge_id"] is None, "five years away, the bank payment can't be this receipt"
    after = fix(boss, document_id, issued_on="2026-12-09")
    assert after["on"] == "2026-12-09"
    assert after["payment"] == "bank"
    assert after["charge_id"] == bank_payment


def test_the_receipt_check_asks_about_a_year_long_ago_and_stops_after_the_fix(
    boss: Person, desk: Desk
) -> None:
    document_id = read(boss, desk)
    words = [reason["words"] for reason in view(boss, document_id)["check"]["reasons"]]
    assert any("more than a year before" in said for said in words), words
    after = fix(boss, document_id, issued_on="2026-12-09")
    assert not any("more than a year" in reason["words"] for reason in after["check"]["reasons"])


def test_save_waits_until_every_unsure_field_is_confirmed_or_changed(
    boss: Person, desk: Desk, project: Any
) -> None:
    document_id = read(boss, desk)
    before = view(boss, document_id)
    assert before["unsure"] == ["issued_on"]
    assert before["can_save"] is False
    refused = save(boss, document_id, project)
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "not_ready"
    # "It's right": the same value sent back settles the field.
    after = fix(boss, document_id, issued_on="2021-12-09")
    assert after["unsure"] == []
    assert after["can_save"] is True
    assert save(boss, document_id, project).status_code == 200


def test_the_history_keeps_the_ai_value_and_the_new_one(
    boss: Person, desk: Desk, app_sessions: Any
) -> None:
    document_id = read(boss, desk)
    fix(boss, document_id, issued_on="2026-12-09")
    history = [item["what"] for item in boss.get("/v1/team").json()["history"]]
    assert (
        "changed the date from 9 Dec 2021 (as the AI read it) to 9 Dec 2026 "
        "on the Zipway Rides receipt"
    ) in history
    with app_sessions() as session, session.begin():
        act_as(session, org_id=boss.org_id)
        changes, actor, at = session.execute(
            text(
                "select after->'changes', actor_id, created_at from audit_events "
                "where action = 'receipt.updated' order by created_at desc limit 1"
            )
        ).one()
        kept = session.scalars(
            text(
                "select fields->>'issued_on' from extractions "
                "where document_id = :document and provider <> 'person' order by version"
            ),
            {"document": document_id},
        ).all()
    assert changes == [
        {"field": "issued_on", "ai": "2021-12-09", "before": "2021-12-09", "after": "2026-12-09"}
    ]
    assert str(actor) == boss.get("/v1/me").json()["id"]
    assert at is not None
    assert kept, "the AI's own reading is kept"
    assert set(kept) == {"2021-12-09"}, "the AI's own reading is never overwritten"


def test_a_saved_receipt_on_an_issued_invoice_cannot_be_changed(
    boss: Person, desk: Desk, project: Any
) -> None:
    client = boss.post("/v1/clients", {"name": "Fleetline Logistics"}).json()
    billed = boss.patch(
        f"/v1/projects/{project['id']}", {"client_id": client["id"], "version": project["version"]}
    )
    assert billed.status_code == 200, billed.text
    document_id = read(boss, desk)
    fix(boss, document_id, issued_on="2026-12-09")
    assert save(boss, document_id, project).status_code == 200
    saved = view(boss, document_id)
    assert saved["locked"] is None, "a saved receipt can be opened for changes"
    made = boss.post(
        f"/v1/projects/{project['id']}/invoices", {"month": "2026-12-01", "fee_percent": 0}
    )
    assert made.status_code in (200, 201), made.text
    locked = view(boss, document_id)
    assert locked["locked"]
    assert "INV-0001" in locked["locked"]
    reopen = boss.post(
        f"/v1/receipts/{locked['receipt_id']}/approve/undo", {"version": locked["version"]}
    )
    assert reopen.status_code == 409, reopen.text
    edit = boss.patch(
        f"/v1/receipts/{locked['receipt_id']}",
        {"version": locked["version"], "issued_on": "2026-12-10"},
    )
    assert edit.status_code == 409, edit.text
    assert view(boss, document_id)["on"] == "2026-12-09"


def test_a_saved_receipt_can_be_opened_changed_and_saved_again(
    boss: Person, desk: Desk, project: Any
) -> None:
    document_id = read(boss, desk)
    fix(boss, document_id, issued_on="2026-12-09")
    assert save(boss, document_id, project).status_code == 200
    saved = view(boss, document_id)
    reopen = boss.post(
        f"/v1/receipts/{saved['receipt_id']}/approve/undo", {"version": saved["version"]}
    )
    assert reopen.status_code == 200, reopen.text
    again = fix(boss, document_id, total={"amount_minor": 385_000, "currency": "PKR"})
    assert again["state"] == "check"
    assert again["can_save"] is True
    assert save(boss, document_id, project).status_code == 200
    assert view(boss, document_id)["state"] == "done"


def test_not_a_receipt_puts_it_away_and_frees_the_bank_payment(boss: Person, desk: Desk) -> None:
    bank_payment = charge_id(boss)
    document_id = read(boss, desk)
    assert fix(boss, document_id, issued_on="2026-12-09")["charge_id"] == bank_payment
    put_away = boss.post(f"/v1/documents/{document_id}/reject")
    assert put_away.status_code == 200, put_away.text
    assert put_away.json()["status"] == "rejected"
    assert charge_id(boss) == bank_payment, "the bank payment is without a receipt again"
    listed = boss.get("/v1/receipt-list").json()
    assert document_id not in [row.get("document_id") for row in listed["to_check"]]
    history = [item["what"] for item in boss.get("/v1/team").json()["history"]]
    assert "set aside a receipt from Zipway Rides" in history


def test_read_again_asks_only_the_stronger_model_once(boss: Person, desk: Desk) -> None:
    document_id = read(boss, desk)
    assert view(boss, document_id)["can_read_again"] is True
    asked = boss.post(f"/v1/documents/{document_id}/read-again")
    assert asked.status_code == 200, asked.text
    assert view(boss, document_id)["state"] == "reading"
    desk.requests.clear()
    desk.read(boss, document_id, RIDE, attempt=2, strong=True)
    models = {request["model"] for request in desk.requests if "text" in request}
    assert models <= {"gpt-6.1-terra"}, models
    now = view(boss, document_id)
    assert now["on"] == "2026-12-09", "the stronger model read the year right"
    assert now["can_read_again"] is False
    twice = boss.post(f"/v1/documents/{document_id}/read-again")
    assert twice.status_code == 409
    assert twice.json()["code"] == "cannot_read_again"


def test_read_again_never_replaces_a_persons_correction(boss: Person, desk: Desk) -> None:
    document_id = read(boss, desk)
    fix(boss, document_id, issued_on="2026-12-08")
    assert view(boss, document_id)["can_read_again"] is False
    refused = boss.post(f"/v1/documents/{document_id}/read-again")
    assert refused.status_code == 409
    assert "already changed" in refused.json()["message"]
    assert view(boss, document_id)["on"] == "2026-12-08"


def test_a_failed_read_again_keeps_the_first_reading(boss: Person, desk: Desk) -> None:
    document_id = read(boss, desk)
    assert boss.post(f"/v1/documents/{document_id}/read-again").status_code == 200
    work = desk.work(lambda body: httpx2.Response(500, json={"error": "down"}))
    desk.run(boss, document_id, work, attempt=2, strong=True)
    now = view(boss, document_id)
    assert now["state"] == "check"
    assert now["on"] == "2021-12-09"
    assert now["failure"]


def test_read_again_stays_within_the_monthly_ai_limit(boss: Person, desk: Desk) -> None:
    document_id = read(boss, desk)
    assert boss.post(f"/v1/documents/{document_id}/read-again").status_code == 200
    desk.requests.clear()
    work = desk.work(
        lambda body: httpx2.Response(200, json=answer(RIDE, body["model"])), limit_micros=1
    )
    desk.run(boss, document_id, work, attempt=2, strong=True)
    assert desk.requests == [], "over the limit, the model is never asked"
    now = view(boss, document_id)
    assert now["state"] == "check"
    assert now["on"] == "2021-12-09"
    assert "spending limit" in (now["failure"] or "")
