from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.domain.money import Currency
from app.domain.rates import Rate, convert, dates_to_ask_for, find_rate

USD, PKR, EUR = Currency.USD, Currency.PKR, Currency.EUR
NOW = datetime(2026, 12, 17, tzinfo=UTC)


def rate(on: date, value: str = "281.5", *, later: int = 0) -> Rate:
    return Rate(on, USD, PKR, Decimal(value), "sample", NOW + timedelta(minutes=later))


@pytest.mark.parametrize(
    ("charge", "found"),
    [
        (date(2026, 12, 1), True),
        (date(2026, 12, 8), True),  # Exactly 7 days old
        (date(2026, 12, 9), False),  # 8 days old
        (date(2026, 11, 30), False),  # A later rate is never used
    ],
)
def test_a_rate_is_used_for_up_to_seven_days(charge: date, found: bool) -> None:
    assert (find_rate([rate(date(2026, 12, 1))], USD, PKR, charge) is not None) is found


def test_the_latest_earlier_rate_wins_and_says_its_date() -> None:
    rates = [rate(date(2026, 12, 1), "280"), rate(date(2026, 12, 5), "282")]
    found = find_rate(rates, USD, PKR, date(2026, 12, 7))
    assert found
    assert (found.on, found.rate) == (date(2026, 12, 5), Decimal(282))


def test_a_correction_for_the_same_day_wins() -> None:
    day = date(2026, 12, 1)
    rates = [rate(day, "282", later=5), rate(day, "280")]
    found = find_rate(rates, USD, PKR, day)
    assert found
    assert found.rate == Decimal(282)


def test_it_works_in_both_directions_and_never_through_a_third_currency() -> None:
    day = date(2026, 12, 1)
    typed = rate(day)
    assert find_rate([typed], PKR, USD, day) == typed
    assert convert(63842, typed, USD) == 17971523
    assert convert(17971523, typed, PKR) == 63842
    euros = Rate(day, EUR, PKR, Decimal(300), "sample", NOW)
    assert find_rate([typed, euros], EUR, USD, day) is None


@given(st.integers(-(10**12), 10**12), st.decimals("0.0001", "10000", places=4))
def test_converting_rounds_once_and_keeps_the_sign(amount: int, value: Decimal) -> None:
    typed = Rate(date(2026, 12, 1), USD, PKR, value, "x", NOW)
    result = convert(amount, typed, USD)
    assert isinstance(result, int)
    assert abs(Decimal(result) - amount * value) <= Decimal("0.5")
    assert convert(-amount, typed, USD) == -result


def test_the_fewest_dates_to_type() -> None:
    days = [date(2026, 11, 4), date(2026, 12, 1), date(2026, 12, 8), date(2026, 12, 14)]
    assert dates_to_ask_for(reversed(days)) == [
        date(2026, 11, 4),
        date(2026, 12, 1),
        date(2026, 12, 14),
    ]


# Which days still need a rate, and whether a typed rate is believable


def test_missing_days_are_grouped_by_pair_and_skip_what_is_covered() -> None:
    from app.domain.rates import missing_days

    usd, pkr, eur = Currency.USD, Currency.PKR, Currency.EUR
    have = [rate(date(2026, 12, 10), "281.5")]
    wanted = [
        (usd, pkr, date(2026, 12, 12)),  # covered by the 10th
        (pkr, usd, date(2026, 12, 18)),  # 8 days later: not covered, and the same pair
        (usd, pkr, date(2026, 12, 20)),
        (eur, pkr, date(2026, 12, 12)),
        (pkr, pkr, date(2026, 12, 12)),  # nothing to convert
    ]
    assert missing_days(have, wanted) == {
        (usd, pkr): [date(2026, 12, 18), date(2026, 12, 20)],
        (eur, pkr): [date(2026, 12, 12)],
    }


@pytest.mark.parametrize(
    ("typed", "verdict"),
    [
        ("276.9", None),
        ("290", None),
        ("0.0036", "backwards"),
        ("0.003611", "backwards"),
        ("27.69", "far"),
        ("2769", "far"),
        ("0", "far"),
    ],
)
def test_a_typed_rate_is_checked_against_a_recent_one(typed: str, verdict: str | None) -> None:
    from app.domain.rates import check_typed

    assert check_typed(Decimal(typed), Decimal("276.9")) == verdict


def test_with_nothing_to_compare_only_a_positive_rate_is_needed() -> None:
    from app.domain.rates import check_typed

    assert check_typed(Decimal("276.9"), None) is None
    assert check_typed(Decimal("0.0036"), None) is None
    assert check_typed(Decimal("0"), None) == "far"
