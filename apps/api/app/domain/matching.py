"""Which bank charge paid for which receipt.

Scores are whole ten-thousandths, so nothing depends on how a float rounds. The weights and limits
come from docs/AI.md. Change one only for a reason that holds in general, with a test that shows it,
never to make a sample pass.

Nothing here confirms anything. It proposes, with reasons, and a person decides.
"""

from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from functools import cached_property
from uuid import UUID

from rapidfuzz import fuzz
from scipy.optimize import linear_sum_assignment

from app.domain.bank_text import cleaned
from app.domain.money import Currency
from app.domain.rates import Rate, convert, exact_value, find_rate
from app.domain.vendors import clean_name

FULL = 10_000
AMOUNT, VENDOR, DATE, CONTEXT = 5_000, 3_000, 1_500, 500

DAYS_BEFORE, DAYS_AFTER = 3, 10
MAX_FEE_BP = 600
PROPOSE = 6_000
CONFIDENT = 9_200

# A converted amount with a believable fee, when the account's usual fee is not known yet. It is
# weaker than an exact amount, because anything in a 6% range would look the same.
UNKNOWN_FEE = 8_000
USUAL_FEE_WITHIN_BP = 25
# Names less alike than this have nothing to do with each other.
ALIKE_FROM, ALIKE_FULL = 50, 90


class AmountFit(StrEnum):
    EXACT = "exact"
    ROUNDED = "rounded"  # The bank dropped the cents.
    CONVERTED = "converted"
    DIFFERENT = "different"
    NO_RATE = "no_rate"


class VendorFit(StrEnum):
    KNOWN = "known"  # A person confirmed this description for this vendor before.
    LEARNED = "learned"  # Only its cleaned text was confirmed for this vendor before.
    ALIKE = "alike"
    DIFFERENT = "different"


@dataclass(frozen=True)
class ReceiptFacts:
    id: UUID
    vendor_id: UUID | None
    names: tuple[str, ...]
    issued_on: date
    currency: Currency
    total_minor: int


@dataclass(frozen=True)
class ChargeFacts:
    id: UUID
    account_id: UUID
    posted_on: date
    description: str
    currency: Currency
    amount_minor: int


@dataclass(frozen=True)
class History:
    """What confirmed matches have taught."""

    descriptions: Mapping[UUID, Collection[str]] = field(default_factory=dict)  # by vendor
    last_account: Mapping[UUID, UUID] = field(default_factory=dict)  # by vendor
    usual_fee_bp: Mapping[UUID, int] = field(default_factory=dict)  # by account

    @cached_property
    def exact(self) -> Mapping[UUID, frozenset[str]]:
        """Confirmed text by vendor, without case or punctuation."""
        return {
            vendor: frozenset(clean_name(text) for text in texts)
            for vendor, texts in self.descriptions.items()
        }

    @cached_property
    def cleaned(self) -> Mapping[str, UUID]:
        """Whose cleaned text this is. Text confirmed for two vendors is unknown for both."""
        owners: dict[str, set[UUID]] = defaultdict(set)
        for vendor, texts in self.descriptions.items():
            for text in texts:
                if (words := cleaned(text)) is not None:
                    owners[words].add(vendor)
        return {words: next(iter(found)) for words, found in owners.items() if len(found) == 1}


def vendor_of_text(history: History, description: str) -> UUID | None:
    """The one vendor a person confirmed this bank text for, compared without case or
    punctuation. Cleaned text is not enough here, and text confirmed for two vendors names none.
    """
    text = clean_name(description)
    owners = [vendor for vendor, texts in history.exact.items() if text in texts]
    return owners[0] if len(owners) == 1 else None


@dataclass(frozen=True)
class Reasons:
    """Why a pair fits, as facts. A template turns them into a sentence."""

    amount: AmountFit
    vendor: VendorFit
    days: int  # From the receipt to the charge
    converted_minor: int | None = None
    fee_minor: int = 0  # What the bank took beyond the receipt, in the charge's currency
    fee_bp: int | None = None
    usual_fee: bool = False
    same_account: bool = False


@dataclass(frozen=True)
class Candidate:
    receipt_id: UUID
    charge_id: UUID
    score: int
    reasons: Reasons
    rate: Rate | None = None
    confident: bool = False

    @property
    def might_be_the_one(self) -> bool:
        """No rate yet, so its amount can't be checked, but nothing rules it out either."""
        return (
            self.reasons.amount is AmountFit.NO_RATE
            and self.reasons.vendor is not VendorFit.DIFFERENT
            and -DAYS_BEFORE <= self.reasons.days <= DAYS_AFTER
        )

    @property
    def can_be_proposed(self) -> bool:
        """The amount has to fit, and something has to point to the vendor."""
        return (
            self.score >= PROPOSE
            and self.reasons.amount not in (AmountFit.DIFFERENT, AmountFit.NO_RATE)
            and self.reasons.vendor is not VendorFit.DIFFERENT
            and -DAYS_BEFORE <= self.reasons.days <= DAYS_AFTER
        )


