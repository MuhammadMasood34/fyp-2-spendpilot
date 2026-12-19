"""Subscriptions: payments that repeat once a month, found from the charges themselves.

A payee is a subscription when it was charged once in each of at least two months in a row,
within 30% of each other. Its next renewal is a month after the latest charge. A price rise is
the latest month's booked amount above the month before by more than 5%.
"""

import calendar
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from app.domain.money_finder import RISE_PERCENT, ChargeFact, name_of

SAME_WITHIN_PERCENT = 30


@dataclass(frozen=True)
class Subscription:
    payee: str
    name: str
    latest_on: date
    next_on: date
    amount_minor: int
    previous_minor: int
    charge_ids: tuple[str, ...]

    @property
    def rose(self) -> bool:
        return (self.amount_minor - self.previous_minor) * 100 > RISE_PERCENT * self.previous_minor

    @property
    def rise_key(self) -> str:
        return f"price:{self.payee}:{self.latest_on:%Y-%m}"


def _month_index(day: date) -> int:
    return day.year * 12 + day.month - 1


def a_month_after(day: date) -> date:
    year, month = divmod(_month_index(day) + 1, 12)
    month += 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def find(charges: Sequence[ChargeFact]) -> list[Subscription]:
    by_payee: dict[str, dict[int, list[ChargeFact]]] = defaultdict(lambda: defaultdict(list))
    for charge in charges:
        if charge.base_minor > 0:
            by_payee[charge.payee][_month_index(charge.posted_on)].append(charge)
    found = []
    for payee, months in by_payee.items():
        if any(len(items) != 1 for items in months.values()):
            continue
        ordered = sorted(months)
        if len(ordered) < 2 or ordered[-1] - ordered[-2] != 1:
            continue
        latest, previous = months[ordered[-1]][0], months[ordered[-2]][0]
        low, high = sorted((latest.base_minor, previous.base_minor))
        if (high - low) * 100 > SAME_WITHIN_PERCENT * high:
            continue
        found.append(
            Subscription(
                payee=payee,
                name=name_of(latest),
                latest_on=latest.posted_on,
                next_on=a_month_after(latest.posted_on),
                amount_minor=latest.base_minor,
                previous_minor=previous.base_minor,
                charge_ids=(str(latest.id), str(previous.id)),
            )
        )
    return sorted(found, key=lambda item: (item.next_on, item.name))
