"""Exchange rates, fetched or typed, and how they are used. There are no floats here."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from app.domain.money import Currency

# A rate from this many days earlier may still be used. After that nobody guesses.
USABLE_DAYS = 7
# A typed rate further than this from a recent one is refused: 1.2 allows 20% either way.
BELIEVABLE = Decimal("1.2")

type Pair = tuple[Currency, Currency]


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


def missing_days(
    rates: Iterable[Rate], wanted: Iterable[tuple[Currency, Currency, date]]
) -> dict[Pair, list[date]]:
    """For each pair, the days that no rate covers yet, earliest first. A pair is kept as first
    asked for, so that 1 USD = x PKR is fetched, not 1 PKR = x USD."""
    rates = list(rates)
    found: dict[Pair, set[date]] = {}
    seen: dict[frozenset[Currency], Pair] = {}
    for one, other, day in wanted:
        if one == other:
            continue
        pair = seen.setdefault(frozenset((one, other)), (one, other))
        if find_rate(rates, one, other, day) is None:
            found.setdefault(pair, set()).add(day)
    return {pair: sorted(days) for pair, days in found.items()}


def check_typed(typed: Decimal, recent: Decimal | None) -> Literal["backwards", "far"] | None:
    """Whether a typed rate is believable next to a recent one for the same pair and direction."""
    if typed <= 0:
        return "far"
    if recent is None or recent <= 0:
        return None
    if recent / BELIEVABLE <= typed <= recent * BELIEVABLE:
        return None
    if recent / BELIEVABLE <= 1 / typed <= recent * BELIEVABLE:
        return "backwards"
    return "far"
