"""Did a client's money really arrive? A payment proof compared with money-in rows of the bank.

Code decides, never the model and never the picture. Only a bank row can make a payment count as
arrived, and one bank row settles only one payment (the database enforces that too).

Rules:
- Same currency and the exact amount, posted within DAYS days of the proof's date.
- If the bank text shows the proof's transaction ID or the sender's name, that settles it. If it
  shows a different reference number instead, it is someone else's payment.
- A proof in another currency than the account lists rows within NEAR of that day's rate, for a
  person to choose. Those are never matched by code.
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal
from uuid import UUID

DAYS = 3
NEAR = Decimal("0.05")
# A reference printed by a bank: six or more digits, or letters and digits mixed.
_REFERENCE = re.compile(r"\b(?=[A-Z0-9]*\d)[A-Z0-9]{6,}\b")
_WORD = re.compile(r"[A-Z]{4,}")
# Words in a sender's name that say nothing about who it is.
_GENERIC = frozenset(
    {"PRIVATE", "LIMITED", "COMPANY", "TRADERS", "HEALTH", "BANK", "TRANSFER", "PAYMENT", "FROM"}
)

State = Literal["arrived", "waiting", "not_in_bank", "already_used", "choose", "unread"]


@dataclass(frozen=True)
class Proof:
    id: UUID
    amount_minor: int | None
    currency: str | None
    paid_on: date | None
    reference: str | None
    sender: str | None


@dataclass(frozen=True)
class MoneyIn:
    """A money-in row of a bank statement. amount_minor is positive here."""

    charge_id: UUID
    posted_on: date
    amount_minor: int
    currency: str
    description: str


@dataclass(frozen=True)
class Covered:
    """The days one bank account's statements cover, in its currency."""

    currency: str
    first: date
    last: date


@dataclass(frozen=True)
class Choice:
    row: MoneyIn
    # For a proof in another currency: what the proof comes to at that day's rate.
    expected_minor: int | None = None


@dataclass(frozen=True)
class Result:
    state: State
    row: MoneyIn | None = None
    choices: list[Choice] = field(default_factory=list)
    # For already_used: which of file, reference or bank_row.
    used: Literal["reference", "bank_row"] | None = None


def _norm(text: str) -> str:
    return re.sub(r"[^A-Z0-9 ]", " ", text.upper())


def _compact(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", text.upper())


def names_sender(description: str, sender: str | None) -> bool:
    if not sender:
        return False
    words = {word for word in _WORD.findall(_norm(sender)) if word not in _GENERIC}
    return bool(words & set(_WORD.findall(_norm(description))))


def shows_reference(description: str, reference: str | None) -> bool:
    return (
        bool(reference)
        and len(_compact(reference or "")) >= 4
        and _compact(reference or "") in _compact(description)
    )


def fits(proof: Proof, row: MoneyIn) -> bool:
    """Same currency, exact amount, near the date, and nothing in the bank text against it."""
    if proof.amount_minor is None or proof.paid_on is None or proof.currency is None:
        return False
    if row.currency != proof.currency or row.amount_minor != proof.amount_minor:
        return False
    if abs((row.posted_on - proof.paid_on).days) > DAYS:
        return False
    if shows_reference(row.description, proof.reference) or names_sender(
        row.description, proof.sender
    ):
        return True
    # The bank shows a reference, and it isn't this one: another person's payment.
    return not _REFERENCE.search(_norm(row.description))


def covers(covered: Sequence[Covered], currency: str, on: date) -> bool:
    """Whether a statement in this currency runs past the last day the money could arrive."""
    return any(
        span.currency == currency
        and span.first <= on - timedelta(days=DAYS)
        and span.last >= on + timedelta(days=DAYS)
        for span in covered
    )


def compare(
    proof: Proof,
    rows: Sequence[MoneyIn],
    covered: Sequence[Covered],
    *,
    used_references: frozenset[str] = frozenset(),
    used_rows: frozenset[UUID] = frozenset(),
    convert: Callable[[int, str, str, date], int | None] | None = None,
) -> Result:
    """The one result to show. used_* come from the company's other payments.

    convert(amount, from_currency, to_currency, on) gives that day's value, or None without a rate.
    """
    if proof.amount_minor is None or proof.currency is None or proof.paid_on is None:
        return Result("unread")
    if proof.reference and _compact(proof.reference) in used_references:
        return Result("already_used", used="reference")
    currencies = {span.currency for span in covered} | {row.currency for row in rows}
    if proof.currency not in currencies and convert is not None and currencies:
        free_rows = [row for row in rows if row.charge_id not in used_rows]
        return _other_currency(proof, free_rows, covered, convert)
    matching = [row for row in rows if fits(proof, row)]
    free = [row for row in matching if row.charge_id not in used_rows]
    if len(free) == 1:
        return Result("arrived", row=free[0])
    if len(free) > 1:
        return Result("choose", choices=[Choice(row) for row in free])
    if matching:
        return Result("already_used", row=matching[0], used="bank_row")
    if covers(covered, proof.currency, proof.paid_on):
        return Result("not_in_bank")
    return Result("waiting")


def _other_currency(
    proof: Proof,
    rows: Sequence[MoneyIn],
    covered: Sequence[Covered],
    convert: Callable[[int, str, str, date], int | None],
) -> Result:
    if proof.amount_minor is None or proof.paid_on is None:
        return Result("unread")
    choices: list[Choice] = []
    for row in rows:
        if abs((row.posted_on - proof.paid_on).days) > DAYS:
            continue
        expected = convert(proof.amount_minor, proof.currency or "", row.currency, proof.paid_on)
        if expected is None or expected <= 0:
            continue
        if abs(Decimal(row.amount_minor - expected)) <= NEAR * expected:
            choices.append(Choice(row, expected_minor=expected))
    if choices:
        return Result("choose", choices=choices)
    if any(covers(covered, span.currency, proof.paid_on) for span in covered):
        return Result("not_in_bank")
    return Result("waiting")


def reference_key(reference: str | None) -> str | None:
    """How a transaction ID is compared with others: letters and digits only."""
    key = _compact(reference or "")
    return key if len(key) >= 4 else None
