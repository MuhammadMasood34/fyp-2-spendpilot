"""Rates come from the rate service by themselves, are saved once with their date and source, and
never replace what a person confirmed. The service here is a fake: tests never call the real one."""

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.domain.money import Currency
from app.domain.rates import Rate
from app.fx import BLENDED, RateFinder
from tests.conftest import MakePerson, Person, Urls
from tests.teller import STATEMENT, bring_in, charge_called, open_account
from tests.test_reading import rows

USD, PKR = Currency.USD, Currency.PKR


class Fixed:
    """1 USD = 277.5 PKR every day, as the blended rate."""

    def __init__(self) -> None:
        self.asked: list[tuple[Currency, Currency, date, date]] = []

    def fetch(self, one: Currency, other: Currency, first: date, last: date) -> list[Rate]:
        self.asked.append((one, other, first, last))
        now = datetime.now(UTC)
        days = [first + timedelta(days=n) for n in range((last - first).days + 1)]
        return [Rate(day, USD, PKR, Decimal("277.5"), BLENDED, now) for day in days]

    def latest(self, one: Currency, other: Currency) -> Rate | None:
        return Rate(date(2026, 12, 18), USD, PKR, Decimal("277.5"), BLENDED, datetime.now(UTC))


@pytest.fixture
def service(api: TestClient) -> Iterator[Fixed]:
    fixed = Fixed()
    before = api.app.state.rates  # type: ignore[attr-defined]
    api.app.state.rates = RateFinder(fixed)  # type: ignore[attr-defined]
    yield fixed
    api.app.state.rates = before  # type: ignore[attr-defined]


class Watching(Fixed):
    """Fixed, and each time it is asked it checks that nobody holds the company's lock: a person
    must never wait on that lock while the rates service answers."""

    def __init__(self, urls: Urls) -> None:
        super().__init__()
        self.urls = urls
        self.org_ids: list[UUID] = []
        self.while_locked = 0

    def fetch(self, one: Currency, other: Currency, first: date, last: date) -> list[Rate]:
        for org_id in self.org_ids:
            free = rows(
                self.urls,
                "select pg_try_advisory_xact_lock(hashtextextended(%s, 0))",
                f"receipts:{org_id}",
            )[0][0]
            self.while_locked += not free
        return super().fetch(one, other, first, last)


@pytest.fixture
def watching(api: TestClient, urls: Urls) -> Iterator[Watching]:
    watched = Watching(urls)
    before = api.app.state.rates  # type: ignore[attr-defined]
    api.app.state.rates = RateFinder(watched)  # type: ignore[attr-defined]
    yield watched
    api.app.state.rates = before  # type: ignore[attr-defined]


@pytest.fixture
def studio(owner: MakePerson) -> Person:
    return owner("Northstar Labs", "USD")


def test_tests_never_call_the_real_service(api: TestClient) -> None:
    assert api.app.state.rates.on is False  # type: ignore[attr-defined]


def test_an_import_fetches_its_rates_once_and_values_every_charge(
    studio: Person, service: Fixed, urls: Urls
) -> None:
    account = open_account(studio, "PKR")
    bring_in(studio, account, STATEMENT)
    charge = charge_called(studio, "PIXELBENCH", "2026-11-04")
    # 20,876 PKR at 277.5 is 75.23 USD, worked out once from minor units.
    assert charge["booked"] == {"amount_minor": 7523, "currency": "USD"}
    saved = rows(
        urls,
        'select date, "from", "to", rate, source from fx_rates where org_id = %s '
        "and date = '2026-11-04'",
        studio.org_id,
    )
    assert saved == [(date(2026, 11, 4), "USD", "PKR", Decimal("277.5"), BLENDED)]
    asked = len(service.asked)
    assert asked >= 1
    # Everything is covered now: nothing more is asked for.
    bring_in(studio, account, STATEMENT)
    assert studio.get("/v1/charges?limit=5").status_code == 200
    assert len(service.asked) == asked


def test_fetched_rates_are_written_in_the_audit_trail(
    studio: Person, service: Fixed, urls: Urls
) -> None:
    account = open_account(studio, "PKR")
    bring_in(studio, account, STATEMENT)
    events = rows(
        urls,
        "select count(*) from audit_events where org_id = %s and action = 'rate.fetched'",
        studio.org_id,
    )
    assert events[0][0] > 0


def test_rates_are_never_fetched_while_the_company_waits(
    studio: Person, watching: Watching, desk: Any
) -> None:
    """An approval once waited a minute behind a receipt whose reading was asking for rates."""
    watching.org_ids.append(studio.org_id)  # type: ignore[arg-type]
    desk.rates = RateFinder(watching)
    account = open_account(studio, "PKR")
    bring_in(studio, account, STATEMENT)
    # Fetched before the import took its turn, and still used for every row.
    assert charge_called(studio, "PIXELBENCH", "2026-11-04")["booked"] == {
        "amount_minor": 7523,
        "currency": "USD",
    }
    read = desk.add_and_read(studio, "06-pixelbench-nov.pdf")
    assert read["bank"]["match"] is not None, "matched with the rates fetched before its turn"
    assert watching.asked, "the service was asked"
    assert watching.while_locked == 0


def test_the_sample_company_never_asks_the_service(
    person: MakePerson, watching: Watching, desk: Any
) -> None:
    visitor = person()
    opened = visitor.post("/v1/sample")
    assert opened.status_code == 201, opened.text
    visitor.org_id = UUID(opened.json()["id"])
    desk.rates = RateFinder(watching)
    desk.add_and_read(visitor, "03-clifton-grill.jpg")
    assert visitor.get("/v1/charges?limit=5").status_code == 200
    assert watching.asked == [], "it keeps its made-up rate"


