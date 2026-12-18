"""Splitting a cost between projects. Parts always add up to the exact total."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.domain.splits import (
    WHOLE,
    Part,
    SplitError,
    by_amounts,
    by_shares,
    by_weights,
    divide,
    equal,
)

totals = st.integers(min_value=-(10**13), max_value=10**13)
weights = st.lists(st.integers(min_value=0, max_value=10**9), min_size=1, max_size=12).filter(any)


def amounts(parts: list[Part]) -> list[int]:
    return [part.amount_minor for part in parts]


def shares(parts: list[Part]) -> list[int]:
    return [part.share_bp for part in parts]


# The largest remainder method


def test_leftover_units_go_to_the_largest_remainders() -> None:
    # 100 / 3 is 33.33 each. One unit is left, and the first of the three equal remainders gets it.
    assert divide(100, [1, 1, 1]) == [34, 33, 33]
    # 1000 by 1:2 is 333.33 and 666.67. The second has the larger remainder.
    assert divide(1000, [1, 2]) == [333, 667]


def test_ties_go_by_order_so_the_result_never_changes() -> None:
    assert divide(2, [1, 1, 1]) == [1, 1, 0]
    assert divide(5, [1, 1, 1, 1, 1, 1]) == [1, 1, 1, 1, 1, 0]


def test_rounding_each_part_on_its_own_would_lose_a_cent() -> None:
    """$0.01 short if each third were rounded independently."""
    assert sum(divide(1000, [1, 1, 1])) == 1000
    assert [round(1000 / 3)] * 3 != divide(1000, [1, 1, 1])


def test_a_zero_weight_gets_nothing() -> None:
    assert divide(999, [0, 1, 0, 2]) == [0, 333, 0, 666]


def test_nothing_to_divide_by_is_refused() -> None:
    with pytest.raises(SplitError):
        divide(100, [0, 0])
    with pytest.raises(SplitError):
        divide(100, [])
    with pytest.raises(SplitError):
        divide(100, [1, -1])


@given(totals.filter(lambda total: total >= 0), weights)
def test_parts_always_add_up_and_are_whole_numbers(total: int, given_weights: list[int]) -> None:
    parts = divide(total, given_weights)
    assert sum(parts) == total
    assert all(type(part) is int for part in parts)
    # No part is more than one unit away from its exact share.
    whole = sum(given_weights)
    for part, weight in zip(parts, given_weights, strict=True):
        assert abs(part * whole - total * weight) < whole


# The methods


def test_percentages_become_exact_amounts() -> None:
    parts = by_shares(65_757, [4_000, 3_000, 2_000, 1_000])
    assert amounts(parts) == [26_303, 19_727, 13_151, 6_576]
    assert sum(amounts(parts)) == 65_757
    assert shares(parts) == [4_000, 3_000, 2_000, 1_000]


def test_shares_must_make_the_whole() -> None:
    with pytest.raises(SplitError, match="100%"):
        by_shares(1000, [5_000, 4_000])
    with pytest.raises(SplitError):
        by_shares(1000, [12_000, -2_000])


def test_equal_shares() -> None:
    parts = equal(10_000, 3)
    assert shares(parts) == [3_334, 3_333, 3_333]
    assert amounts(parts) == [3_334, 3_333, 3_333]
    assert sum(amounts(equal(10_001, 3))) == 10_001


def test_headcount_and_receipt_lines_are_weights() -> None:
    """4, 3 and 3 people. And lines of $255.37, $191.53, $127.68 and $63.84."""
    by_people = by_weights(100_000, [4, 3, 3])
    assert shares(by_people) == [4_000, 3_000, 3_000]
    assert amounts(by_people) == [40_000, 30_000, 30_000]
    by_lines = by_weights(63_842, [25_537, 19_153, 12_768, 6_384])
    assert shares(by_lines) == [4_000, 3_000, 2_000, 1_000]
    assert sum(amounts(by_lines)) == 63_842


def test_fixed_amounts_stay_as_they_are() -> None:
    parts = by_amounts(10_000, [3_333, 6_667])
    assert amounts(parts) == [3_333, 6_667]
    assert shares(parts) == [3_333, 6_667]


def test_fixed_amounts_must_add_up_to_the_total() -> None:
    with pytest.raises(SplitError, match="add up"):
        by_amounts(10_000, [3_333, 6_666])
    with pytest.raises(SplitError):
        by_amounts(10_000, [11_000, -1_000])


def test_a_refund_splits_the_positive_amount_and_negates_the_parts() -> None:
    assert amounts(by_shares(-1000, [3_334, 3_333, 3_333])) == [-334, -333, -333]
    assert amounts(equal(-100, 3)) == [-34, -33, -33]
    assert shares(equal(-100, 3)) == [3_334, 3_333, 3_333]
    assert amounts(by_amounts(-1000, [-400, -600])) == [-400, -600]
    with pytest.raises(SplitError):
        by_amounts(-1000, [400, -1400])


def test_one_project_takes_it_all() -> None:
    assert amounts(by_shares(12_345, [WHOLE])) == [12_345]
    assert amounts(equal(0, 2)) == [0, 0]
    with pytest.raises(SplitError, match="nothing to split"):
        by_amounts(0, [0, 0])


# Properties


@given(totals, weights)
def test_every_method_adds_up_to_the_total_and_the_whole(
    total: int, given_weights: list[int]
) -> None:
    for parts in (
        by_weights(total, given_weights),
        equal(total, len(given_weights)),
        by_shares(total, shares(by_weights(total, given_weights))),
    ):
        assert sum(amounts(parts)) == total
        assert sum(shares(parts)) == WHOLE
        assert all(type(value) is int for value in amounts(parts) + shares(parts))
        # A refund's parts all go the same way as its total.
        assert all(amount * total >= 0 for amount in amounts(parts))


@given(totals.filter(bool), weights)
def test_fixed_amounts_round_trip(total: int, given_weights: list[int]) -> None:
    chosen = amounts(by_weights(total, given_weights))
    parts = by_amounts(total, chosen)
    assert amounts(parts) == chosen
    assert sum(shares(parts)) == WHOLE


@given(totals, weights)
def test_the_same_input_always_gives_the_same_parts(total: int, given_weights: list[int]) -> None:
    assert by_weights(total, given_weights) == by_weights(total, list(given_weights))
    assert by_weights(total, given_weights) == by_weights(total, given_weights)


def test_equal_parts_differ_by_one_minor_unit_at_most() -> None:
    """Weights divide the amount itself, not rounded shares of it."""
    parts = equal(2_435_500, 3)
    assert [part.amount_minor for part in parts] == [811_834, 811_833, 811_833]
    assert [part.share_bp for part in parts] == [3_334, 3_333, 3_333]


def test_headcount_divides_the_amount_by_people() -> None:
    parts = by_weights(900, [4, 2, 3])
    assert [part.amount_minor for part in parts] == [400, 200, 300]
    assert sum(part.share_bp for part in parts) == 10_000
