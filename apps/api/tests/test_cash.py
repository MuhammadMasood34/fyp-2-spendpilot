"""A receipt paid in cash: an owner marks it, and it is booked from its own total."""

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import psycopg
import pytest

from tests.conftest import MakePerson, Person, Urls
from tests.desk import Desk
from tests.splitter import approve, issue, make_project, shares, statement_for
from tests.teller import (
    STATEMENT,
    bring_in,
    charges,
    document,
    open_account,
    send,
    type_sample_rates,
)

TEA, RIDE, CLOUD = "11-tea-cash.jpg", "04-zipway-ride.pdf", "01-cloudharbor-dec.pdf"


@pytest.fixture
def boss(owner: MakePerson) -> Person:
    return owner("Northstar Labs", "PKR")


def cash(person: Person, opened: Any) -> Any:
    receipt = opened["receipt"]
    return person.post(f"/v1/receipts/{receipt['id']}/cash", {"version": receipt["version"]})


def undo_cash(person: Person, opened: Any) -> Any:
    receipt = opened["receipt"]
    return person.post(f"/v1/receipts/{receipt['id']}/cash/undo", {"version": receipt["version"]})


def cash_rows(urls: Urls, person: Person) -> tuple[int, int]:
    """Cash accounts, and charges on them."""
    with psycopg.connect(urls.admin) as connection:
        row = connection.execute(
            "select (select count(*) from accounts where org_id = %(o)s and kind = 'cash'), "
            "(select count(*) from charges c join accounts a on a.id = c.account_id "
            " where c.org_id = %(o)s and a.kind = 'cash')",
            {"o": person.org_id},
        ).fetchone()
    assert row is not None
    return row[0], row[1]


def test_paid_in_cash_books_the_receipt_from_its_own_total(
    boss: Person, desk: Desk, urls: Urls
) -> None:
    internal = make_project(boss, "Internal", client=None)
    read = desk.add_and_read(boss, TEA)
    marked = cash(boss, read)
    assert marked.status_code == 200, marked.text
    opened = marked.json()
    assert opened["bank"]["paid_in_cash"] is True
    match = opened["bank"]["match"]
    assert match["state"] == "confirmed"
    assert match["charge"]["account"] == {
        "id": match["charge"]["account"]["id"],
        "name": "Cash PKR",
        "kind": "cash",
        "currency": "PKR",
        "last4": None,
        "holder_user_id": None,
        "version": 1,
    }
    assert match["charge"]["amount"] == {"amount_minor": 164_000, "currency": "PKR"}
    assert match["charge"]["posted_on"] == "2026-12-11"
    assert match["reasons"]["fee"] is None, "no card fee on cash"
    assert opened["status"] == "ready", "marking it is not approving it"

    again = cash(boss, read)  # pressed twice, with the old version
    assert again.status_code == 200
    assert cash_rows(urls, boss) == (1, 1)

    listed = charges(boss)
    assert [item["description"] for item in listed["items"]] == ["Paid in cash"]
    assert listed["items"][0]["status"] == "matched"

    done = approve(boss, again.json(), shares((internal["id"], 10_000)))
    assert done.status_code == 200, done.text
    refused = undo_cash(boss, done.json())
    assert refused.status_code == 409
    assert refused.json()["code"] == "approved"


def test_undoing_cash_removes_the_charge_and_its_split_and_keeps_the_history(
    boss: Person, desk: Desk, urls: Urls
) -> None:
    internal = make_project(boss, "Internal", client=None)
    read = desk.add_and_read(boss, TEA)
    opened = cash(boss, read).json()
    charge_id = opened["bank"]["match"]["charge"]["id"]
    put = boss.request(
        "PUT",
        f"/v1/charges/{charge_id}/split",
        json={"based_on": None, "split": shares((internal["id"], 10_000))},
    )
    assert put.status_code == 200
    undone = undo_cash(boss, opened)
    assert undone.status_code == 200, undone.text
    assert undone.json()["bank"]["paid_in_cash"] is False
    assert undone.json()["bank"]["match"] is None
    assert cash_rows(urls, boss) == (1, 0), "the account stays, the charge goes"
    assert boss.get(f"/v1/charges/{charge_id}").status_code == 404
    with psycopg.connect(urls.admin) as connection:
        actions = [
            row[0]
            for row in connection.execute(
                "select action from audit_events where org_id = %s and entity_id = %s",
                [boss.org_id, charge_id],
            )
        ]
    assert sorted(actions) == ["charge.paid_in_cash", "charge.removed"]
    assert cash(boss, undone.json()).status_code == 200, "it can be marked again"
    assert cash_rows(urls, boss) == (1, 1)