def has_room(confirmed: Sequence[int]) -> bool:
    """May another receipt be confirmed for a charge that already has these amounts matched?

    One receipt for now. Phase 5 lets several share one payment: change this rule and nothing else.
    """
    return not confirmed


def in_window(receipt: ReceiptFacts, charge: ChargeFacts) -> bool:
    return -DAYS_BEFORE <= (charge.posted_on - receipt.issued_on).days <= DAYS_AFTER


def same_direction(receipt: ReceiptFacts, charge: ChargeFacts) -> bool:
    """A purchase never matches a refund."""
    return (receipt.total_minor < 0) == (charge.amount_minor < 0)


def score_pair(
    receipt: ReceiptFacts, charge: ChargeFacts, rates: Sequence[Rate], history: History
) -> Candidate:
    days = (charge.posted_on - receipt.issued_on).days
    amount = _amount(receipt, charge, rates, history)
    vendor_fit, vendor_marks = _vendor(receipt, charge, history)
    same_account = (
        receipt.vendor_id is not None
        and history.last_account.get(receipt.vendor_id) == charge.account_id
    )
    score = (
        AMOUNT * amount.marks // FULL
        + VENDOR * vendor_marks // FULL
        + DATE * _date(days) // FULL
        + (CONTEXT if same_account else 0)
    )
    reasons = Reasons(
        amount=amount.fit,
        vendor=vendor_fit,
        days=days,
        converted_minor=amount.converted_minor,
        fee_minor=amount.fee_minor,
        fee_bp=amount.fee_bp,
        usual_fee=amount.usual_fee,
        same_account=same_account,
    )
    return Candidate(receipt.id, charge.id, score, reasons, amount.rate)


@dataclass(frozen=True)
class _Amount:
    fit: AmountFit
    marks: int
    rate: Rate | None = None
    converted_minor: int | None = None
    fee_minor: int = 0
    fee_bp: int | None = None
    usual_fee: bool = False


def _amount(
    receipt: ReceiptFacts, charge: ChargeFacts, rates: Sequence[Rate], history: History
) -> _Amount:
    total, taken = receipt.total_minor, charge.amount_minor
    if receipt.currency == charge.currency:
        gap = taken - total
        if gap == 0:
            return _Amount(AmountFit.EXACT, FULL)
        if _dropped_cents(taken, Decimal(total)):
            return _Amount(AmountFit.ROUNDED, FULL, fee_minor=gap)
        return _Amount(AmountFit.DIFFERENT, 0, fee_minor=gap)

    rate = find_rate(rates, receipt.currency, charge.currency, charge.posted_on)
    if rate is None:
        return _Amount(AmountFit.NO_RATE, 0)
    exact = exact_value(total, rate, receipt.currency)
    converted = convert(total, rate, receipt.currency)
    fee = taken - converted
    no_fee = fee == 0 or _dropped_cents(taken, exact)
    fee_bp = 0 if no_fee or not exact else int((fee * FULL / abs(exact)).to_integral_value())
    usual = history.usual_fee_bp.get(charge.account_id)
    if not 0 <= fee_bp <= MAX_FEE_BP:
        fit, marks = AmountFit.DIFFERENT, 0
    elif no_fee and total < 0:
        fit, marks = AmountFit.CONVERTED, FULL  # Banks often give a refund back without a fee.
    else:
        fit, marks = AmountFit.CONVERTED, _fee_marks(fee_bp, usual)
    is_usual = usual is not None and fit is AmountFit.CONVERTED and marks == FULL and not no_fee
    return _Amount(fit, marks, rate, converted, fee, fee_bp, is_usual)


