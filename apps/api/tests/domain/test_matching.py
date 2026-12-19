"""Matching, mostly on cases that are not in sample-data."""

import random
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid5

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.domain.matching import (
    CONFIDENT,
    AmountFit,
    Candidate,
    ChargeFacts,
    History,
    ReceiptFacts,
    VendorFit,
    has_room,
    propose,
    score_pair,
    vendor_of_text,
)
from app.domain.money import Currency
from app.domain.rates import Rate

USD, PKR, AED = Currency.USD, Currency.PKR, Currency.AED
SPACE = UUID(int=7)
CARD, OTHER_CARD = uuid5(SPACE, "card"), uuid5(SPACE, "other card")
NOW = datetime(2026, 9, 30, tzinfo=UTC)
DAY = date(2026, 9, 10)
RATES = [Rate(DAY, USD, PKR, Decimal("300"), "test", NOW)]
NOTHING = History()


def receipt(name: str, vendor: str, on: date, total: int, currency: Currency = PKR) -> ReceiptFacts:
    return ReceiptFacts(uuid5(SPACE, name), uuid5(SPACE, vendor), (vendor,), on, currency, total)


def charge(name: str, text: str, on: date, amount: int, account: UUID = CARD) -> ChargeFacts:
    return ChargeFacts(uuid5(SPACE, name), account, on, text, PKR, amount)


def days(count: int) -> timedelta:
    return timedelta(days=count)


def pairs(found: list[Candidate]) -> set[tuple[UUID, UUID]]:
    return {(item.receipt_id, item.charge_id) for item in found}


# Two similar charges from one vendor


def test_two_similar_charges_go_to_their_own_receipts() -> None:
    """Taking the best charge for each receipt in turn would swap or drop one."""
    first = receipt("first", "Harbor Coffee", DAY, 45000)
    second = receipt("second", "Harbor Coffee", DAY + days(2), 45000)
    one = charge("one", "HARBOR COFFEE KHI", DAY + days(1), 45000)
    two = charge("two", "HARBOR COFFEE KHI", DAY + days(3), 45000)
    expected = {(first.id, one.id), (second.id, two.id)}
    for receipts in ([first, second], [second, first]):
        for charges in ([one, two], [two, one]):
            assert pairs(propose(receipts, charges, RATES, NOTHING)) == expected


def test_one_receipt_and_two_similar_charges() -> None:
    only = receipt("only", "Harbor Coffee", DAY, 45000)
    same_day = charge("one", "HARBOR COFFEE KHI", DAY, 45000)
    next_day = charge("two", "HARBOR COFFEE KHI", DAY + days(1), 45000)
    found = propose([only], [next_day, same_day], RATES, NOTHING)
    assert pairs(found) == {(only.id, same_day.id)}
    assert not found[0].confident, "the other one is nearly as likely, so a person should look"


def test_similar_amounts_in_another_currency_are_not_swapped() -> None:
    big = receipt("big", "Skylark Cloud", DAY, 10000, USD)
    small = receipt("small", "Skylark Cloud", DAY, 9800, USD)
    for_big = charge("for big", "SKYLARK CLOUD SG", DAY + days(1), 3090000)  # 3.0% fee
    for_small = charge("for small", "SKYLARK CLOUD SG", DAY + days(1), 3028200)  # 3.0% fee
    learned = History(usual_fee_bp={CARD: 300})
    # 30,900 is also 5.1% over the smaller receipt, so each could pass alone.
    found = propose([small, big], [for_small, for_big], RATES, learned)
    assert pairs(found) == {(big.id, for_big.id), (small.id, for_small.id)}


# Posted late


@pytest.mark.parametrize(("late", "found"), [(0, True), (7, True), (10, True), (11, False)])
def test_a_charge_posted_days_late(late: int, found: bool) -> None:
    bill = receipt("bill", "Skylark Cloud", DAY, 250000)
    posted = charge("posted", "SKYLARK CLOUD", DAY + days(late), 250000)
    assert bool(propose([bill], [posted], RATES, NOTHING)) is found


@pytest.mark.parametrize(("early", "found"), [(3, True), (4, False)])
def test_a_charge_posted_before_the_invoice_date(early: int, found: bool) -> None:
    bill = receipt("bill", "Skylark Cloud", DAY, 250000)
    posted = charge("posted", "SKYLARK CLOUD", DAY - days(early), 250000)
    assert bool(propose([bill], [posted], RATES, NOTHING)) is found


