"""Turns what a model says into values, and decides which of them to believe.

A field is "Clear" when every check on it passes. Otherwise a person looks at it. The total has the
strictest rules: it must add up, be quoted from the page, and be confirmed by something besides one
reading of one number.
"""

import re
import unicodedata
from collections.abc import Collection, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import date
from enum import StrEnum
from typing import Any
from uuid import UUID

from app.domain.amounts import amounts_in, parse_amount
from app.domain.currencies import settle_currency
from app.domain.dates import in_future, parse_iso, possible_dates, too_old
from app.domain.draft import DraftKind, FieldName, ReceiptDraft
from app.domain.money import Currency
from app.domain.vendors import KnownVendor, clean_name, find_vendor, tidy_name

FIELDS: tuple[FieldName, ...] = ("vendor", "issued_on", "currency", "total", "tax")


class Doubt(StrEnum):
    """Why a field needs a person. The web app turns each one into a sentence."""

    MISSING = "missing"
    NOT_READABLE = "not_readable"
    HARD_TO_READ = "hard_to_read"
    NO_QUOTE = "no_quote"
    NOT_ON_PAGE = "not_on_page"
    QUOTE_DIFFERS = "quote_differs"
    DOES_NOT_ADD_UP = "does_not_add_up"
    NOT_CONFIRMED = "not_confirmed"
    READS_DISAGREE = "reads_disagree"
    DATE_AMBIGUOUS = "date_ambiguous"
    DATE_IN_FUTURE = "date_in_future"
    DATE_TOO_OLD = "date_too_old"
    CURRENCY_UNCLEAR = "currency_unclear"


@dataclass(frozen=True)
class Context:
    """What is known besides the document's picture."""

    today: date
    base_currency: Currency
    page_text: str | None
    vendors: Sequence[KnownVendor] = ()
    currencies_used: Mapping[UUID, Collection[Currency]] = field(default_factory=dict)


@dataclass(frozen=True)
class ReadLine:
    text: str
    amount_minor: int | None


@dataclass(frozen=True)
class Values:
    kind: DraftKind
    vendor: str | None
    issued_on: date | None
    currency: Currency
    total_minor: int | None
    tax_minor: int
    invoice_number: str | None
    lines: tuple[ReadLine, ...]


@dataclass(frozen=True)
class FieldCheck:
    doubts: list[Doubt] = field(default_factory=list)
    evidence: str | None = None
    page: int | None = None
    by_person: bool = False

    @property
    def clear(self) -> bool:
        return self.by_person or not self.doubts


@dataclass(frozen=True)
class Sums:
    """Lines plus tax against the total. adds_up is None when there is nothing to add."""

    adds_up: bool | None
    sum_minor: int | None = None
    suggested_total_minor: int | None = None


@dataclass(frozen=True)
class Checked:
    values: Values
    fields: Mapping[FieldName, FieldCheck]
    sums: Sums

    @property
    def unsure(self) -> list[FieldName]:
        return [name for name in FIELDS if not self.fields[name].clear]

    def confidence(self) -> dict[str, Any]:
        """What is saved next to the values, as plain JSON."""
        return {
            "fields": {name: asdict(self.fields[name]) for name in FIELDS},
            "sums": asdict(self.sums),
        }

    @classmethod
    def restore(cls, saved: Mapping[str, Any], values: Values) -> "Checked":
        fields = {
            name: FieldCheck(
                doubts=[Doubt(item) for item in saved["fields"][name]["doubts"]],
                evidence=saved["fields"][name]["evidence"],
                page=saved["fields"][name]["page"],
                by_person=saved["fields"][name]["by_person"],
            )
            for name in FIELDS
        }
        return cls(values=values, fields=fields, sums=Sums(**saved["sums"]))


def quoted_in(evidence: str, text: str) -> bool:
    """Is the quote on the page? Case, spacing and punctuation are ignored, but not word edges."""
    letters = re.findall(r"[^\W_]", unicodedata.normalize("NFKC", evidence).casefold()[:300])
    if not letters:
        return False
    pattern = r"[\W_]*".join(re.escape(letter) for letter in letters)
    page = unicodedata.normalize("NFKC", text).casefold()
    return re.search(rf"(?<![^\W_]){pattern}(?![^\W_])", page) is not None


