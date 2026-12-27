"""What happens to a receipt after it is read: saving it, finding duplicates, and corrections.

The worker and the API both use this, so a receipt is judged the same way wherever it changed.
Everything here runs inside the caller's transaction.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app import audit
from app.domain.checks import Checked, ReadLine, Values, after_edit
from app.domain.draft import DraftKind, FieldName
from app.domain.duplicates import DuplicateReason, Fingerprint, find_duplicate
from app.domain.money import Currency
from app.domain.vendors import clean_name, find_vendor, tidy_name
from app.errors import ApiError
from app.models import Document, Extraction, Receipt, ReceiptLine, Vendor
from app.repositories.receipts import (
    OPEN,
    DocumentRepository,
    EventRepository,
    ExtractionRepository,
    ReceiptRepository,
    VendorRepository,
)
from app.repositories.splits import last_event
from app.repositories.tenant import take_turns

PERSON = "person"
READ_AGAIN = "document.read_again"
# A field people can change: its name on screen and in the history, its value, its draft name.
CHANGEABLE = (
    ("vendor", "vendor", "vendor"),
    ("issued_on", "issued_on", "issued_on"),
    ("currency", "currency", "currency"),
    ("total", "total_minor", "total"),
    ("tax", "tax_minor", "tax"),
    ("invoice_number", "invoice_number", "invoice_number"),
    ("lines", "lines", None),
)


def _plain(value: object) -> object:
    """A value as the history keeps it: text, a whole number, or a count of lines."""
    if value is None or isinstance(value, (str, int)):
        return value
    if isinstance(value, tuple | list):
        return f"{len(value)} line{'' if len(value) == 1 else 's'}"
    return str(value)


@dataclass(frozen=True)
class VendorChange:
    """What correcting a vendor would do, worked out before anything changes."""

    name: str
    target_id: UUID | None  # None when the vendor gets a new name
    others: int  # Other receipts that show the old vendor


def as_it_stands(
    receipt: Receipt, vendor: str | None, lines: Sequence[ReceiptLine], newest: Extraction
) -> Checked:
    kind: DraftKind = receipt.kind  # type: ignore[assignment]
    values = Values(
        kind=kind,
        vendor=vendor,
        issued_on=receipt.issued_on,
        currency=Currency(receipt.currency),
        total_minor=receipt.total_minor,
        tax_minor=receipt.tax_minor,
        invoice_number=receipt.invoice_number,
        lines=tuple(ReadLine(line.text, line.amount_minor) for line in lines),
    )
    return Checked.restore(newest.confidence, values)


def found_copy(reason: str | None) -> str:
    same = (
        "the same vendor, date and amount"
        if reason == DuplicateReason.SAME_DETAILS
        else "the same picture"
    )
    return f"Found another receipt with {same}"


class ReceiptBook:
    """One organization's receipts. actor_id is None when the worker is acting."""

    def __init__(self, session: Session, org_id: UUID, actor_id: UUID | None) -> None:
        self._session = session
        self._org_id = org_id
        self._actor_id = actor_id
        self.documents = DocumentRepository(session, org_id)
        self.receipts = ReceiptRepository(session, org_id)
        self.vendors = VendorRepository(session, org_id)
        self.extractions = ExtractionRepository(session, org_id)

    def take_turns(self) -> None:
        """Two receipts saved at once must see each other, or a duplicate slips through."""
        take_turns(self._session, self._org_id)

    def record(
        self,
        action: str,
        entity_id: UUID,
        before: dict[str, Any] | None = None,
        after: dict[str, Any] | None = None,
    ) -> None:
        audit.record(
            self._session,
            org_id=self._org_id,
            actor_id=self._actor_id,
            action=action,
            entity_id=entity_id,
            before=before,
            after=after,
        )

    # Reading

    def save_reading(self, document: Document, checked: Checked) -> tuple[Receipt, bool]:
        """Save what was read. Returns the receipt, and whether its vendor is new."""
        values = checked.values
        vendor_id, is_new = None, False
        if values.vendor:
            vendor_id, is_new = self._vendor_called(values.vendor)
        receipt = self.receipts.add(
            Receipt(
                document_id=document.id,
                vendor_id=vendor_id,
                issued_on=values.issued_on,
                currency=values.currency,
                total_minor=values.total_minor,
                tax_minor=values.tax_minor,
                invoice_number=values.invoice_number,
                kind=values.kind,
                version=1,
            )
        )
        self.receipts.replace_lines(receipt.id, values.lines)
        self.record("receipt.read", receipt.id, after=self._snapshot(receipt, values.vendor))
        return receipt, is_new

    def settle(self, document: Document, receipt: Receipt, checked: Checked) -> None:
        """Look for a duplicate and decide whether a person has to check something."""
        if document.duplicate_reason != DuplicateReason.KEPT:
            document.duplicate_of = document.duplicate_reason = None
            mine = Fingerprint(
                document_id=document.id,
                image_hash=document.image_hash,
                vendor_id=receipt.vendor_id,
                issued_on=receipt.issued_on,
                currency=receipt.currency,
                total_minor=receipt.total_minor,
            )
            found = find_duplicate(mine, self.documents.might_be_duplicates(mine))
            if found:
                self._flag_the_later_one(document, found[0].document_id, found[1])
        suspected = self.suspected_duplicate(document)
        document.status = "needs_check" if checked.unsure or suspected else "ready"
        self._session.flush()

    def _flag_the_later_one(
        self, document: Document, other_id: UUID, reason: DuplicateReason
    ) -> None:
        """Two files added together can finish reading in any order. The later one is the copy."""
        other = self.documents.get_for_update(other_id)
        if (
            other is not None
            and other.status in OPEN
            and other.duplicate_of is None
            and (other.created_at, other.id) > (document.created_at, document.id)
        ):
            other.duplicate_of, other.duplicate_reason = document.id, reason
            other.status = "needs_check"
            events = EventRepository(self._session, self._org_id)
            events.say(
                other.id,
                step="compared_again",
                attempt=events.latest_attempt(other.id),
                message=found_copy(reason),
            )
        else:
            document.duplicate_of, document.duplicate_reason = other_id, reason

    def _settle_copies(self, document: Document) -> None:
        """This receipt changed, so one that looked like a copy of it may not any more."""
        for copy in self.documents.copies_of(document.id):
            receipt = self.receipts.of_document(copy.id)
            if receipt is not None:
                self.settle(copy, receipt, self.current(receipt)[0])

    @staticmethod
    def suspected_duplicate(document: Document) -> bool:
        return (
            document.duplicate_of is not None and document.duplicate_reason != DuplicateReason.KEPT
        )

    def current(self, receipt: Receipt) -> tuple[Checked, Extraction]:
        """The receipt as it stands, with the confidence of its newest reading."""
        newest = self.extractions.newest(receipt.document_id)
        assert newest is not None  # noqa: S101 - a receipt always comes from a reading
        vendor = self.vendors.get(receipt.vendor_id) if receipt.vendor_id else None
        lines = self.receipts.lines(receipt.id)
        return as_it_stands(receipt, vendor.name if vendor else None, lines, newest), newest

    # Corrections

    def edit(
        self,
        document: Document,
        receipt: Receipt,
        changes: Mapping[str, Any],
        touched: Collection[FieldName],
    ) -> None:
        """Save a person's corrections, check again, and keep what it said before."""
        before, newest = self.current(receipt)
        old = self._snapshot(receipt, before.values.vendor)
        after = after_edit(before, replace(before.values, **changes), touched)
        values = after.values
        receipt.issued_on = values.issued_on
        receipt.currency = values.currency
        receipt.total_minor = values.total_minor
        receipt.tax_minor = values.tax_minor
        receipt.invoice_number = values.invoice_number
        receipt.version += 1
        if values.lines != before.values.lines:
            self.receipts.replace_lines(receipt.id, values.lines)
        self._session.flush()
        self._remember_person(receipt, after, newest)
        self.settle(document, receipt, after)
        self._settle_copies(document)
        after_snapshot = {
            **self._snapshot(receipt, values.vendor),
            **self._what_changed(receipt.document_id, before.values, values, touched),
        }
        self.record("receipt.updated", receipt.id, old, after_snapshot)

    def plan_vendor(
        self, receipt: Receipt, *, vendor_id: UUID | None, name: str | None
    ) -> VendorChange:
        """Which vendor a correction means, and how many other receipts show the old one."""
        others = (
            self.receipts.count_of_vendor(receipt.vendor_id, besides=receipt.id)
            if receipt.vendor_id
            else 0
        )
        if vendor_id is not None:
            chosen = self.vendors.get(vendor_id)
            if chosen is None:
                raise ApiError(422, "unknown_vendor", "Choose a vendor from the list.", "vendor_id")
            return self._plan(receipt, chosen.name, chosen.id, others)
        name = tidy_name(name or "")
        if not clean_name(name):
            raise ApiError(422, "invalid", "Enter the vendor's name.", "name")
        besides = [vendor for vendor in self.vendors.known() if vendor.id != receipt.vendor_id]
        found = find_vendor(name, besides)
        if found is None:
            return self._plan(receipt, name, None, others)
        return self._plan(receipt, found.name, found.id, others)

    def _plan(
        self, receipt: Receipt, name: str, target_id: UUID | None, others: int
    ) -> VendorChange:
        if target_id is not None and target_id == receipt.vendor_id:
            others = 0  # Confirming the vendor it already has changes nothing else.
        elif target_id is None and receipt.vendor_id is not None:
            current = self.vendors.get(receipt.vendor_id)
            if current is not None and current.name == name:
                return VendorChange(name, current.id, 0)
        return VendorChange(name, target_id, others)

    def correct_vendor_here(self, document: Document, receipt: Receipt, plan: VendorChange) -> None:
        """Change this receipt only. Nothing is taught."""
        target_id = plan.target_id
        if target_id is None:
            current = self.vendors.get(receipt.vendor_id) if receipt.vendor_id else None
            if current is not None and clean_name(current.name) == clean_name(plan.name):
                raise ApiError(
                    422,
                    "same_vendor",
                    f"{current.name} is the same name written differently. An owner can rename it "
                    "for every receipt.",
                    "name",
                )
            target_id = self._add_vendor(plan.name).id
        self._move(document, receipt, target_id, plan.name)

    def correct_vendor_everywhere(
        self, document: Document, receipt: Receipt, plan: VendorChange
    ) -> None:
        """Change every receipt that shows the old vendor, and learn the spelling for next time.

        Each receipt gets its own audit event, even when only the vendor's name changed.
        """
        old = (
            self.vendors.get_for_update(receipt.vendor_id)
            if receipt.vendor_id and receipt.vendor_id != plan.target_id
            else None
        )
        if old is None:
            target_id = plan.target_id or self._add_vendor(plan.name).id
            self._move(document, receipt, target_id, plan.name)
            return

        was = old.name
        others = self.receipts.of_vendor_for_update(old.id, besides=receipt.id)
        if plan.target_id is None:
            target_id = old.id
            self._rename(old, plan.name)
        else:
            target_id = plan.target_id
            self._teach(target_id, [old.name, *old.aliases])
        self._move(document, receipt, target_id, plan.name, was=was)
        for other in others:
            self._move_past(other, target_id, plan.name, was=was, taught_by=receipt.id)

    def _move(
        self,
        document: Document,
        receipt: Receipt,
        vendor_id: UUID,
        name: str,
        was: str | None = None,
    ) -> None:
        before, newest = self.current(receipt)
        old = self._snapshot(receipt, was or before.values.vendor)
        receipt.vendor_id = vendor_id
        receipt.version += 1
        self._session.flush()
        after = after_edit(before, replace(before.values, vendor=name), {"vendor"})
        self._remember_person(receipt, after, newest)
        self.settle(document, receipt, after)
        self._settle_copies(document)
        action = "confirmed" if old["vendor"] == name else "changed"
        details = self._what_changed(
            receipt.document_id,
            replace(before.values, vendor=old["vendor"]),
            after.values,
            {"vendor"},
        )
        self.record(
            f"receipt.vendor_{action}",
            receipt.id,
            old,
            {**self._snapshot(receipt, name), **details},
        )

    def _move_past(
        self, other: Receipt, vendor_id: UUID, name: str, *, was: str, taught_by: UUID
    ) -> None:
        before = self._snapshot(other, was)
        moved = other.vendor_id != vendor_id
        if moved:
            other.vendor_id = vendor_id
            other.version += 1
            self._session.flush()
        after = {**self._snapshot(other, name), "taught_by": str(taught_by)}
        self.record("receipt.vendor_changed", other.id, before, after)
        document = self.documents.get_for_update(other.document_id) if moved else None
        if document is not None and document.status in OPEN:
            # With one name instead of two, a duplicate may come to light.
            self.settle(document, other, self.current(other)[0])

    # Vendors

    def _vendor_called(self, name: str) -> tuple[UUID, bool]:
        known = find_vendor(name, self.vendors.known())
        return (known.id, False) if known else (self._add_vendor(name).id, True)

    def _add_vendor(self, name: str) -> Vendor:
        vendor = self.vendors.add(Vendor(name=name, aliases=[], version=1))
        self.record("vendor.created", vendor.id, after=audit.snapshot(vendor))
        return vendor

    def _rename(self, vendor: Vendor, name: str) -> None:
        before = audit.snapshot(vendor)
        spellings = [alias for alias in (*vendor.aliases, vendor.name) if alias != name]
        vendor.aliases = [s for s in spellings if clean_name(s) != clean_name(name)]
        vendor.name = name
        self._vendor_changed(vendor, before)

    def _teach(self, vendor_id: UUID, spellings: list[str]) -> None:
        """Give these spellings to one vendor, and take them from any other that had them."""
        claimed = {clean_name(spelling) for spelling in spellings}
        for vendor in self.vendors.all_for_update():
            before = audit.snapshot(vendor)
            known = {clean_name(vendor.name), *map(clean_name, vendor.aliases)}
            if vendor.id == vendor_id:
                new = [spelling for spelling in spellings if clean_name(spelling) not in known]
                vendor.aliases = [*vendor.aliases, *dict.fromkeys(new)]
            else:
                vendor.aliases = [a for a in vendor.aliases if clean_name(a) not in claimed]
            if vendor.aliases != before["aliases"]:
                self._vendor_changed(vendor, before)

    def _vendor_changed(self, vendor: Vendor, before: dict[str, Any]) -> None:
        vendor.version += 1
        self._session.flush()
        self.record("vendor.updated", vendor.id, before, audit.snapshot(vendor))

    def _what_changed(
        self, document_id: UUID, before: Values, after: Values, touched: Collection[str]
    ) -> dict[str, Any]:
        """For the history: each field a person changed, with what the model read, what it was
        before and what it is now, and the fields they confirmed as read. The model's reading
        itself is never changed: it stays in its own row."""
        model = self.extractions.newest_by_model(document_id)
        read: dict[str, Any] = (model.fields or {}) if model is not None else {}
        changes: list[dict[str, Any]] = []
        confirmed: list[str] = []
        for name, field, as_read in CHANGEABLE:
            was, now = getattr(before, field), getattr(after, field)
            if was != now:
                changes.append(
                    {
                        "field": name,
                        "ai": _plain(read.get(as_read)) if as_read else None,
                        "before": _plain(was),
                        "after": _plain(now),
                    }
                )
            elif name in touched:
                confirmed.append(name)
        return {"changes": changes, "confirmed": confirmed}

    def why_not_read_again(self, document: Document) -> str | None:
        """Read again is for an unsaved receipt, once, before a person has changed anything,
        so a model's answer never replaces what a person entered."""
        if document.kind != "receipt" or document.status not in OPEN:
            return "Only a receipt that isn't saved yet can be read again."
        if document.source == "sample":
            return "The sample company's receipts are read from recorded answers."
        if self.extractions.changed_by_person(document.id):
            return "You've already changed this receipt, so reading it again would undo that."
        if last_event(self._session, self._org_id, document.id, READ_AGAIN) is not None:
            return "This receipt was already read again once."
        return None

    def reread(self, document: Document, receipt: Receipt, checked: Checked) -> None:
        """A second reading of an unsaved receipt replaces the first. Both stay in the history."""
        values = checked.values
        old = self._snapshot(receipt, self.current(receipt)[0].values.vendor)
        receipt.vendor_id = self._vendor_called(values.vendor)[0] if values.vendor else None
        receipt.issued_on = values.issued_on
        receipt.currency = values.currency
        receipt.total_minor = values.total_minor
        receipt.tax_minor = values.tax_minor
        receipt.invoice_number = values.invoice_number
        receipt.kind = values.kind
        receipt.version += 1
        self.receipts.replace_lines(receipt.id, values.lines)
        self._session.flush()
        self.record("receipt.read", receipt.id, old, self._snapshot(receipt, values.vendor))

    def _remember_person(self, receipt: Receipt, checked: Checked, newest: Extraction) -> None:
        """Keep the correction as a reading of its own, so the history shows who read what."""
        values = asdict(checked.values)
        values["issued_on"] = str(values["issued_on"]) if values["issued_on"] else None
        self.extractions.add(
            Extraction(
                document_id=receipt.document_id,
                version=newest.version + 1,
                provider=PERSON,
                model=PERSON,
                prompt_version="",
                fields=values,
                confidence={**newest.confidence, **checked.confidence()},
                input_tokens=0,
                output_tokens=0,
                cost_micros=0,
            )
        )

    @staticmethod
    def _snapshot(receipt: Receipt, vendor: str | None) -> dict[str, Any]:
        return {**audit.snapshot(receipt), "vendor": vendor}