# Exchange rates


@pytest.mark.parametrize(("age", "fit"), [(7, AmountFit.CONVERTED), (8, AmountFit.NO_RATE)])
def test_a_rate_seven_days_old_is_used_and_one_of_eight_is_not(age: int, fit: AmountFit) -> None:
    bill = receipt("bill", "Skylark Cloud", DAY + days(age), 10000, USD)
    posted = charge("posted", "SKYLARK CLOUD", DAY + days(age), 3090000)
    result = score_pair(bill, posted, RATES, NOTHING)
    assert result.reasons.amount is fit
    assert bool(propose([bill], [posted], RATES, NOTHING)) is (fit is AmountFit.CONVERTED)


def test_without_a_rate_nothing_is_proposed_and_nothing_is_guessed() -> None:
    bill = receipt("bill", "Skylark Cloud", DAY, 10000, USD)
    posted = charge("posted", "SKYLARK CLOUD", DAY, 3090000)
    result = score_pair(bill, posted, [], NOTHING)
    assert result.reasons.amount is AmountFit.NO_RATE
    assert (result.rate, result.reasons.converted_minor, result.reasons.fee_bp) == (None,) * 3
    assert propose([bill], [posted], [], NOTHING) == []


def test_the_fee_is_worked_out_and_the_rate_is_kept() -> None:
    bill = receipt("bill", "Skylark Cloud", DAY, 10000, USD)
    posted = charge("posted", "SKYLARK CLOUD", DAY + days(2), 3090000)
    (found,) = propose([bill], [posted], RATES, NOTHING)
    assert found.rate == RATES[0]
    assert found.reasons.converted_minor == 3000000
    assert (found.reasons.fee_minor, found.reasons.fee_bp) == (90000, 300)


@pytest.mark.parametrize(
    ("taken", "fits"),
    [(2990000, False), (3000000, True), (3180000, True), (3190000, False)],
)
def test_only_a_fee_from_0_to_6_percent_is_believable(taken: int, fits: bool) -> None:
    bill = receipt("bill", "Skylark Cloud", DAY, 10000, USD)
    posted = charge("posted", "SKYLARK CLOUD", DAY, taken)
    assert bool(propose([bill], [posted], RATES, NOTHING)) is fits


def test_whole_rupees_are_rounding_and_not_a_fee() -> None:
    bill = receipt("bill", "Skylark Cloud", DAY, 10001, USD)  # Rs 30,003.00
    down = charge("down", "SKYLARK CLOUD", DAY, 3000300)
    assert score_pair(bill, down, RATES, NOTHING).reasons.fee_bp == 0
    odd = receipt("odd", "Harbor Coffee", DAY, 45050)
    paid = charge("paid", "HARBOR COFFEE", DAY, 45100)
    assert score_pair(odd, paid, RATES, NOTHING).reasons.amount is AmountFit.ROUNDED


def test_an_accounts_usual_fee_makes_its_matches_confident() -> None:
    bill = receipt("bill", "Skylark Cloud", DAY, 10000, USD)
    posted = charge("posted", "SKYLARK CLOUD", DAY, 3090000)
    assert not propose([bill], [posted], RATES, NOTHING)[0].confident
    learned = History(usual_fee_bp={CARD: 300})
    (found,) = propose([bill], [posted], RATES, learned)
    assert found.confident
    assert found.reasons.usual_fee


# The wrong vendor


WRONG = charge("wrong", "HARBOR BOOKS KHI", DAY, 1238000)


def test_a_wrong_vendor_with_nearly_the_same_amount_loses_to_the_right_one() -> None:
    meal = receipt("meal", "Harbor Kitchen House", DAY, 1234500)
    right = charge("right", "POS HARBOR KITCHEN KHI", DAY + days(1), 1234500)
    assert pairs(propose([meal], [WRONG, right], RATES, NOTHING)) == {(meal.id, right.id)}


def test_a_wrong_vendor_with_nearly_the_same_amount_is_not_second_best() -> None:
    """The right charge has not been imported yet. Proposing nothing is the right answer."""
    meal = receipt("meal", "Harbor Kitchen House", DAY, 1234500)
    assert propose([meal], [WRONG], RATES, NOTHING) == []