def check(
    draft: ReceiptDraft, context: Context, *, other_total_minor: int | None = None
) -> Checked:
    """other_total_minor is the total another model read from the same document."""
    vendor = tidy_name(draft.vendor or "") or None
    known = find_vendor(vendor, context.vendors) if vendor else None
    evidence = draft.note("currency")
    settled = settle_currency(
        draft.currency,
        evidence.evidence if evidence else "",
        vendor_used=context.currencies_used.get(known.id, ()) if known else (),
        base=context.base_currency,
    )
    total, tax, lines = _signed(draft)
    values = Values(
        kind=draft.kind,
        vendor=vendor,
        issued_on=parse_iso(draft.issued_on or ""),
        currency=settled.currency,
        total_minor=total,
        tax_minor=tax or 0,
        invoice_number=tidy_name(draft.invoice_number or "") or None,
        lines=tuple(lines),
    )
    sums = add_up(values)

    def look(name: FieldName, *doubts: Doubt) -> FieldCheck:
        note = draft.note(name)
        return FieldCheck(
            doubts=[*doubts, *_quote_doubts(draft, name, context)],
            evidence=note.evidence[:300] if note and note.evidence.strip() else None,
            page=note.page if note else None,
        )

    fields: dict[FieldName, FieldCheck] = {
        "vendor": look("vendor") if vendor else FieldCheck([Doubt.MISSING]),
        "issued_on": _date(draft, values, context, look("issued_on")),
        "currency": look("currency") if settled.sure else look("currency", Doubt.CURRENCY_UNCLEAR),
        "total": _total(draft, values, sums, context, look("total"), other_total_minor),
        "tax": _tax(draft, tax, sums, look("tax")),
    }
    if known:
        # Many invoices print the vendor only inside a logo, which is not in the PDF's text.
        seen = fields["vendor"]
        fields["vendor"] = replace(
            seen, doubts=[doubt for doubt in seen.doubts if doubt is not Doubt.NOT_ON_PAGE]
        )
    return Checked(values=values, fields=fields, sums=sums)


def better_of(first: ReceiptDraft, second: ReceiptDraft, context: Context) -> tuple[Checked, bool]:
    """Two models read the same document. The vendor, date and total are compared.

    Returns the result to keep, and whether it is the second one. The second is the stronger model,
    so the first wins only when fewer of its fields are in doubt.
    """
    if "not_a_receipt" in (first.kind, second.kind) and first.kind != second.kind:
        use_second = first.kind == "not_a_receipt"
        return check(second if use_second else first, context), use_second
    plain = [check(draft, context).values for draft in (first, second)]
    one = check(first, context, other_total_minor=plain[1].total_minor)
    two = check(second, context, other_total_minor=plain[0].total_minor)
    one = _compared(one, plain[1], context.vendors)
    two = _compared(two, plain[0], context.vendors)
    return (one, False) if len(one.unsure) < len(two.unsure) else (two, True)


def _compared(checked: Checked, other: Values, vendors: Sequence[KnownVendor]) -> Checked:
    """Doubt a vendor or date that the other model read differently."""

    def who(name: str) -> object:
        known = find_vendor(name, vendors)
        return known.id if known else clean_name(name)

    mine, fields = checked.values, dict(checked.fields)
    differs: list[FieldName] = []
    if mine.vendor and other.vendor and who(mine.vendor) != who(other.vendor):
        differs.append("vendor")
    if mine.issued_on and other.issued_on and mine.issued_on != other.issued_on:
        differs.append("issued_on")
    for name in differs:
        doubts = [*fields[name].doubts, Doubt.READS_DISAGREE]
        fields[name] = replace(fields[name], doubts=doubts)
    return replace(checked, fields=fields)


def add_up(values: Values) -> Sums:
    amounts = [line.amount_minor for line in values.lines]
    if values.total_minor is None or not amounts or None in amounts:
        return Sums(adds_up=None)
    lines = sum(amount for amount in amounts if amount is not None)
    with_tax = lines + values.tax_minor
    # Each line may have been rounded by one minor unit.
    allowed = len(amounts)
    if abs(with_tax - values.total_minor) <= allowed:
        return Sums(adds_up=True, sum_minor=with_tax)
    if values.tax_minor and abs(lines - values.total_minor) <= allowed:
        return Sums(adds_up=True, sum_minor=lines)  # The prices already include the tax.
    return Sums(adds_up=False, sum_minor=with_tax, suggested_total_minor=with_tax)


def after_edit(before: Checked, values: Values, touched: Collection[FieldName]) -> Checked:
    """Check again after a person's change. What they entered is settled; the sums are redone."""
    sums = add_up(values)
    fields: dict[FieldName, FieldCheck] = {}
    for name in FIELDS:
        old = before.fields[name]
        if name in touched:
            fields[name] = replace(old, doubts=[], by_person=True)
            continue
        doubts: list[Doubt] = [d for d in old.doubts if d is not Doubt.DOES_NOT_ADD_UP]
        if name in ("total", "tax") and sums.adds_up is False:
            doubts.append(Doubt.DOES_NOT_ADD_UP)
        fields[name] = replace(old, doubts=doubts)
    return Checked(values=values, fields=fields, sums=sums)


