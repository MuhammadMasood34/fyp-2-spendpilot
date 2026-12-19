"""Importing bank statements, and typing exchange rates."""

from typing import Any

import psycopg
import pytest

from tests.conftest import MakePerson, Person, Urls
from tests.teller import (
    STATEMENT,
    bring_in,
    charge_called,
    charges,
    open_account,
    preview,
    send,
    type_rate,
    type_sample_rates,
)


@pytest.fixture
def boss(owner: MakePerson) -> Person:
    return owner("Northstar Labs", "USD")


def audit(urls: Urls, person: Person, action: str) -> list[Any]:
    with psycopg.connect(urls.admin) as connection:
        return connection.execute(
            "select entity_id::text, before, after, actor_id from audit_events "
            "where org_id = %s and action = %s order by created_at, id",
            [person.org_id, action],
        ).fetchall()


def pkr(minor: int) -> dict[str, Any]:
    return {"amount_minor": minor, "currency": "PKR"}


# Importing


def test_the_preview_saves_nothing(boss: Person) -> None:
    account = open_account(boss)
    seen = preview(boss, account, STATEMENT)
    assert (seen["new"], seen["already_imported"], seen["unreadable"]) == (14, 0, 0)
    assert seen["questions"] == []
    assert seen["mapping"]["date_order"] == "day_first"
    assert charges(boss)["charges"] == 0


def test_importing_the_same_statement_twice_adds_nothing(boss: Person, urls: Urls) -> None:
    account = open_account(boss)
    first = bring_in(boss, account, STATEMENT)
    assert (first["new"], first["already_imported"], first["unreadable"]) == (14, 0, 0)
    again = preview(boss, account, STATEMENT)
    assert (again["new"], again["already_imported"]) == (0, 14)
    assert again["remembered"]
    second = bring_in(boss, account, STATEMENT)
    assert (second["new"], second["already_imported"]) == (0, 14)
    assert charges(boss)["charges"] == 14
    assert len(audit(urls, boss, "charge.imported")) == 14
    assert len(audit(urls, boss, "statement.imported")) == 1


def test_each_charge_records_its_import(boss: Person, urls: Urls) -> None:
    account = open_account(boss)
    bring_in(boss, account, "Date,Description,Debit,Credit\n13/12/2026,ONE,10,\n")
    bring_in(
        boss, account, "Date,Description,Debit,Credit\n13/12/2026,ONE,10,\n14/12/2026,TWO,20,\n"
    )
    with psycopg.connect(urls.admin) as connection:
        rows = connection.execute(
            "select c.description, i.row_count, i.new_count from charges c "
            "join statement_imports i on i.id = c.import_id where c.org_id = %s order by 1",
            [boss.org_id],
        ).fetchall()
    assert rows == [("ONE", 1, 1), ("TWO", 2, 1)]


def test_the_same_charge_in_two_accounts_is_two_charges(boss: Person) -> None:
    file = "Date,Description,Debit,Credit\n13/12/2026,ONE,10,\n"
    assert bring_in(boss, open_account(boss), file)["new"] == 1
    assert bring_in(boss, open_account(boss, name="Other"), file)["new"] == 1


def test_the_preview_says_why_a_row_cannot_be_read(boss: Person) -> None:
    file = (
        "My Bank,,,\nStatement for December,,,\n\n"
        "Date,Narration,Withdrawal,Deposit\n"
        '13/12/2026,SHOP,"1,200.00",\n'
        "31/02/2026,IMPOSSIBLE,10,\n"
        "13/12/2026,BOTH,10,20\n"
        ",,Total,1200\n"
    )
    account = open_account(boss)
    seen = preview(boss, account, file)
    assert (seen["new"], seen["unreadable"]) == (1, 3)
    assert [(row["line"], row["problem"]) for row in seen["lines"]] == [
        (6, "unclear_date"),
        (7, "two_amounts"),
        (8, "no_date"),
        (5, None),
    ]
    assert seen["mapping"]["header_row"] == 3
    assert seen["top"][0][0] == "My Bank"
    assert bring_in(boss, account, file) == {
        "new": 1,
        "already_imported": 0,
        "unreadable": 3,
        "waiting_for_rate": 1,
        "paid_in_cash": [],
    }


UNCLEAR = "Date,Description,Amount\n04/12/2026,SHOP,-10\n05/12/2026,BACK,20\n"