def test_a_wrong_vendor_inside_the_fee_range_is_not_proposed() -> None:
    """Rs 30,900 looks like $100 with a 3% fee, but it went to somebody else."""
    bill = receipt("bill", "Skylark Cloud", DAY, 10000, USD)
    other = charge("other", "MARINA DENTAL CLINIC", DAY, 3090000)
    learned = History(usual_fee_bp={CARD: 300})
    result = score_pair(bill, other, RATES, learned)
    assert result.reasons.vendor is VendorFit.DIFFERENT
    assert propose([bill], [other], RATES, learned) == []


def test_the_exact_amount_alone_is_not_enough() -> None:
    bill = receipt("bill", "Skylark Cloud", DAY, 2000000)
    cash = charge("cash", "ATM WITHDRAWAL", DAY, 2000000)
    assert propose([bill], [cash], RATES, NOTHING) == []


def test_a_description_confirmed_before_is_known() -> None:
    bill = receipt("bill", "Skylark Cloud", DAY, 250000)
    odd_name = charge("odd", "PDL*SKYL 8842", DAY, 250000)
    assert propose([bill], [odd_name], RATES, NOTHING) == []
    assert bill.vendor_id
    learned = History(descriptions={bill.vendor_id: ["PDL*SKYL 8842"]})
    (found,) = propose([bill], [odd_name], RATES, learned)
    assert found.reasons.vendor is VendorFit.KNOWN


# Remembering cleaned bank text (the owner's rules of 18 December 2026)

NORTHWIND = "Northwind Traders"


def taught(*texts: str, vendor: str = NORTHWIND) -> History:
    return History(descriptions={uuid5(SPACE, vendor): list(texts)})


def test_cleaned_text_teaches_the_next_reference_number() -> None:
    """ "PDL4662 HOLDINGS" once taught nothing about "PDL4663 HOLDINGS"."""
    bill = receipt("bill", NORTHWIND, DAY, 250000)
    next_one = charge("next", "PDL4663 HOLDINGS", DAY, 250000)
    assert propose([bill], [next_one], RATES, NOTHING) == []
    (found,) = propose([bill], [next_one], RATES, taught("PDL4662 HOLDINGS"))
    assert found.reasons.vendor is VendorFit.LEARNED


def test_cleaned_text_leaves_out_generic_words_cities_and_countries() -> None:
    bill = receipt("bill", NORTHWIND, DAY, 250000)
    later = charge("later", "POS NWT SERVICES LAHORE PK 9921", DAY, 250000)
    (found,) = propose([bill], [later], RATES, taught("NWT SERVICES KARACHI 4471"))
    assert found.reasons.vendor is VendorFit.LEARNED


def test_cleaned_text_needs_four_letters_that_identify_the_vendor() -> None:
    bill = receipt("bill", NORTHWIND, DAY, 250000)
    later = charge("later", "POS ABC 9921 KHI", DAY, 250000)
    assert propose([bill], [later], RATES, taught("CARD PAYMENT ABC 4471")) == []


def test_cleaned_text_confirmed_for_two_vendors_is_unknown_for_both() -> None:
    bill = receipt("bill", NORTHWIND, DAY, 250000)
    later = charge("later", "PDL4663 HOLDINGS", DAY, 250000)
    both = History(
        descriptions={
            uuid5(SPACE, NORTHWIND): ["PDL4662 HOLDINGS"],
            uuid5(SPACE, "Marina Dental"): ["PDL1200 HOLDINGS"],
        }
    )
    assert propose([bill], [later], RATES, both) == []
    other = receipt("other", "Marina Dental", DAY, 250000)
    assert propose([other], [later], RATES, both) == []


def test_cleaned_text_for_another_vendor_teaches_this_one_nothing() -> None:
    bill = receipt("bill", NORTHWIND, DAY, 250000)
    later = charge("later", "PDL4663 HOLDINGS", DAY, 250000)
    assert propose([bill], [later], RATES, taught("PDL4662 HOLDINGS", vendor="Marina")) == []


