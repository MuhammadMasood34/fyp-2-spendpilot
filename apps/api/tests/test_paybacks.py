"""Pay back the team: a member's own money counts once, when an owner approves, and the transfer
that pays them back is never a second cost."""

from typing import Any

import pytest

from tests.conftest import MakePerson, Person
from tests.desk import Desk
from tests.teller import bring_in, open_account

TEA = "11-tea-cash.jpg"  # Burns Road Tea Stall, Rs 1,640, 11 December
DECEMBER = "2026-12-01"
# The owner pays the member back by bank transfer.
TRANSFER = """Date,Description,Debit (PKR),Credit (PKR)
13/12/2026,IBFT TO SARA KHAN,1640,
14/12/2026,OFFICE INTERNET,18500,
"""


@pytest.fixture
def boss(owner: MakePerson) -> Person:
    return owner("Northstar Labs", "PKR")


@pytest.fixture
def project(boss: Person) -> Any:
    return boss.post("/v1/projects", {"name": "Our office"}).json()


@pytest.fixture
def member(boss: Person, member_of: Any) -> Person:
    made: Person = member_of(boss)
    return made


@pytest.fixture
def asked(member: Person, desk: Desk) -> Any:
    read = desk.add_and_read(member, TEA)
    response = member.post(f"/v1/documents/{read['id']}/payback")
    assert response.status_code == 201, response.text
    return response.json()["paybacks"][0]


def spent(boss: Person) -> int:
    amount: int = boss.get(f"/v1/home?month={DECEMBER}").json()["spent"]["amount_minor"]
    return amount


def test_it_counts_once_when_approved_and_the_transfer_is_not_a_second_cost(
    boss: Person, member: Person, project: Any, asked: Any
) -> None:
    assert asked["state"] == "asked"
    assert spent(boss) == 0, "asking alone counts nothing"
    approved = boss.post(f"/v1/paybacks/{asked['id']}/approve", {"project_id": project["id"]})
    assert approved.status_code == 200, approved.text
    assert approved.json()["paybacks"][0]["state"] == "approved"
    assert spent(boss) == 164_000
    bring_in(boss, open_account(boss), TRANSFER)
    listed = boss.get("/v1/paybacks").json()
    transfer = next(row for row in listed["transfers"] if "SARA" in row["name"].upper())
    paid = boss.post(f"/v1/paybacks/{asked['id']}/paid", {"charge_id": transfer["charge_id"]})
    assert paid.status_code == 200, paid.text
    assert paid.json()["paybacks"][0]["state"] == "paid_back"
    assert paid.json()["paybacks"][0]["transfer"].startswith("IBFT TO SARA KHAN")
    # The transfer is neither missing a receipt, nor countable, nor checked as a payment.
    check = boss.get("/v1/bank-check").json()
    every = [row["charge_id"] for key in ("missing", "has", "found") for row in check[key]]
    assert transfer["charge_id"] not in every
    assert transfer["charge_id"] not in [flag["charge_id"] for flag in check["flags"]]
    again = boss.post(
        f"/v1/charges/{transfer['charge_id']}/no-receipt", {"project_id": project["id"]}
    )
    assert again.status_code == 409
    assert spent(boss) == 164_000


def test_a_declined_request_needs_a_reason_and_never_counts(
    boss: Person, member: Person, asked: Any
) -> None:
    empty = boss.post(f"/v1/paybacks/{asked['id']}/decline", {"reason": " "})
    assert empty.status_code == 422
    declined = boss.post(f"/v1/paybacks/{asked['id']}/decline", {"reason": "Personal lunch"})
    assert declined.json()["paybacks"][0]["state"] == "declined"
    mine = member.get("/v1/paybacks").json()["paybacks"][0]
    assert (mine["state"], mine["reason"]) == ("declined", "Personal lunch")
    assert spent(boss) == 0


def test_members_see_only_their_own_and_cannot_decide(
    boss: Person, member: Person, member_of: Any, project: Any, asked: Any
) -> None:
    other = member_of(boss)
    assert other.get("/v1/paybacks").json()["paybacks"] == []
    assert member.get("/v1/paybacks").json()["can_decide"] is False
    for path, body in (
        ("approve", {"project_id": project["id"]}),
        ("decline", {"reason": "x"}),
        ("paid", {}),
    ):
        response = member.post(f"/v1/paybacks/{asked['id']}/{path}", body)
        assert response.status_code == 403, path
    theirs = other.post(f"/v1/documents/{asked['document_id']}/payback")
    assert theirs.status_code == 404


def test_another_company_cannot_touch_a_request(
    boss: Person, project: Any, asked: Any, owner: MakePerson
) -> None:
    stranger = owner("Other Studio", "PKR")
    assert stranger.get("/v1/paybacks").json()["paybacks"] == []
    mine = stranger.post("/v1/projects", {"name": "Mine"}).json()
    for path, body in (
        (f"/v1/paybacks/{asked['id']}/approve", {"project_id": mine["id"]}),
        (f"/v1/paybacks/{asked['id']}/decline", {"reason": "x"}),
        (f"/v1/paybacks/{asked['id']}/paid", {}),
        (f"/v1/documents/{asked['document_id']}/payback", None),
    ):
        response = stranger.post(path, body)
        assert response.status_code == 404, (path, response.text)
    assert boss.get("/v1/paybacks").json()["paybacks"][0]["state"] == "asked"
