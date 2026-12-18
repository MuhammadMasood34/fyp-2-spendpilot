"""Splitting one cost between projects, exactly.

Percentages become exact amounts with the largest remainder method: work out each exact share,
round them all down, then give the leftover minor units one each to the largest remainders.
Weights (equal shares, headcount, receipt lines) divide the amount itself the same way, so equal
parts differ by one minor unit at most; their basis points are worked out the same way, for
showing. Ties go by the order the parts came in, so the same input always gives the same parts.
A refund splits the positive amount and negates the parts. There are no floats here.
"""

from collections.abc import Sequence
from dataclasses import dataclass

WHOLE = 10_000  # basis points in 100%


class SplitError(ValueError):
    """The split can't be made. The message is safe to show."""


@dataclass(frozen=True)
class Part:
    share_bp: int
    amount_minor: int


def divide(total: int, weights: Sequence[int]) -> list[int]:
    """Share a whole number out by weight, so that the parts add up to it exactly."""
    if total < 0:
        raise SplitError("Divide the positive amount.")
    if not weights or any(weight < 0 for weight in weights) or not any(weights):
        raise SplitError("Give at least one project a share.")
    whole = sum(weights)
    floors = [total * weight // whole for weight in weights]
    remainders = [total * weight % whole for weight in weights]
    left = total - sum(floors)
    # Largest remainder first; equal remainders keep their order.
    for place in sorted(range(len(weights)), key=lambda place: -remainders[place])[:left]:
        floors[place] += 1
    return floors


def _signed(total: int, shares: Sequence[int]) -> list[Part]:
    """Exact amounts from shares. A refund is split as a purchase, then turned around."""
    sign = -1 if total < 0 else 1
    parts = divide(abs(total), shares)
    return [Part(share, sign * amount) for share, amount in zip(shares, parts, strict=True)]


def by_shares(total: int, shares_bp: Sequence[int]) -> list[Part]:
    """Percentages, as basis points that make 100%."""
    if any(share < 0 for share in shares_bp) or sum(shares_bp) != WHOLE:
        raise SplitError("The shares have to add up to 100%.")
    return _signed(total, shares_bp)


def by_weights(total: int, weights: Sequence[int]) -> list[Part]:
    """Headcount, receipt line amounts, or anything else that says how much each one weighs."""
    shares = divide(WHOLE, weights)
    sign = -1 if total < 0 else 1
    amounts = divide(abs(total), weights)
    return [Part(share, sign * amount) for share, amount in zip(shares, amounts, strict=True)]


def equal(total: int, count: int) -> list[Part]:
    if count < 1:
        raise SplitError("Choose at least one project.")
    return by_weights(total, [1] * count)


def by_amounts(total: int, amounts: Sequence[int]) -> list[Part]:
    """Fixed amounts that add up to the total. Their shares are worked out for showing."""
    if total == 0:
        raise SplitError("There is nothing to split.")
    sign = -1 if total < 0 else 1
    if sum(amounts) != total:
        raise SplitError("The amounts have to add up to the total.")
    if any(amount * sign < 0 for amount in amounts):
        raise SplitError("Every amount has to go the same way as the total.")
    shares = divide(WHOLE, [abs(amount) for amount in amounts])
    return [Part(share, amount) for share, amount in zip(shares, amounts, strict=True)]