def test_a_match_that_relies_only_on_cleaned_text_is_never_confident() -> None:
    bill = receipt("bill", NORTHWIND, DAY, 250000)
    later = charge("later", "PDL4663 HOLDINGS", DAY, 250000)
    history = taught("PDL4662 HOLDINGS")
    (found,) = propose([bill], [later], RATES, history)
    assert found.score >= CONFIDENT
    assert not found.confident
    # The same text exactly, or a name that fits by itself, can still be.
    again = charge("again", "PDL4662 HOLDINGS", DAY, 250000)
    (exact,) = propose([bill], [again], RATES, history)
    assert exact.reasons.vendor is VendorFit.KNOWN
    assert exact.confident
    named = charge("named", "NORTHWIND TRADERS KHI", DAY, 250000)
    (alike,) = propose([bill], [named], RATES, history)
    assert alike.reasons.vendor is VendorFit.ALIKE
    assert alike.confident


# Never confident while something else could fit (the owner's rule of 18 December 2026)


def test_never_confident_when_another_charge_could_also_be_proposed() -> None:
    """However far ahead it scores. A 0.15 lead once let a wrong one through."""
    bill = receipt("bill", "Summit Design Studio", DAY, 250000)
    best = charge("best", "SUMMIT DESIGN STUDIO", DAY, 250000)
    weaker = charge("weaker", "SUMMIT STUDIOS", DAY + days(5), 250000)
    assert score_pair(bill, weaker, RATES, NOTHING).can_be_proposed
    lead = (
        score_pair(bill, best, RATES, NOTHING).score
        - score_pair(bill, weaker, RATES, NOTHING).score
    )
    assert lead >= 1_500
    (found,) = propose([bill], [best, weaker], RATES, NOTHING)
    assert found.charge_id == best.id
    assert not found.confident
    (alone,) = propose([bill], [best], RATES, NOTHING)
    assert alone.confident


def test_never_confident_when_another_receipt_could_also_be_proposed() -> None:
    bill = receipt("bill", "Summit Design Studio", DAY, 250000)
    twin = receipt("twin", "Summit Design Studio", DAY - days(3), 250000)
    paid = charge("paid", "SUMMIT DESIGN STUDIO", DAY, 250000)
    assert score_pair(twin, paid, RATES, NOTHING).can_be_proposed
    (found,) = propose([bill, twin], [paid], RATES, NOTHING)
    assert found.receipt_id == bill.id
    assert not found.confident


def test_a_charge_that_could_not_be_proposed_is_no_rival() -> None:
    bill = receipt("bill", "Summit Design Studio", DAY, 250000)
    best = charge("best", "SUMMIT DESIGN STUDIO", DAY, 250000)
    unrelated = charge("unrelated", "MARINA DENTAL", DAY, 250000)
    (found,) = propose([bill], [best, unrelated], RATES, NOTHING)
    assert found.confident


def test_never_confident_while_a_charge_with_no_rate_could_be_the_one() -> None:
    """Its amount can't be checked yet, so it can't be ruled out (the owner's rule of 19 December
    2026). It is never proposed itself either."""
    bill = receipt("bill", "Summit Design Studio", DAY, 250000)
    best = charge("best", "SUMMIT DESIGN STUDIO", DAY, 250000)
    unpriced = ChargeFacts(uuid5(SPACE, "dirhams"), CARD, DAY, "SUMMIT DESIGN STUDIO", AED, 3100)
    assert score_pair(bill, unpriced, RATES, NOTHING).reasons.amount is AmountFit.NO_RATE
    (found,) = propose([bill], [best, unpriced], RATES, NOTHING)
    assert found.charge_id == best.id
    assert not found.confident


def test_a_charge_with_no_rate_from_another_vendor_is_no_rival() -> None:
    bill = receipt("bill", "Summit Design Studio", DAY, 250000)
    best = charge("best", "SUMMIT DESIGN STUDIO", DAY, 250000)
    unpriced = ChargeFacts(uuid5(SPACE, "dirhams"), CARD, DAY, "MARINA DENTAL", AED, 3100)
    (found,) = propose([bill], [best, unpriced], RATES, NOTHING)
    assert found.confident


# Refunds, rejections and room


def test_a_refund_never_matches_a_purchase() -> None:
    credit = receipt("credit", "Skylark Cloud", DAY, -10000, USD)
    bought = charge("bought", "SKYLARK CLOUD", DAY, 3000000)
    back = charge("back", "SKYLARK CLOUD REFUND", DAY + days(2), -3000000)
    assert pairs(propose([credit], [bought, back], RATES, NOTHING)) == {(credit.id, back.id)}