def test_unclear_files_are_asked_about_and_the_answers_are_remembered(boss: Person) -> None:
    account = open_account(boss)
    seen = preview(boss, account, UNCLEAR)
    assert seen["questions"] == ["date_order", "money_out"]
    assert seen["date_choice"] == {
        "text": "04/12/2026",
        "day_first": "2026-12-04",
        "month_first": "2026-04-12",
    }
    refused = send(boss, "import", account, UNCLEAR, seen["mapping"])
    assert refused.json()["code"] == "unanswered"
    assert charges(boss)["charges"] == 0

    answers = {**seen["mapping"], "date_order": "month_first", "money_out": "minus"}
    assert bring_in(boss, account, UNCLEAR, answers)["new"] == 2
    found = charge_called(boss, "SHOP")
    assert found["posted_on"] == "2026-04-12"
    assert found["amount"] == pkr(1000)
    assert charge_called(boss, "BACK")["amount"] == pkr(-2000)

    later = preview(boss, account, "Date,Description,Amount\n06/12/2026,SHOP,-30\n")
    assert later["questions"] == []
    assert later["remembered"]
    assert later["lines"][0]["posted_on"] == "2026-06-12"
    other = preview(boss, open_account(boss, name="Other"), UNCLEAR)
    assert other["questions"], "another account has its own answers"


def test_a_dr_cr_column_is_read_and_remembered(boss: Person) -> None:
    account = open_account(boss)
    file = "Date,Narration,Amount,Dr/Cr\n13/12/2026,SHOP,1000,DR\n14/12/2026,BACK,250,CR\n"
    seen = preview(boss, account, file)
    assert seen["questions"] == []
    assert seen["mapping"]["sign"] == 3
    assert bring_in(boss, account, file)["new"] == 2
    assert charge_called(boss, "SHOP")["amount"] == pkr(100_000)
    assert charge_called(boss, "BACK")["amount"] == pkr(-25_000)
    later = preview(boss, account, "Date,Narration,Amount,Dr/Cr\n15/12/2026,MORE,5,DR\n")
    assert later["remembered"]
    assert later["lines"][0]["amount"] == pkr(500)


def test_choosing_another_header_row_looks_at_its_titles(boss: Person) -> None:
    account = open_account(boss)
    file = "Made,up,titles\nDate,Description,Amount\n13/12/2026,SHOP,10 Dr\n"
    seen = preview(boss, account, file, {"header_row": 1})
    assert (seen["mapping"]["date"], seen["mapping"]["amount"]) == (0, 2)
    assert send(boss, "preview", account, file, {"header_row": 99}).status_code == 422
    assert send(boss, "preview", account, file, {"header_row": 0, "x": 1}).status_code == 422


def test_files_that_are_not_statements(boss: Person) -> None:
    account = open_account(boss)
    assert send(boss, "preview", account, b"%PDF-1.7\x00\x00").json()["code"] == "unreadable"
    huge = send(boss, "preview", account, b"a,b\n" * 1_400_000)
    assert huge.status_code == 413


def test_card_numbers_never_reach_the_database(boss: Person, urls: Urls) -> None:
    card = "4111111111111111"
    account = open_account(boss)
    file = f"Card {card},,,\nDate,Description,Debit,Credit\n13/12/2026,POS {card},10,\n"
    seen = preview(boss, account, file)
    assert card not in str(seen)
    bring_in(boss, account, file)
    with psycopg.connect(urls.admin) as connection:
        for table in ("charges", "statement_imports", "audit_events"):
            rows = connection.execute(
                f"select t::text from {table} t where org_id = %s".encode(), [boss.org_id]
            )
            assert all(card not in row[0] for row in rows), table


# Rates and booked values


def test_a_charge_without_a_rate_is_never_counted_as_zero(boss: Person, urls: Urls) -> None:
    account = open_account(boss)
    assert bring_in(boss, account, STATEMENT)["waiting_for_rate"] == 14
    seen = charges(boss)
    assert seen["waiting_for_rate"] == 14
    assert seen["booked"] == {"amount_minor": 0, "currency": "USD"}
    assert all(item["booked"] is None for item in seen["items"])
    (missing,) = seen["missing_rates"]
    assert (missing["base"], missing["quote"]) == ("USD", "PKR")
    assert missing["dates"][:2] == ["2026-11-04", "2026-12-01"]

    body = {"on": "2026-12-01", "base": "USD", "quote": "PKR", "rate": "281.5", "source": "x"}
    plan = boss.post("/v1/fx-rates/preview", body).json()
    assert (plan["fills"], plan["changes"], plan["confirmed_matches"]) == (5, 0, 0)
    assert type_rate(boss, "2026-12-01").status_code == 201
    seen = charges(boss)
    assert seen["waiting_for_rate"] == 9
    known = [item["booked"]["amount_minor"] for item in seen["items"] if item["booked"]]
    assert len(known) == 5
    assert seen["booked"]["amount_minor"] == sum(known)
    assert charge_called(boss, "OFFICE INTERNET")["booked"]["amount_minor"] == 6572
    assert len(audit(urls, boss, "charge.valued")) == 5