def _signed(draft: ReceiptDraft) -> tuple[int | None, int | None, list[ReadLine]]:
    """Amounts in minor units. Credit notes are negative, even when printed without a minus."""
    total = parse_amount(draft.total) if draft.total else None
    tax = parse_amount(draft.tax) if draft.tax else None
    lines = [ReadLine(line.text.strip()[:300], parse_amount(line.amount)) for line in draft.lines]
    if draft.kind != "credit_note":
        return total, tax, lines
    total = -abs(total) if total is not None else None
    if sum(line.amount_minor or 0 for line in lines) + (tax or 0) > 0:
        tax = -tax if tax is not None else None
        lines = [
            replace(line, amount_minor=None if line.amount_minor is None else -line.amount_minor)
            for line in lines
        ]
    return total, tax, lines


def _quote_doubts(draft: ReceiptDraft, name: FieldName, context: Context) -> list[Doubt]:
    """Was it quoted, is the quote really there, and could it be read?"""
    note = draft.note(name)
    if note is None or not note.evidence.strip():
        return [Doubt.NO_QUOTE]
    if context.page_text is not None:
        # The text inside a PDF is exact, so how it looks does not matter.
        return [] if quoted_in(note.evidence, context.page_text) else [Doubt.NOT_ON_PAGE]
    return [] if note.legible == "clear" else [Doubt.HARD_TO_READ]


def _date(draft: ReceiptDraft, values: Values, context: Context, seen: FieldCheck) -> FieldCheck:
    if not draft.issued_on:
        return FieldCheck([Doubt.MISSING])
    if values.issued_on is None:
        return replace(seen, doubts=[Doubt.NOT_READABLE])
    doubts = list(seen.doubts)
    meanings = possible_dates(seen.evidence or "")
    if seen.evidence and values.issued_on not in meanings:
        doubts.append(Doubt.QUOTE_DIFFERS)
    elif len({day for day in meanings if not in_future(day, context.today)}) > 1:
        doubts.append(Doubt.DATE_AMBIGUOUS)
    if in_future(values.issued_on, context.today):
        doubts.append(Doubt.DATE_IN_FUTURE)
    if too_old(values.issued_on, context.today):
        doubts.append(Doubt.DATE_TOO_OLD)
    return replace(seen, doubts=doubts)


def _total(
    draft: ReceiptDraft,
    values: Values,
    sums: Sums,
    context: Context,
    seen: FieldCheck,
    other_total_minor: int | None,
) -> FieldCheck:
    total = values.total_minor
    if not draft.total:
        return FieldCheck([Doubt.MISSING])
    if total is None:
        return replace(seen, doubts=[Doubt.NOT_READABLE])
    doubts = list(seen.doubts)
    if seen.evidence and abs(total) not in amounts_in(seen.evidence):
        doubts.append(Doubt.QUOTE_DIFFERS)
    if sums.adds_up is False:
        doubts.append(Doubt.DOES_NOT_ADD_UP)
    elif not _confirmed(values, sums, context):
        # One reading of one number. Ask another model before believing it.
        if other_total_minor is None:
            doubts.append(Doubt.NOT_CONFIRMED)
        elif abs(other_total_minor) != abs(total):
            doubts.append(Doubt.READS_DISAGREE)
    return replace(seen, doubts=doubts)


def _confirmed(values: Values, sums: Sums, context: Context) -> bool:
    """Does the document itself confirm the total?

    Several amounts that add up to it do. On a photo, one line equal to the total does not: the
    same digits could be misread twice. In a PDF's own text there is nothing to misread.
    """
    if not sums.adds_up:
        return False
    parts = len(values.lines) + (1 if values.tax_minor else 0)
    return parts > 1 or context.page_text is not None


def _tax(draft: ReceiptDraft, tax: int | None, sums: Sums, seen: FieldCheck) -> FieldCheck:
    if not draft.tax:
        # No tax is printed. That is believable unless the sums say something is missing.
        return FieldCheck([Doubt.DOES_NOT_ADD_UP] if sums.adds_up is False else [])
    if tax is None:
        return replace(seen, doubts=[Doubt.NOT_READABLE])
    doubts = list(seen.doubts)
    if tax != 0 and seen.evidence and abs(tax) not in amounts_in(seen.evidence):
        doubts.append(Doubt.QUOTE_DIFFERS)
    if sums.adds_up is False:
        doubts.append(Doubt.DOES_NOT_ADD_UP)
    return replace(seen, doubts=doubts)