def test_cash_on_an_issued_statement_cannot_be_undone(boss: Person, desk: Desk) -> None:
    harbor = make_project(boss, "Harbor")
    read = desk.add_and_read(boss, TEA)
    opened = cash(boss, read).json()
    charge_id = opened["bank"]["match"]["charge"]["id"]
    boss.request(
        "PUT",
        f"/v1/charges/{charge_id}/split",
        json={"based_on": None, "split": shares((harbor["id"], 10_000))},
    )
    assert issue(boss, statement_for(boss, harbor["id"], "2026-12-11")).status_code == 200
    refused = undo_cash(boss, opened)
    assert refused.status_code == 409
    assert "Harbor, December 2026" in refused.json()["message"]


def test_two_presses_at_the_same_moment_make_one_account_and_one_charge(
    owner: MakePerson, desk: Desk, urls: Urls
) -> None:
    """On a new organization, so both requests would have to make the Cash account."""
    fresh = owner("Brand New Studio", "PKR")
    read = desk.add_and_read(fresh, TEA)
    with ThreadPoolExecutor(max_workers=2) as pool:
        answers = list(pool.map(lambda _: cash(fresh, read), range(2)))
    assert sorted(answer.status_code for answer in answers) == [200, 200]
    assert cash_rows(urls, fresh) == (1, 1)
    assert len(fresh.get("/v1/accounts").json()) == 1


def test_the_database_allows_one_cash_account_per_currency(boss: Person, urls: Urls) -> None:
    with psycopg.connect(urls.admin) as connection:
        connection.execute(
            "insert into accounts (org_id, name, kind, currency) "
            "values (%s, 'Cash', 'cash', 'PKR')",
            [boss.org_id],
        )
        connection.execute(
            "insert into accounts (org_id, name, kind, currency) "
            "values (%s, 'Cash', 'cash', 'USD')",
            [boss.org_id],
        )
        with pytest.raises(
            psycopg.errors.UniqueViolation, match="uq_accounts_org_id_currency_cash"
        ):
            connection.execute(
                "insert into accounts (org_id, name, kind, currency) "
                "values (%s, 'Cash again', 'cash', 'PKR')",
                [boss.org_id],
            )


def test_a_statement_cannot_go_into_a_cash_account(boss: Person, desk: Desk, urls: Urls) -> None:
    read = desk.add_and_read(boss, TEA)
    account = cash(boss, read).json()["bank"]["match"]["charge"]["account"]["id"]
    response = send(boss, "preview", account, STATEMENT)
    assert response.status_code == 422
    assert response.json()["code"] == "cash_account"
    bring_in(boss, open_account(boss), STATEMENT)
    with psycopg.connect(urls.admin) as connection:
        for statement, says in (
            (
                "update charges set import_id = (select id from statement_imports "
                "where org_id = %(o)s) where org_id = %(o)s and import_id is null",
                "comes from no statement",
            ),
            (
                "update charges set import_id = null where org_id = %(o)s "
                "and import_id is not null",
                "needs its statement import",
            ),
        ):
            with (
                pytest.raises(psycopg.errors.RaiseException, match=says),
                connection.transaction(),
            ):
                connection.execute(statement, {"o": boss.org_id})


def test_a_bank_charge_that_fits_a_cash_receipt_is_a_warning_and_nothing_more(
    boss: Person, desk: Desk
) -> None:
    ride = desk.add_and_read(boss, RIDE)
    cash(boss, ride)
    imported = bring_in(boss, open_account(boss), STATEMENT)
    (warning,) = imported["paid_in_cash"]
    assert warning["document_id"] == ride["id"]
    assert warning["charge"]["description"] == "ZIPWAY RIDES KARACHI"
    assert warning["total"] == {"amount_minor": 385_000, "currency": "PKR"}

    detail = boss.get(f"/v1/charges/{warning['charge']['id']}").json()
    assert detail["paid_in_cash"]["document_id"] == ride["id"]
    assert detail["status"] == "no_receipt", "nothing is merged or proposed"
    opened = document(boss, ride["id"])
    assert opened["bank"]["cash_lookalike"]["id"] == warning["charge"]["id"]
    assert opened["bank"]["match"]["charge"]["description"] == "Paid in cash"


def test_a_cash_charge_is_never_offered_for_another_receipt(boss: Person, desk: Desk) -> None:
    tea = desk.add_and_read(boss, TEA)
    cash(boss, tea)
    cloud = desk.add_and_read(boss, CLOUD)
    bring_in(boss, open_account(boss), STATEMENT)
    type_sample_rates(boss)
    receipt = cloud["receipt"]["id"]
    for query in ("", "?q=cash", "?q=1640"):
        offered = boss.get(f"/v1/receipts/{receipt}/candidates{query}").json()["items"]
        assert all(item["charge"]["account"]["kind"] == "bank" for item in offered), query


def test_only_an_owner_marks_cash(boss: Person, desk: Desk, member_of: Any) -> None:
    member = member_of(boss)
    read = desk.add_and_read(member, TEA)
    response = cash(member, read)
    assert response.status_code == 403
    assert response.json()["code"] == "no_permission"