def test_a_typed_rate_that_is_backwards_is_refused(studio: Person) -> None:
    from tests.teller import type_rate

    assert type_rate(studio, "2026-12-01").status_code == 201
    # The mistake behind Rs 0.07: 275 typed as the price of one rupee in dollars.
    backwards = type_rate(studio, "2026-12-08", "275", base="PKR", quote="USD")
    assert backwards.status_code == 422
    assert backwards.json()["code"] == "backwards_rate"
    assert "1 USD" in backwards.json()["message"]
    tiny = type_rate(studio, "2026-12-08", "0.0036")
    assert tiny.json()["code"] == "backwards_rate"
    far = type_rate(studio, "2026-12-08", "28.15")
    assert far.json()["code"] == "unlikely_rate"
    assert type_rate(studio, "2026-12-08", "284").status_code == 201


def test_with_the_service_on_a_typed_rate_is_checked_against_its_latest(
    studio: Person, service: Fixed
) -> None:
    from tests.teller import type_rate

    assert type_rate(studio, "2026-12-08", "0.0036").json()["code"] == "backwards_rate"
    assert type_rate(studio, "2026-12-08", "276").status_code == 201


def test_wrong_rates_are_corrected_where_unconfirmed_and_only_listed_where_confirmed(
    owner: MakePerson, desk: Any, urls: Urls
) -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.fix_rates import review
    from tests.teller import confirm, document

    boss = owner("Rate Mixup Studio", "USD")
    receipt = desk.add_and_read(boss, "06-pixelbench-nov.pdf")["id"]
    # Typed before rates were checked: 1 PKR = 281.5 USD, the wrong way round.
    for day in ("2026-11-01", "2026-12-01", "2026-12-08"):
        rows(
            urls,
            'insert into fx_rates (org_id, date, "from", "to", rate, source) '
            "values (%s, %s, 'PKR', 'USD', 281.5, 'Me') returning id",
            boss.org_id,
            day,
        )
    bring_in(boss, open_account(boss, "PKR"), STATEMENT)
    wrong = charge_called(boss, "PIXELBENCH", "2026-11-04")
    assert wrong["booked"]["amount_minor"] > 100_000_000
    opened = document(boss, receipt)
    assert confirm(boss, opened, wrong["id"]).status_code == 200
    internet = charge_called(boss, "OFFICE INTERNET")

    engine = create_engine(urls.admin.replace("postgresql://", "postgresql+psycopg://"))
    with Session(engine) as session:
        listed = review(session, RateFinder(Fixed()), apply=False)
        session.rollback()
    mine = [item for item in listed if item.org_name == "Rate Mixup Studio"]
    assert {item.description for item in mine if item.confirmed} == {"PIXELBENCH SUBSCRIPTION"}
    assert not any(item.corrected for item in mine)
    assert charge_called(boss, "OFFICE INTERNET")["booked"] == internet["booked"]

    with Session(engine) as session:
        listed = review(session, RateFinder(Fixed()), apply=True)
        session.commit()
    engine.dispose()
    mine = [item for item in listed if item.org_name == "Rate Mixup Studio"]
    fixed = [item for item in mine if item.corrected]
    assert fixed
    assert all(not item.confirmed for item in fixed)
    # 18,500 PKR at 277.5 is 66.67 USD.
    assert charge_called(boss, "OFFICE INTERNET")["booked"]["amount_minor"] == 6667
    # The confirmed one is listed, not changed: the owner decides.
    assert charge_called(boss, "PIXELBENCH", "2026-11-04")["booked"] == wrong["booked"]
    valued = rows(
        urls,
        "select count(*) from audit_events where org_id = %s and action = 'charge.valued' "
        "and actor_id is null",
        boss.org_id,
    )
    assert valued[0][0] >= len(fixed)

    # The owner agreed to this one: corrected, its match worked out again, the history kept.
    before_events = rows(urls, "select count(*) from audit_events where org_id = %s", boss.org_id)[
        0
    ][0]
    engine = create_engine(urls.admin.replace("postgresql://", "postgresql+psycopg://"))
    with Session(engine) as session:
        listed = review(session, RateFinder(Fixed()), apply=True, confirmed={UUID(wrong["id"])})
        session.commit()
    engine.dispose()
    done = [item for item in listed if item.org_name == "Rate Mixup Studio" and item.corrected]
    assert [item.description for item in done] == ["PIXELBENCH SUBSCRIPTION"]
    assert all(item.confirmed for item in done)
    # 20,876 PKR at 277.5 is 75.23 USD.
    assert charge_called(boss, "PIXELBENCH", "2026-11-04")["booked"]["amount_minor"] == 7523
    actions = [
        action
        for (action,) in rows(
            urls,
            "select action from audit_events where org_id = %s and entity_id = %s "
            "order by created_at",
            boss.org_id,
            UUID(wrong["id"]),
        )
    ]
    assert actions == ["charge.imported", "charge.matched", "charge.valued", "charge.fee_changed"]
    # The wrong value stays where it was written, in the import's own event.
    imported = rows(
        urls,
        "select after ->> 'base_amount_minor' from audit_events where org_id = %s "
        "and entity_id = %s and action = 'charge.imported'",
        boss.org_id,
        UUID(wrong["id"]),
    )
    assert imported == [(str(wrong["booked"]["amount_minor"]),)]
    assert "match.rate_changed" in [
        action
        for (action,) in rows(
            urls, "select action from audit_events where org_id = %s", boss.org_id
        )
    ]
    after_events = rows(urls, "select count(*) from audit_events where org_id = %s", boss.org_id)
    assert after_events[0][0] > before_events
