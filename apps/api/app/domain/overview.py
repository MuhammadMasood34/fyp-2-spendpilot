"""The arithmetic behind the Overview. Money stays in minor units."""

from collections.abc import Mapping, Sequence
from datetime import date, timedelta


def running_totals(daily: Mapping[date, int], first: date, last: date) -> list[int]:
    """The total so far on each day from first to last, both included."""
    totals: list[int] = []
    so_far = 0
    day = first
    while day <= last:
        so_far += daily.get(day, 0)
        totals.append(so_far)
        day += timedelta(days=1)
    return totals


def month_to_open(
    chosen: date | None, today: date, with_data: Sequence[date], *, sample: bool
) -> date:
    """The month the Overview shows: the one chosen, else this month. A sample company's data is
    fixed in time, so it opens on its latest month with data instead."""
    if chosen is not None:
        return chosen.replace(day=1)
    if sample and with_data:
        return max(with_data).replace(day=1)
    return today.replace(day=1)
