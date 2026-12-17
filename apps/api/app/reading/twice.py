"""Read once, check, and ask the stronger model only when a check fails.

The worker and make eval both go through here, so the evaluation measures what people get.
"""

from collections.abc import Callable
from dataclasses import dataclass

from app.domain.checks import Checked, Context, better_of, check
from app.domain.draft import ReceiptDraft

type Ask = Callable[[], ReceiptDraft | None]


@dataclass(frozen=True)
class Result:
    checked: Checked
    used_second: bool


def needs_second_look(checked: Checked) -> bool:
    return bool(checked.unsure) or checked.values.kind == "not_a_receipt"


def read_twice_if_needed(
    first: Ask, second: Ask, context: Context, *, after_first: Callable[[Checked], None]
) -> Result | None:
    """Each ask returns None when that model gave nothing usable. None means neither did."""
    one = first()
    if one is not None:
        checked = check(one, context)
        after_first(checked)
        if not needs_second_look(checked):
            return Result(checked, used_second=False)
    two = second()
    if one is not None and two is not None:
        return Result(*better_of(one, two, context))
    if two is not None:
        return Result(check(two, context), used_second=True)
    if one is not None:
        return Result(check(one, context), used_second=False)
    return None
