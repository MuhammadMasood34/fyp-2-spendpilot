"""The payment check: bank payments going out that a person should look at. Plain rules, no AI.

Every limit is here, in one place. They are starting values, not tuned on real cases. A payment is
compared only with the same company's earlier payments, in the company's own currency. Each flag
says what was found, with real numbers; a person decides what it means.
"""

from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date
from statistics import median_low
from uuid import UUID

# Rule 1: the same seller and the same amount again within this many days.
SAME_AMOUNT_DAYS = 3
# Rule 2: more than this many times the seller's usual (median) payment...
USUAL_TIMES = 2
# ...once the seller has at least this many earlier payments.
USUAL_NEEDS = 3
# Rule 3: a first payment to a new seller above this many times the company's highest...
NEW_SELLER_TIMES = 1.5
# ...once the company has at least this many earlier payments.
NEW_SELLER_NEEDS = 10
# Rule 4: this many payments or more to one seller on one day.
SAME_DAY_COUNT = 3


@dataclass(frozen=True)
class Payment:
    charge_id: UUID
    on: date
    seller: str
    """Who was paid, as one key: the vendor, or the bank text cleaned."""
    name: str
    amount_minor: int


@dataclass(frozen=True)
class Flag:
    key: str
    """Stays the same when the check runs again, so a flag is never made twice."""
    rule: str
    charge_id: UUID
    words: str
    charge_ids: list[UUID] = field(default_factory=list)


def find(
    payments: Sequence[Payment],
    show: Callable[[int], str],
    bank_gaps: dict[UUID, str] | None = None,
) -> list[Flag]:
    """Flags for these payments, oldest first. bank_gaps holds rule 5's words per charge, worked
    out with the receipt check, for payments whose bank amount doesn't match their receipt."""
    ordered = sorted(payments, key=lambda item: (item.on, str(item.charge_id)))
    flags: list[Flag] = []
    by_seller: dict[str, list[Payment]] = defaultdict(list)
    highest = 0
    for count, payment in enumerate(ordered):
        earlier = by_seller[payment.seller]
        # 1. The same amount to the same seller again within a few days. The later one.
        twin = next(
            (
                item
                for item in reversed(earlier)
                if item.amount_minor == payment.amount_minor
                and (payment.on - item.on).days <= SAME_AMOUNT_DAYS
            ),
            None,
        )
        if twin is not None:
            flags.append(
                Flag(
                    f"twice:{payment.charge_id}",
                    "twice",
                    payment.charge_id,
                    f"{show(payment.amount_minor)} to {payment.name} again, "
                    f"{_days(payment.on, twin.on)} after the same amount on {twin.on:%-d %b}.",
                )
            )
        # 2. Far above what this seller usually gets.
        if len(earlier) >= USUAL_NEEDS:
            usual = median_low(item.amount_minor for item in earlier)
            if usual > 0 and payment.amount_minor > USUAL_TIMES * usual:
                flags.append(
                    Flag(
                        f"usual:{payment.charge_id}",
                        "usual",
                        payment.charge_id,
                        f"{show(payment.amount_minor)}. You usually pay {payment.name} about "
                        f"{show(usual)}.",
                    )
                )
        # 3. A first payment to a new seller, far above anything paid before.
        if (
            not earlier
            and count >= NEW_SELLER_NEEDS
            and highest > 0
            and payment.amount_minor > NEW_SELLER_TIMES * highest
        ):
            flags.append(
                Flag(
                    f"new:{payment.charge_id}",
                    "new",
                    payment.charge_id,
                    f"{show(payment.amount_minor)} to {payment.name}, a seller you haven't paid "
                    f"before. Your highest payment until then was {show(highest)}.",
                )
            )
        earlier.append(payment)
        highest = max(highest, payment.amount_minor)
    # 4. Many payments to one seller on one day: one flag for the group.
    groups: dict[tuple[str, date], list[Payment]] = defaultdict(list)
    for payment in ordered:
        groups[(payment.seller, payment.on)].append(payment)
    for (seller, on), group in groups.items():
        if len(group) >= SAME_DAY_COUNT:
            total = sum(item.amount_minor for item in group)
            flags.append(
                Flag(
                    f"many:{seller}:{on.isoformat()}",
                    "many",
                    group[-1].charge_id,
                    f"{len(group)} payments to {group[0].name} on {on:%-d %b}, "
                    f"{show(total)} in all.",
                    [item.charge_id for item in group],
                )
            )
    # 5. The bank amount doesn't match the receipt.
    for charge_id, words in (bank_gaps or {}).items():
        flags.append(Flag(f"bank:{charge_id}", "bank", charge_id, words))
    return flags


def _days(later: date, earlier: date) -> str:
    days = (later - earlier).days
    return "the same day" if days == 0 else f"{days} day{'' if days == 1 else 's'}"
