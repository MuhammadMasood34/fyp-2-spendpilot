"""Each rule just above and just below its limit."""

from datetime import date, timedelta
from uuid import uuid4

from app.domain.payment_check import Payment, find

START = date(2026, 11, 1)


def pay(day: int, amount: int, seller: str = "metro") -> Payment:
    return Payment(uuid4(), START + timedelta(days=day), seller, seller.title(), amount)


def show(amount: int) -> str:
    return f"Rs {amount // 100:,}"


def rules(payments: list[Payment]) -> list[str]:
    return [flag.rule for flag in find(payments, show)]


def test_rule_1_same_amount_within_three_days() -> None:
    first = pay(0, 2_435_500, "codevault")
    assert rules([first, pay(3, 2_435_500, "codevault")]) == ["twice"]
    assert rules([first, pay(4, 2_435_500, "codevault")]) == []
    flagged = find([first, later := pay(2, 2_435_500, "codevault")], show)[0]
    assert flagged.charge_id == later.charge_id  # the later one


def test_rule_2_twice_the_usual_needs_three_earlier() -> None:
    usual = [pay(0, 1_900_000), pay(10, 2_000_000), pay(20, 1_950_000)]
    flags = find([*usual, pay(30, 3_900_001)], show)
    assert [flag.rule for flag in flags] == ["usual"]
    assert flags[0].words == "Rs 39,000. You usually pay Metro about Rs 19,500."
    assert rules([*usual, pay(30, 3_900_000)]) == []  # exactly twice is not above
    assert rules([*usual[:2], pay(30, 9_000_000)]) == []  # only two earlier


def test_rule_3_new_seller_far_above_the_highest_needs_ten_earlier() -> None:
    earlier = [pay(day, 1_000_000, f"seller{day}") for day in range(10)]
    assert rules([*earlier, pay(20, 1_500_001, "skyline")]) == ["new"]
    assert rules([*earlier, pay(20, 1_500_000, "skyline")]) == []
    assert rules([*earlier[:9], pay(20, 9_000_000, "skyline")]) == []


def test_rule_4_three_on_one_day_is_one_flag() -> None:
    three = [pay(5, 100_000, "zipway"), pay(5, 120_000, "zipway"), pay(5, 90_000, "zipway")]
    flags = find(three, show)
    assert [flag.rule for flag in flags] == ["many"]
    assert len(flags[0].charge_ids) == 3
    assert rules(three[:2]) == []


def test_running_twice_gives_the_same_keys() -> None:
    payments = [pay(0, 2_435_500, "codevault"), pay(2, 2_435_500, "codevault")]
    assert [flag.key for flag in find(payments, show)] == [
        flag.key for flag in find(list(reversed(payments)), show)
    ]