def _fee_marks(fee_bp: int, usual_bp: int | None) -> int:
    """Full when it is what this account always takes, and less the further it is from that."""
    if usual_bp is None:
        return UNKNOWN_FEE
    away = abs(fee_bp - usual_bp)
    if away <= USUAL_FEE_WITHIN_BP:
        return FULL
    return max(0, UNKNOWN_FEE - UNKNOWN_FEE * away // MAX_FEE_BP)


def _dropped_cents(taken: int, exact: Decimal) -> bool:
    """Many banks write whole units only. The difference is rounding, not a fee."""
    return taken % 100 == 0 and abs(Decimal(taken) - exact) < 100


def _vendor(receipt: ReceiptFacts, charge: ChargeFacts, history: History) -> tuple[VendorFit, int]:
    description = clean_name(charge.description)
    vendor = receipt.vendor_id
    if vendor is not None and description in history.exact.get(vendor, ()):
        return VendorFit.KNOWN, FULL
    alike = max(
        (int(fuzz.token_set_ratio(clean_name(name), description)) for name in receipt.names),
        default=0,
    )
    marks = min(FULL, max(0, (alike - ALIKE_FROM) * FULL // (ALIKE_FULL - ALIKE_FROM)))
    if marks < FULL and vendor is not None:
        words = cleaned(charge.description)
        if words is not None and history.cleaned.get(words) == vendor:
            return VendorFit.LEARNED, FULL
    return (VendorFit.ALIKE if marks else VendorFit.DIFFERENT), marks


def _date(days: int) -> int:
    edge = DAYS_AFTER if days >= 0 else DAYS_BEFORE
    return max(0, FULL - FULL * abs(days) // edge)


def rank(
    receipt: ReceiptFacts,
    charges: Iterable[ChargeFacts],
    rates: Sequence[Rate],
    history: History,
) -> list[Candidate]:
    """Every charge this receipt could belong to, the likeliest first."""
    found = [
        score_pair(receipt, charge, rates, history)
        for charge in charges
        if in_window(receipt, charge) and same_direction(receipt, charge)
    ]
    return sorted(found, key=lambda item: (-item.score, item.charge_id))


def propose(
    receipts: Iterable[ReceiptFacts],
    charges: Iterable[ChargeFacts],
    rates: Sequence[Rate],
    history: History,
    turned_down: Collection[tuple[UUID, UUID]] = (),
) -> list[Candidate]:
    """The best set of pairs overall, not the best charge for each receipt in turn.

    Two similar charges from one vendor are otherwise easy to swap.
    """
    by_day: dict[date, list[ChargeFacts]] = defaultdict(list)
    for charge in charges:
        by_day[charge.posted_on].append(charge)
    days = sorted(by_day)
    pairs: list[Candidate] = []
    unpriced: list[Candidate] = []
    for receipt in receipts:
        near = [
            charge
            for day in days
            if -DAYS_BEFORE <= (day - receipt.issued_on).days <= DAYS_AFTER
            for charge in by_day[day]
        ]
        for candidate in rank(receipt, near, rates, history):
            if (candidate.receipt_id, candidate.charge_id) in turned_down:
                continue
            if candidate.can_be_proposed:
                pairs.append(candidate)
            elif candidate.might_be_the_one:
                unpriced.append(candidate)
    chosen = [pair for group in _groups(pairs) for pair in _best_set(group)]
    return sorted(
        (_with_confidence(pair, pairs + unpriced) for pair in chosen), key=lambda p: p.receipt_id
    )


def _groups(pairs: list[Candidate]) -> list[list[Candidate]]:
    """Pairs that compete with each other, directly or through others. Small groups stay fast."""
    parent: dict[UUID, UUID] = {}

    def top(item: UUID) -> UUID:
        while parent.setdefault(item, item) != item:
            item = parent[item]
        return item

    for pair in pairs:
        parent[top(pair.receipt_id)] = top(pair.charge_id)
    groups: dict[UUID, list[Candidate]] = defaultdict(list)
    for pair in pairs:
        groups[top(pair.receipt_id)].append(pair)
    return list(groups.values())


def _best_set(group: list[Candidate]) -> list[Candidate]:
    if len(group) == 1:
        return group
    receipts = sorted({pair.receipt_id for pair in group})
    charges = sorted({pair.charge_id for pair in group})
    table = {(pair.receipt_id, pair.charge_id): pair for pair in group}
    scores = [
        [table[row, column].score if (row, column) in table else 0 for column in charges]
        for row in receipts
    ]
    rows, columns = linear_sum_assignment(scores, maximize=True)
    places = [(receipts[row], charges[column]) for row, column in zip(rows, columns, strict=True)]
    return [table[place] for place in places if place in table]


def _with_confidence(chosen: Candidate, pairs: list[Candidate]) -> Candidate:
    """Confident only when nothing else could have been proposed for either side, however far
    ahead this pair scores, and never on cleaned bank text alone. The owner's rules of 18 December
    2026. A pair waiting for a rate counts too: it can't be ruled out (19 December 2026)."""
    rivals = any(
        pair is not chosen
        and (pair.receipt_id == chosen.receipt_id or pair.charge_id == chosen.charge_id)
        for pair in pairs
    )
    sure = (
        chosen.score >= CONFIDENT and not rivals and chosen.reasons.vendor is not VendorFit.LEARNED
    )
    return Candidate(
        chosen.receipt_id, chosen.charge_id, chosen.score, chosen.reasons, chosen.rate, sure
    )
