"""The Overview: one month of spending, what needs a person, and where the money went."""

from typing import Any

import pytest

from tests.conftest import MakePerson, Person
from tests.desk import Desk
from tests.splitter import make_project, shares, split_charge
from tests.teller import (
    STATEMENT,
    bring_in,
    charge_called,
    charges,
    open_account,
    type_sample_rates,
)


@pytest.fixture
def boss(owner: MakePerson) -> Person:
    return owner("Northstar Labs", "USD")


def overview(boss: Person, month: str = "2026-12-01") -> Any:
    response = boss.get(f"/v1/overview?month={month}")
    assert response.status_code == 200, response.text
    return response.json()


def test_the_month_total_matches_its_charges_and_runs_day_by_day(boss: Person) -> None:
    bring_in(boss, open_account(boss), STATEMENT)
    type_sample_rates(boss)
    december = charges(boss, "&month=2026-12-01")
    seen = overview(boss)
    assert seen["month"] == "2026-12-01"
    assert seen["total"] == december["booked"]
    assert seen["waiting_for_rate"] == december["waiting_for_rate"]
    assert seen["months"][:2] == ["2026-12-01", "2026-11-01"]
    # Every day from the 1st, ending on what was booked. A refund can bring it down.
    assert seen["running"][-1] == seen["total"]["amount_minor"]
    assert len(seen["last_month"]) == 30
    november = overview(boss, "2026-11-15")
    assert november["month"] == "2026-11-01"
    assert len(november["running"]) == 30
    assert november["running"][-1] == november["total"]["amount_minor"]
    assert seen["last_month"][-1] == november["total"]["amount_minor"]


def test_needs_and_projects(boss: Person, desk: Desk) -> None:
    read = desk.add_and_read(boss, "01-cloudharbor-dec.pdf")
    harbor = make_project(boss, "Harbor", headcount=2)
    make_project(boss, "Souk", client="Souk Market")
    make_project(boss, "Fleetline")
    make_project(boss, "Studio")
    bring_in(boss, open_account(boss), STATEMENT)
    type_sample_rates(boss)
    internet = charge_called(boss, "OFFICE INTERNET")
    assert split_charge(boss, internet["id"], shares((harbor["id"], 10_000))).status_code == 200
    seen = overview(boss)
    kinds = [need["kind"] for need in seen["needs"]]
    assert kinds[0] == "receipt", "receipts to review come first"
    assert seen["needs"][0]["id"] == read["id"]
    assert seen["needs"][0]["detail"] == "Bank match to confirm"
    assert "charge" in kinds
    assert seen["needs_count"] >= len(seen["needs"])
    by_name = {project["name"]: project for project in seen["projects"]}
    assert by_name["Harbor"]["spent"] == internet["booked"]
    assert by_name["Souk"]["spent"]["amount_minor"] == 0
    # Only three projects have a color. The fourth is gray, and still listed.
    assert [
        by_name[name]["color_slot"] is None for name in ("Harbor", "Souk", "Fleetline", "Studio")
    ] == [
        False,
        False,
        False,
        True,
    ]
    assert seen["unassigned"]["amount_minor"] == (
        seen["total"]["amount_minor"] - internet["booked"]["amount_minor"]
    )


def test_a_new_company_opens_on_the_current_month_with_nothing_in_it(boss: Person) -> None:
    seen = boss.get("/v1/overview").json()
    assert seen["total"]["amount_minor"] == 0
    assert seen["needs"] == []
    assert seen["projects"] == []
    assert seen["months"] == [seen["month"]]


def test_a_member_cannot_see_it(boss: Person, member_of: Any) -> None:
    member = member_of(boss)
    response = member.get("/v1/overview")
    assert response.status_code == 403
    assert response.json()["code"] == "no_permission"


def test_a_company_cannot_be_made_a_sample_from_outside(boss: Person, urls: Any) -> None:
    made = boss.post(
        "/v1/organizations",
        {"name": "Sneaky", "base_currency": "USD", "timezone": "UTC", "is_sample": True},
    )
    from tests.test_reading import rows

    if made.status_code == 201:
        assert rows(
            urls, "select is_sample from organizations where id = %s", made.json()["id"]
        ) == [(False,)]
    else:
        assert made.status_code == 422