def test_a_pair_a_person_turned_down_is_not_proposed_again() -> None:
    only = receipt("only", "Harbor Coffee", DAY, 45000)
    one = charge("one", "HARBOR COFFEE KHI", DAY, 45000)
    two = charge("two", "HARBOR COFFEE KHI", DAY + days(1), 45000)
    found = propose([only], [one, two], RATES, NOTHING, {(only.id, one.id)})
    assert pairs(found) == {(only.id, two.id)}


def test_a_charge_takes_one_receipt_for_now() -> None:
    assert has_room([])
    assert not has_room([45000])


# Whatever goes in

amounts = st.integers(1, 40).map(lambda n: n * 12500)
names = st.sampled_from(["Harbor Coffee", "Skylark Cloud", "Marina Dental"])
offsets = st.integers(0, 14)


@settings(max_examples=150)
@given(
    st.lists(st.tuples(names, offsets, amounts, st.booleans()), max_size=8),
    st.lists(st.tuples(names, offsets, amounts), max_size=8),
    st.randoms(use_true_random=False),
)
def test_the_order_does_not_matter_and_nothing_is_used_twice(
    some_receipts: list[Any], some_charges: list[Any], chance: random.Random
) -> None:
    receipts = [
        receipt(f"r{n}", name, DAY + days(off), total // 300 if dollars else total,
                USD if dollars else PKR)
        for n, (name, off, total, dollars) in enumerate(some_receipts)
    ]  # fmt: skip
    charges = [
        charge(f"c{n}", name.upper(), DAY + days(off), amount)
        for n, (name, off, amount) in enumerate(some_charges)
    ]
    found = propose(receipts, charges, RATES, NOTHING)
    chance.shuffle(receipts)
    chance.shuffle(charges)
    assert propose(receipts, charges, RATES, NOTHING) == found
    assert len({item.receipt_id for item in found}) == len(found)
    assert len({item.charge_id for item in found}) == len(found)
    for item in found:
        numbers = (item.score, item.reasons.fee_minor, item.reasons.converted_minor or 0)
        assert all(type(number) is int for number in numbers)
        assert 0 <= item.score <= 10_000


def test_thousands_of_charges_are_fast() -> None:
    shop = "Harbor Coffee"
    receipts = [receipt(f"r{n}", shop, DAY + days(n % 60), 45000 + n) for n in range(400)]
    charges = [
        charge(f"c{n}", shop.upper(), DAY + days(n % 60), 45000 + n % 400) for n in range(4000)
    ]
    started = datetime.now(UTC)
    found = propose(receipts, charges, RATES, NOTHING)
    assert len(found) == 400
    assert datetime.now(UTC) - started < timedelta(seconds=15)


def test_the_scores_reported_by_make_eval_hold() -> None:
    """The targets are the ones in docs/AI.md. The made-up pairs were never used for tuning."""
    from app.evaluate_matching import conditions, made_up, samples

    assert all(conditions(samples()).values())
    score = made_up()
    assert score.should == 500
    assert score.precision >= 90
    assert score.confident_precision >= 98


# A charge with no receipt, for rules and split suggestions


def test_a_charge_takes_its_vendor_from_text_a_person_confirmed() -> None:
    assert vendor_of_text(taught("MODELYARD* API USAGE"), "modelyard* api-usage") == uuid5(
        SPACE, NORTHWIND
    )


def test_a_charge_takes_no_vendor_from_cleaned_text_alone() -> None:
    """Cleaned text is enough to propose a match, never to name the vendor by itself."""
    assert vendor_of_text(taught("PDL4662 HOLDINGS"), "PDL4663 HOLDINGS") is None


def test_text_confirmed_for_two_vendors_names_neither() -> None:
    both = History(
        descriptions={
            uuid5(SPACE, NORTHWIND): ["SHARED GATEWAY"],
            uuid5(SPACE, "Marina Dental"): ["Shared Gateway"],
        }
    )
    assert vendor_of_text(both, "SHARED GATEWAY") is None
    assert vendor_of_text(NOTHING, "SHARED GATEWAY") is None
