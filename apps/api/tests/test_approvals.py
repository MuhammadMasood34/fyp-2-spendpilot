"""Approvals between people and departments: who sees a request, who decides, and the timeline."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from tests.conftest import (
    MakePerson,
    Person,
    Signer,
    invite,
    make_api_client,
    migrate,
    prepare_database,
)
from tests.desk import Desk

DIESEL = {
    "title": "Diesel for delivery van",
    "kind": "payment",
    "amount": {"amount_minor": 1_850_000, "currency": "PKR"},
    "note": "Two trips to the port this week.",
}


def me(person: Person) -> str:
    found: str = person.get("/v1/me").json()["id"]
    return found


def put(person: Person, path: str, body: Any) -> Any:
    return person.request("PUT", path, json=body)


@dataclass
class Company:
    boss: Person
    sara: Person  # HR
    ali: Person  # Logistics
    bilal: Person  # Logistics
    hina: Person  # Finance
    outsider: Person  # in the company, in no department
    departments: dict[str, str]
    ids: dict[str, str]

    def to(self, name: str) -> dict[str, str]:
        if name in self.departments:
            return {"to_department_id": self.departments[name]}
        return {"to_user_id": self.ids[name]}


@pytest.fixture
def company(owner: MakePerson, member_of: Any) -> Company:
    boss = owner("Northstar Labs", "PKR")
    people = {name: member_of(boss) for name in ("sara", "ali", "bilal", "hina", "outsider")}
    departments = {}
    for name in ("HR", "Logistics", "Finance"):
        made = boss.post("/v1/departments", {"name": name})
        assert made.status_code == 201, made.text
        departments[name] = next(
            item["id"] for item in made.json()["departments"] if item["name"] == name
        )
    ids = {name: me(person) for name, person in people.items()}
    for name, department in (
        ("sara", "HR"),
        ("ali", "Logistics"),
        ("bilal", "Logistics"),
        ("hina", "Finance"),
    ):
        placed = put(
            boss,
            f"/v1/members/{ids[name]}/department",
            {"department_id": departments[department]},
        )
        assert placed.status_code == 200, placed.text
    return Company(boss=boss, departments=departments, ids=ids, **people)


def send(company: Company, sender: Person, to: str, body: dict[str, Any] | None = None) -> Any:
    response = sender.post("/v1/approvals", {**(body or DIESEL), **company.to(to)})
    assert response.status_code == 201, response.text
    return response.json()


def waiting_titles(person: Person) -> list[str]:
    return [item["title"] for item in person.get("/v1/approvals").json()["waiting"]]


def test_a_department_request_reaches_every_member_and_only_one_decides(
    company: Company,
) -> None:
    sent = send(company, company.sara, "Logistics")
    assert sent["where"] == "Waiting for Logistics"
    assert waiting_titles(company.ali) == [DIESEL["title"]]
    assert waiting_titles(company.bilal) == [DIESEL["title"]]
    assert waiting_titles(company.hina) == []
    assert company.ali.get(f"/v1/approvals/{sent['id']}").json()["can_approve"] is True

    approved = company.ali.post(f"/v1/approvals/{sent['id']}/approve", {"version": 1})
    assert approved.status_code == 200, approved.text
    assert approved.json()["state"] == "approved"

    late = company.bilal.post(f"/v1/approvals/{sent['id']}/reject", {"version": 1, "reason": "No"})
    assert late.status_code == 409
    assert "already approved" in late.json()["message"]
    assert waiting_titles(company.bilal) == []
    seen = company.bilal.get(f"/v1/approvals/{sent['id']}").json()
    assert seen["decided_by"] == approved.json()["decided_by"]
    assert seen["decided_by"].endswith("(Logistics)")
    assert seen["can_act"] is False
    assert seen["steps"][-1]["words"].endswith("(Logistics) approved")


def test_nobody_approves_their_own_request(company: Company) -> None:
    to_self = company.sara.post("/v1/approvals", {**DIESEL, **company.to("sara")})
    assert to_self.status_code == 422
    # Ali sends to his own department: Bilal may decide, Ali may not.
    sent = send(company, company.ali, "Logistics")
    assert waiting_titles(company.ali) == []
    assert company.ali.get(f"/v1/approvals/{sent['id']}").json()["can_approve"] is False
    own = company.ali.post(f"/v1/approvals/{sent['id']}/approve", {"version": 1})
    assert own.status_code == 403
    assert own.json()["code"] == "own_request"
    # Nor can it come back to him for another layer.
    back = company.bilal.post(
        f"/v1/approvals/{sent['id']}/approve", {"version": 1, "next_user_id": company.ids["ali"]}
    )
    assert back.status_code == 422
    assert (
        company.bilal.post(f"/v1/approvals/{sent['id']}/approve", {"version": 1}).status_code == 200
    )


def test_a_department_with_nobody_else_in_it_cannot_receive_a_request(company: Company) -> None:
    alone = company.sara.post("/v1/approvals", {**DIESEL, **company.to("HR")})
    assert alone.status_code == 422
    assert alone.json()["message"] == "Nobody else is in HR yet. Choose someone else."


def test_people_outside_a_request_cannot_see_it(company: Company) -> None:
    sent = send(company, company.sara, "Logistics")
    path = f"/v1/approvals/{sent['id']}"
    for person in (company.hina, company.outsider):
        assert person.get(path).status_code == 404
        assert person.get(f"{path}/file").status_code == 404
        assert person.post(f"{path}/approve", {"version": 1}).status_code == 404
        listed = person.get("/v1/approvals").json()
        assert sent["id"] not in str(listed)
    assert company.boss.get(path).status_code == 200, "the owner sees every request"
    # Once Logistics sends it to Finance, Hina sees it, and Logistics still does.
    company.ali.post(
        f"{path}/approve", {"version": 1, "next_department_id": company.departments["Finance"]}
    )
    assert company.hina.get(path).status_code == 200
    assert company.bilal.get(path).status_code == 200
    assert company.outsider.get(path).status_code == 404


def test_a_finished_request_cannot_be_changed(
    company: Company, app_sessions: sessionmaker[Session]
) -> None:
    sent = send(company, company.sara, "ali")
    rejected = company.ali.post(
        f"/v1/approvals/{sent['id']}/reject", {"version": 1, "reason": "Over budget"}
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["where"] == "Rejected"
    for action, body in (
        ("approve", {"version": 2}),
        ("reject", {"version": 2, "reason": "Again"}),
        ("forward", {"version": 2, "note": "Have a look", **company.to("hina")}),
    ):
        again = company.ali.post(f"/v1/approvals/{sent['id']}/{action}", body)
        assert again.status_code == 409, action
        assert again.json()["code"] == "finished"
    # The database refuses it too.
    assert company.boss.org_id
    with app_sessions() as session, pytest.raises(DBAPIError, match="finished"):  # noqa: PT012
        session.execute(
            text("select set_config('app.org_id', :org, true)"), {"org": str(company.boss.org_id)}
        )
        session.execute(
            text("update approval_requests set state = 'approved', reason = null where id = :id"),
            {"id": sent["id"]},
        )


def test_reject_needs_a_reason_and_forward_needs_a_note(company: Company) -> None:
    sent = send(company, company.sara, "ali")
    path = f"/v1/approvals/{sent['id']}"
    assert company.ali.post(f"{path}/reject", {"version": 1, "reason": " "}).status_code == 422
    assert company.ali.post(f"{path}/reject", {"version": 1}).status_code == 422
    assert (
        company.ali.post(f"{path}/forward", {"version": 1, **company.to("hina")}).status_code == 422
    )


def test_the_timeline_records_every_step(company: Company) -> None:
    sent = send(company, company.sara, "Logistics")
    path = f"/v1/approvals/{sent['id']}"
    moved = company.ali.post(
        f"{path}/approve",
        {
            "version": 1,
            "note": "Fuel prices checked.",
            "next_department_id": company.departments["Finance"],
        },
    )
    assert moved.json()["where"] == "Waiting for Finance"
    forwarded = company.hina.post(
        f"{path}/forward",
        {"version": 2, "note": "Please check the amount.", **company.to("outsider")},
    )
    assert forwarded.status_code == 200, forwarded.text
    finished = company.outsider.post(f"{path}/approve", {"version": 3})
    assert finished.status_code == 200, finished.text

    steps = company.sara.get(path).json()["steps"]
    words = [step["words"] for step in steps]
    assert len(words) == 4
    assert words[0].endswith("(HR) sent to Logistics")
    assert words[1].endswith("(Logistics) approved and sent to Finance")
    assert "(Finance) sent it to" in words[2]
    assert words[2].endswith("instead")
    assert words[3].endswith(" approved")
    assert [step["note"] for step in steps] == [
        DIESEL["note"],
        "Fuel prices checked.",
        "Please check the amount.",
        None,
    ]
    assert company.sara.get("/v1/approvals").json()["sent"][0]["where"] == "Approved"

    history = [item["what"] for item in company.boss.get("/v1/team").json()["history"]]
    assert f'sent "{DIESEL["title"]}" to Logistics' in history
    assert f'approved "{DIESEL["title"]}" and sent it to Finance' in history
    assert any(item.startswith(f'sent "{DIESEL["title"]}" to ') for item in history)
    assert f'approved "{DIESEL["title"]}"' in history
    assert "added the department Logistics" in history
    assert any(item.startswith("put ") and item.endswith(" in Logistics") for item in history)


def test_an_approval_changes_no_cost(company: Company) -> None:
    before = company.boss.get("/v1/home?month=2026-12-01").json()["spent"]
    sent = send(company, company.sara, "ali")
    company.ali.post(f"/v1/approvals/{sent['id']}/approve", {"version": 1})
    assert company.boss.get("/v1/home?month=2026-12-01").json()["spent"] == before


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"amount": None}, "Enter the amount for a payment."),
        ({"amount": {"amount_minor": 0, "currency": "PKR"}}, "Enter the amount for a payment."),
        ({"kind": "document"}, "Only a payment has an amount."),
    ],
)
def test_only_a_payment_has_an_amount(company: Company, change: Any, message: str) -> None:
    response = company.sara.post("/v1/approvals", {**DIESEL, **change, **company.to("ali")})
    assert response.status_code == 422
    assert message in response.text


def test_only_the_owner_makes_and_fills_departments(company: Company) -> None:
    assert company.sara.post("/v1/departments", {"name": "Sales"}).status_code == 403
    assert (
        put(company.sara, f"/v1/members/{company.ids['sara']}/department", {"department_id": None})
    ).status_code == 403
    listed = company.sara.get("/v1/departments").json()
    assert listed["can_change"] is False
    assert {item["name"] for item in listed["departments"]} == {"HR", "Logistics", "Finance"}
    again = company.boss.post("/v1/departments", {"name": "logistics"})
    assert again.status_code == 409


def test_department_head_is_one_current_member_and_only_the_owner_can_assign(
    company: Company,
) -> None:
    logistics = company.departments["Logistics"]
    path = f"/v1/departments/{logistics}/head"
    ali, bilal, hina = (company.ids[name] for name in ("ali", "bilal", "hina"))
    assert put(company.ali, path, {"user_id": ali}).status_code == 403
    assert put(company.boss, path, {"user_id": hina}).status_code == 422
    assert put(company.boss, path, {"user_id": ali}).status_code == 200
    changed = put(company.boss, path, {"user_id": bilal})
    assert changed.status_code == 200, changed.text
    assert changed.json()["can_set_heads"] is True
    current_heads = {unit["id"]: unit["head_user_id"] for unit in changed.json()["departments"]}
    assert current_heads[logistics] == bilal

    sent = send(company, company.sara, "bilal")
    assert waiting_titles(company.bilal) == [sent["title"]]
    assert waiting_titles(company.ali) == []
    moved = put(
        company.boss,
        f"/v1/members/{bilal}/department",
        {"department_id": company.departments["Finance"]},
    )
    assert moved.status_code == 200, moved.text
    current_heads = {unit["id"]: unit["head_user_id"] for unit in moved.json()["departments"]}
    assert current_heads[logistics] is None
    assert waiting_titles(company.bilal) == [sent["title"]]


def test_four_real_accounts_share_the_school_and_review_a_linked_receipt(
    person: MakePerson, member_of: Callable[[Person], Person], desk: Desk
) -> None:
    owner = person()
    opened = owner.post("/v1/sample?scenario=school")
    assert opened.status_code == 201, opened.text
    school_id = opened.json()["id"]
    owner.org_id = UUID(school_id)
    sender, reviewer, teammate = (member_of(owner) for _ in range(3))
    for account in (sender, reviewer, teammate):
        assert [
            (org["id"], org["name"], org["role"])
            for org in account.get("/v1/me").json()["organizations"]
        ] == [(school_id, "The Horizon School (sample)", "member")]
    personal = reviewer.post("/v1/sample?scenario=school")
    assert personal.status_code == 201, personal.text
    assert {org["id"] for org in reviewer.get("/v1/me").json()["organizations"]} == {
        school_id,
        personal.json()["id"],
    }
    receipt = desk.add(sender, "01-cloudharbor-dec.pdf")
    assert receipt.status_code == 201, receipt.text
    document_id = receipt.json()["document"]["id"]
    assert any(
        item["id"] == document_id and "01-cloudharbor-dec.pdf" in item["label"]
        for item in sender.get("/v1/approval-links").json()["receipts"]
    )

    request = {
        "title": "Check the computer lab receipt",
        "kind": "document",
        "document_id": document_id,
        "to_user_id": me(reviewer),
    }
    sent = sender.post("/v1/approvals", request)
    assert sent.status_code == 201, sent.text
    path = f"/v1/approvals/{sent.json()['id']}"
    assert waiting_titles(reviewer) == [request["title"]]
    assert reviewer.get(path).json()["link"]["receipt_access"] == "file"
    assert sender.get(path).json()["link"]["receipt_access"] == "review"
    assert reviewer.get(f"/v1/documents/{document_id}/file").status_code == 404
    assert reviewer.get(f"{path}/receipt-file").status_code == 200
    assert teammate.get(f"{path}/receipt-file").status_code == 404

    approved = reviewer.post(f"{path}/approve", {"version": 1})
    assert approved.status_code == 200, approved.text
    another = sender.post("/v1/approvals", {**request, "to_user_id": me(teammate)})
    assert another.status_code == 201, another.text
    denied = teammate.post(
        f"/v1/approvals/{another.json()['id']}/reject",
        {"version": 1, "reason": "Please attach the itemized bill."},
    )
    assert denied.status_code == 200, denied.text
    assert [item["state"] for item in sender.get("/v1/approvals").json()["sent"]] == [
        "rejected",
        "approved",
    ]
    assert sender.get(f"/v1/approvals/{another.json()['id']}").json()["reason"] == (
        "Please attach the itemized bill."
    )


def test_regular_approvals_work_before_the_department_heads_migration(
    admin_url: str, signer: Signer
) -> None:
    urls = prepare_database(admin_url, "spendpilot_approvals_0013")
    migrate(urls.owner, "0013")
    with make_api_client(urls, signer) as client:

        def signed_in(email: str) -> Person:
            auth_id = uuid4()
            return Person(client, email, auth_id, signer.sign(signer.claims(auth_id, email)))

        owner = signed_in("owner@example.com")
        opened = owner.post("/v1/sample?scenario=school")
        assert opened.status_code == 201, opened.text
        owner.org_id = UUID(opened.json()["id"])
        reviewer = signed_in("reviewer@example.com")
        token = invite(owner, reviewer.email)["token"]
        joined = reviewer.post("/v1/invitations/accept", {"token": token})
        assert joined.status_code == 200, joined.text
        reviewer.org_id = owner.org_id
        reviewer_id = me(reviewer)
        department = owner.get("/v1/departments").json()["departments"][0]["id"]
        placed = put(owner, f"/v1/members/{reviewer_id}/department", {"department_id": department})
        assert placed.status_code == 200, placed.text
        assert placed.json()["can_set_heads"] is False
        set_head = put(owner, f"/v1/departments/{department}/head", {"user_id": reviewer_id})
        assert set_head.status_code == 409
        assert set_head.json()["code"] == "department_heads_unavailable"

        request = owner.post("/v1/approvals", {**DIESEL, "to_user_id": reviewer_id})
        assert request.status_code == 201, request.text
        assert waiting_titles(reviewer) == [DIESEL["title"]]
        approved = reviewer.post(f"/v1/approvals/{request.json()['id']}/approve", {"version": 1})
        assert approved.status_code == 200, approved.text
        assert approved.json()["state"] == "approved"
