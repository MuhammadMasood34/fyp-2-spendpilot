"""Exchange rates that a person typed, and how they are used. There are no floats here."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from app.domain.money import Currency

# A rate from this many days earlier may still be used. After that nobody guesses.
USABLE_DAYS = 7


@dataclass(frozen=True)
class Rate:
    """1 `base` is worth `rate` `quote` on this date: 1 USD is 281.5 PKR."""

    on: date
    base: Currency
    quote: Currency
    rate: Decimal
    source: str
    added_at: datetime


def find_rate(rates: Iterable[Rate], one: Currency, other: Currency, on: date) -> Rate | None:
    """The rate for this date, or the latest earlier one up to 7 days old. Either direction works.

    When a date was typed twice, the newest one counts.
    """
    usable = [
        rate
        for rate in rates
        if {rate.base, rate.quote} == {one, other}
        and on - timedelta(days=USABLE_DAYS) <= rate.on <= on
    ]
    return max(usable, key=lambda rate: (rate.on, rate.added_at), default=None)


def convert(amount_minor: int, rate: Rate, source: Currency) -> int:
    """Every supported currency has two decimals, so minor units convert directly."""
    exact = exact_value(amount_minor, rate, source)
    return int(exact.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def exact_value(amount_minor: int, rate: Rate, source: Currency) -> Decimal:
    amount = Decimal(amount_minor)
    return amount * rate.rate if source == rate.base else amount / rate.rate


def dates_to_ask_for(missing: Iterable[date]) -> list[date]:
    """The fewest dates that would cover them all, earliest first."""
    asked: list[date] = []
    for day in sorted(set(missing)):
        if not asked or day > asked[-1] + timedelta(days=USABLE_DAYS):
            asked.append(day)
    return asked