def test_the_owners_three_dates_cover_every_charge(boss: Person) -> None:
    bring_in(boss, open_account(boss), STATEMENT)
    type_sample_rates(boss)
    seen = charges(boss)
    assert seen["waiting_for_rate"] == 0
    assert seen["missing_rates"] == []


def test_a_rate_typed_first_is_used_by_the_import(boss: Person) -> None:
    type_sample_rates(boss, without="2026-12-01")
    assert bring_in(boss, open_account(boss), STATEMENT)["waiting_for_rate"] == 4
    detail = boss.get(f"/v1/charges/{charge_called(boss, 'CLOUDHARBOR')['id']}").json()
    assert detail["booked"]["amount_minor"] == 65757
    # It says which day the rate is from, because it is not the day of the charge.
    assert detail["posted_on"] == "2026-12-14"
    assert (detail["rate"]["on"], detail["rate"]["rate"]) == ("2026-12-08", "281.5")


def test_charges_in_the_reporting_currency_need_no_rate(owner: MakePerson) -> None:
    boss = owner("Rupees", "PKR")
    assert bring_in(boss, open_account(boss), STATEMENT)["waiting_for_rate"] == 0
    total = charges(boss)["booked"]["amount_minor"]
    assert total == sum(item["amount"]["amount_minor"] for item in charges(boss)["items"])


def test_correcting_a_rate_changes_what_nobody_confirmed(boss: Person) -> None:
    bring_in(boss, open_account(boss), STATEMENT)
    type_sample_rates(boss)
    body = {"on": "2026-12-01", "base": "USD", "quote": "PKR", "rate": "280", "source": "x"}
    plan = boss.post("/v1/fx-rates/preview", body).json()
    assert (plan["fills"], plan["changes"]) == (0, 4)
    assert plan["replaces"]["rate"] == "281.5"
    assert type_rate(boss, "2026-12-01", "280").status_code == 201
    assert charge_called(boss, "OFFICE INTERNET")["booked"]["amount_minor"] == 6607
    assert len(boss.get("/v1/fx-rates").json()["items"]) == 4, "the old rate stays in the history"


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"rate": 281.5}, "invalid"),
        ({"rate": "0"}, "invalid"),
        ({"rate": "-3"}, "invalid"),
        ({"rate": "1.123456789"}, "invalid"),
        ({"rate": "1e3"}, "invalid"),
        ({"quote": "USD"}, "same_currency"),
        ({"on": "2099-01-01"}, "future_date"),
        ({"source": " "}, "invalid"),
    ],
)
def test_rates_that_make_no_sense(boss: Person, change: dict[str, Any], code: str) -> None:
    body = {"on": "2026-12-01", "base": "USD", "quote": "PKR", "rate": "281.5", "source": "x"}
    response = boss.post("/v1/fx-rates", {**body, **change})
    assert response.status_code == 422
    assert response.json()["code"] == code


# Looking


def test_search_and_filters(boss: Person) -> None:
    bring_in(boss, open_account(boss), STATEMENT)
    assert charges(boss, "&q=modelyard")["charges"] == 2
    assert charges(boss, "&q=86,520")["charges"] == 1
    assert charges(boss, "&q=%25")["charges"] == 0
    assert charges(boss, "&month=2026-11-15")["charges"] == 1
    assert charges(boss)["months"] == ["2026-12-01", "2026-11-01"]
    assert charges(boss, "&status=no_receipt")["charges"] == 14
    first = boss.get("/v1/charges?limit=8").json()
    rest = boss.get(f"/v1/charges?limit=8&cursor={first['next_cursor']}").json()
    days = [item["posted_on"] for item in first["items"] + rest["items"]]
    assert len(days) == 14
    assert days == sorted(days, reverse=True)
    assert boss.get("/v1/charges?cursor=nonsense").status_code == 422
