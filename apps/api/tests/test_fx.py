"""Rates from Frankfurter, without the network: every answer here is a recorded shape."""

import json
from datetime import date
from decimal import Decimal
from typing import Any

import httpx
import pytest

from app.domain.money import Currency
from app.fx import BLENDED, SBP, Frankfurter, RateFinder, RatesUnavailable

USD, PKR, EUR = Currency.USD, Currency.PKR, Currency.EUR


def source(answers: dict[str, Any], asked: list[dict[str, str]] | None = None) -> Frankfurter:
    def handle(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        if asked is not None:
            asked.append(params)
        answer = answers["sbp" if params.get("providers") == "SBP" else "blended"]
        if isinstance(answer, int):
            return httpx.Response(answer, json={"status": answer, "message": "no"})
        return httpx.Response(200, text=json.dumps(answer))

    return Frankfurter(
        "https://rates.test", client=httpx.Client(transport=httpx.MockTransport(handle))
    )


def row(day: str, value: float | str, base: str = "USD", quote: str = "PKR") -> dict[str, Any]:
    return {"date": day, "base": base, "quote": quote, "rate": value}


def test_pkr_comes_from_the_state_bank_first_with_its_own_date() -> None:
    asked: list[dict[str, str]] = []
    rates = source({"sbp": [row("2026-10-30", 277.0589286)], "blended": []}, asked).fetch(
        USD, PKR, date(2026, 10, 31), date(2026, 10, 31)
    )
    assert [(r.on, r.base, r.quote, r.rate, r.source) for r in rates] == [
        (date(2026, 10, 30), USD, PKR, Decimal("277.0589286"), SBP)
    ]
    # Only dates and currencies are sent.
    assert asked == [
        {
            "providers": "SBP",
            "base": "USD",
            "quotes": "PKR",
            "from": "2026-10-24",
            "to": "2026-10-31",
        }
    ]


def test_when_the_state_bank_has_not_published_the_blended_rate_fills_the_gap() -> None:
    asked: list[dict[str, str]] = []
    rates = source(
        {"sbp": [row("2026-11-30", 276.7071429)], "blended": [row("2026-12-18", 276.88)]}, asked
    ).fetch(USD, PKR, date(2026, 12, 18), date(2026, 12, 18))
    assert [(r.on, r.source) for r in rates] == [
        (date(2026, 11, 30), SBP),
        (date(2026, 12, 18), BLENDED),
    ]
    assert asked[1] == {"base": "USD", "quotes": "PKR", "from": "2026-12-11", "to": "2026-12-18"}


def test_other_pairs_use_the_blended_rate_only() -> None:
    asked: list[dict[str, str]] = []
    rates = source({"blended": [row("2026-12-18", "0.85", "USD", "EUR")]}, asked).fetch(
        USD, EUR, date(2026, 12, 18), date(2026, 12, 18)
    )
    assert [r.source for r in rates] == [BLENDED]
    assert "providers" not in asked[0]


def test_numbers_are_read_as_decimals_never_floats() -> None:
    rates = source({"blended": [row("2026-12-18", 0.8512345678901, "USD", "EUR")]}).fetch(
        USD, EUR, date(2026, 12, 18), date(2026, 12, 18)
    )
    assert rates[0].rate == Decimal("0.8512345678901")


def test_rows_for_another_pair_or_beyond_the_range_are_ignored() -> None:
    rates = source(
        {"blended": [row("2026-12-18", 1, "EUR", "GBP"), row("2026-12-25", 270), row("bad", 1)]}
    ).fetch(USD, EUR, date(2026, 12, 18), date(2026, 12, 18))
    assert rates == []


@pytest.mark.parametrize("answer", [500, 422, {"not": "a list"}])
def test_a_failing_service_says_so(answer: Any) -> None:
    with pytest.raises(RatesUnavailable):
        source({"sbp": answer, "blended": answer}).fetch(
            USD, PKR, date(2026, 12, 18), date(2026, 12, 18)
        )


def test_the_finder_asks_once_an_hour_for_days_that_had_nothing() -> None:
    asked: list[dict[str, str]] = []
    finder = RateFinder(source({"sbp": [], "blended": []}, asked))
    wanted = {(USD, PKR): [date(2026, 12, 18)]}
    assert finder.fetch(wanted) == []
    assert finder.fetch(wanted) == []
    assert len(asked) == 2  # The state bank and the blended rate, once.


def test_the_finder_keeps_going_when_the_service_fails() -> None:
    finder = RateFinder(source({"sbp": 500, "blended": 500}))
    assert finder.fetch({(USD, PKR): [date(2026, 12, 18)]}) == []


def test_latest_is_the_reference_for_a_typed_rate() -> None:
    found = source({"blended": [row("2026-12-19", 276.9)]}).latest(USD, PKR)
    assert found is not None
    assert found.rate == Decimal("276.9")
