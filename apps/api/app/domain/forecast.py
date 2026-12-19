"""What a project will have cost by the end of the month.

Subscriptions are counted once: what was charged, or what is expected if it hasn't come yet. The
rest of the spend so far is projected over the days left. Owner's rules of 18 December 2026.
"""

import calendar
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from uuid import UUID

# Too few days to say anything about the rest of the month.
QUIET_DAYS = 5
# Last month's charge is within this share of the month before's, up or down.
SIMILAR_PERCENT = 30


@dataclass(frozen=True)
class Cost:
    """One charge's cost to a project."""

    vendor_id: UUID | None
    day: date
    amount_minor: int


@dataclass(frozen=True)
class Subscription:
    vendor_id: UUID
    amount_minor: int
    charged: bool  # False when it is what is expected


@dataclass(frozen=True)
class Forecast:
    subscriptions: list[Subscription]
    rest_so_far_minor: int
    days_passed: int
    days_left: int
    rest_later_minor: int

    @property
    def total_minor(self) -> int:
        fixed = sum(item.amount_minor for item in self.subscriptions)
        return fixed + self.rest_so_far_minor + self.rest_later_minor


def month_before(month: date) -> date:
    return (month - timedelta(days=1)).replace(day=1)


def month_after(month: date) -> date:
    return (month + timedelta(days=32)).replace(day=1)


def subscriptions(
    history: Iterable[tuple[UUID, date, int]], month: date, marked: Collection[UUID]
) -> set[UUID]:
    """Vendors charged once in each of the two months before, for amounts within 30%, and those an
    owner marked as monthly."""
    last, before = month_before(month), month_before(month_before(month))
    seen: dict[UUID, dict[date, list[int]]] = defaultdict(lambda: defaultdict(list))
    for vendor, day, amount in history:
        seen[vendor][day.replace(day=1)].append(amount)
    found = set(marked)
    for vendor, months in seen.items():
        one, two = months.get(before, []), months.get(last, [])
        if len(one) == 1 and len(two) == 1:
            first, then = abs(one[0]), abs(two[0])
            if abs(then - first) * 100 <= SIMILAR_PERCENT * first:
                found.add(vendor)
    return found


def forecast(
    costs: Sequence[Cost],
    month: date,
    today: date,
    subscriptions: Collection[UUID],
    expected: Mapping[UUID, int],
) -> Forecast | None:
    """None during the first five days of the month, when there is too little to go on.

    expected is each subscription's cost to this project last month.
    """
    length = calendar.monthrange(month.year, month.month)[1]
    if today < month:
        return None
    passed = length if today >= month_after(month) else today.day
    if passed <= QUIET_DAYS:
        return None
    charged: dict[UUID, int] = {}
    rest = 0
    for cost in costs:
        if cost.vendor_id is not None and cost.vendor_id in subscriptions:
            charged[cost.vendor_id] = charged.get(cost.vendor_id, 0) + cost.amount_minor
        else:
            rest += cost.amount_minor
    fixed = [Subscription(vendor, amount, True) for vendor, amount in charged.items()]
    fixed += [
        Subscription(vendor, expected[vendor], False)
        for vendor in sorted(subscriptions, key=str)
        if vendor not in charged and expected.get(vendor)
    ]
    left = length - passed
    later = _round(rest * left, passed)
    return Forecast(fixed, rest, passed, left, later)


def _round(top: int, bottom: int) -> int:
    """top / bottom, half away from zero."""
    whole, part = divmod(abs(top), bottom)
    value = whole + (1 if part * 2 >= bottom else 0)
    return -value if top < 0 else value


def passes_budget_on(
    spent_minor: int, forecast_minor: int, budget_minor: int | None, today: date, month: date
) -> date | None:
    """The day this month's costs will reach the budget, if they keep to the forecast's pace.

    None when there is no budget, the forecast stays inside it, it is already passed, or the
    month is not this one. The pace is what the forecast adds for the days left, spread evenly.
    """
    if not budget_minor or budget_minor <= 0 or forecast_minor <= budget_minor:
        return None
    if spent_minor >= budget_minor or not (month <= today < month_after(month)):
        return None
    length = calendar.monthrange(month.year, month.month)[1]
    days_left = length - today.day
    still_to_come = forecast_minor - spent_minor
    if days_left <= 0 or still_to_come <= 0:
        return None
    # Smallest whole number of days whose share of what is to come covers the gap.
    days = -(-(budget_minor - spent_minor) * days_left // still_to_come)
    return today + timedelta(days=min(days, days_left))
