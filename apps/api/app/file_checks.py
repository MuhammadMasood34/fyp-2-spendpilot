"""The receipt check on every receipt and payment proof: "No problems found" or "Check this".

Stored facts (found once when the file was read) and live facts (worked out now: sums, copies,
the bank amount, the date) become short reasons in plain words. One strong reason is enough; weak
ones need two. It never blocks saving, and "I checked it" is saved with an audit event.
"""

from collections.abc import Sequence
from datetime import date
from typing import Any
from uuid import UUID

from app import audit
from app.context import OrgCaller
from app.domain.dates import today_in
from app.domain.file_check import Reason, bank_gap, future, long_before, verdict
from app.domain.money import Currency, show_money
from app.errors import not_found
from app.models import Document, FileCheck, Receipt
from app.repositories.checks import FileCheckRepository
from app.repositories.people import OrganizationRepository
from app.repositories.receipts import DocumentRepository
from app.repositories.tenant import database_now
from app.simple_schemas import CheckReason, FileCheckOut

COPY_WORDS = {
    "file": "The same file was added before.",
    "image": "The picture is nearly identical to a receipt added before.",
    "details": "A receipt with the same seller, date and amount was added before.",
}


def file_reasons(stored: FileCheck | None) -> list[Reason]:
    """Reasons from what the file says about itself, and from the AI look."""
    if stored is None:
        return []
    facts: dict[str, Any] = stored.facts or {}
    found: list[Reason] = []
    if facts.get("instructions"):
        found.append(
            Reason(
                "instructions",
                strong=True,
                words="The file has text written to give a computer instructions. We ignored it.",
            )
        )
    if facts.get("hidden_text"):
        found.append(Reason("hidden", strong=True, words="The file has text a person can't see."))
    if facts.get("ai_made"):
        found.append(
            Reason(
                "ai_made",
                strong=True,
                words="The picture's Content Credentials say an AI tool made it.",
            )
        )
    if facts.get("pdf_changed"):
        found.append(
            Reason("pdf_changed", strong=False, words="The PDF was changed after it was made.")
        )
    if facts.get("editor"):
        found.append(
            Reason("editor", strong=False, words=f"The file was saved by {facts['editor']}.")
        )
    look = stored.look or {}
    signs = [
        words
        for key, words in (
            ("fonts_differ", "fonts"),
            ("spacing_uneven", "spacing"),
            ("misaligned", "alignment"),
        )
        if look.get(key)
    ]
    if signs:
        where = f" ({look['where']})" if look.get("where") else ""
        found.append(
            Reason(
                "look",
                strong=False,
                words=f"An AI look found uneven {' and '.join(signs)}{where}. Only a hint.",
            )
        )
    return found


class FileChecks:
    def __init__(self, caller: OrgCaller) -> None:
        self.caller = caller
        self.session = caller.session
        self.org_id = caller.org_id
        self.repo = FileCheckRepository(caller.session, caller.org_id)

    def today(self) -> date:
        return today_in(self.caller.timezone, database_now(self.session))

    def out(self, document_id: UUID, reasons: Sequence[Reason]) -> FileCheckOut:
        stored = self.repo.of(document_id)
        everything = [*reasons, *file_reasons(stored)]
        names = (
            dict(OrganizationRepository(self.session).people(self.org_id))
            if stored and stored.checked_by
            else {}
        )
        return FileCheckOut(
            state=verdict(everything),
            reasons=[CheckReason(strong=item.strong, words=item.words) for item in everything],
            checked_by=names.get(stored.checked_by) if stored and stored.checked_by else None,
            checked_at=stored.checked_at if stored else None,
        )

    def for_receipt(
        self,
        document: Document,
        receipt: Receipt,
        line_amounts: Sequence[int],
        bank: tuple[int, int, bool] | None,
    ) -> FileCheckOut:
        """bank: (expected in the bank's currency, what the bank took, converted or not)."""
        currency = Currency(receipt.currency)
        reasons: list[Reason] = []
        if line_amounts and receipt.total_minor is not None:
            added = sum(line_amounts) + (receipt.tax_minor or 0)
            if abs(added - receipt.total_minor) > len(line_amounts):
                reasons.append(
                    Reason(
                        "sums",
                        strong=True,
                        words=(
                            f"The items and tax come to {show_money(added, currency)}, but the "
                            f"total says {show_money(receipt.total_minor, currency)}."
                        ),
                    )
                )
        if document.duplicate_of and document.duplicate_reason in COPY_WORDS:
            reasons.append(Reason("copy", strong=True, words=COPY_WORDS[document.duplicate_reason]))
        same = self.repo.same_number(receipt)
        if same:
            reasons.append(
                Reason(
                    "number",
                    strong=True,
                    words=f"Receipt number {receipt.invoice_number} from this seller "
                    "was already added.",
                )
            )
        if bank is not None:
            expected, paid, converted = bank
            gap = bank_gap(expected, paid, converted=converted)
            if gap is not None:
                base = self.caller.currency
                reasons.append(
                    Reason(
                        "bank",
                        strong=True,
                        words=(
                            f"The bank paid {show_money(paid, base)}, but this receipt comes to "
                            f"about {show_money(expected, base)}"
                            + (" at that day's rate, with up to 6% card fee." if converted else ".")
                        ),
                    )
                )
        if future(receipt.issued_on, self.today()):
            reasons.append(
                Reason(
                    "future",
                    strong=True,
                    words=f"The date, {receipt.issued_on:%-d %B %Y}, is in the future.",
                )
            )
        added_on = today_in(self.caller.timezone, document.created_at)
        if long_before(receipt.issued_on, added_on):
            reasons.append(
                Reason(
                    "long_ago",
                    strong=False,
                    words=(
                        f"The date, {receipt.issued_on:%-d %B %Y}, is more than a year before "
                        "this was added. Check the year."
                    ),
                )
            )
        return self.out(document.id, reasons)

    def for_proof(self, document_id: UUID, paid_on: date | None) -> FileCheckOut:
        reasons: list[Reason] = []
        if future(paid_on, self.today()):
            reasons.append(
                Reason(
                    "future", strong=True, words=f"The date, {paid_on:%-d %B %Y}, is in the future."
                )
            )
        return self.out(document_id, reasons)

    def mark_checked(self, document_id: UUID) -> None:
        document = DocumentRepository(self.session, self.org_id).get(document_id)
        if document is None:
            raise not_found("receipt")
        stored = self.repo.mark_checked(
            document_id, self.caller.user.id, database_now(self.session)
        )
        audit.record(
            self.session,
            org_id=self.org_id,
            actor_id=self.caller.user.id,
            action="document.checked",
            entity_id=document_id,
            after={"checked_by": str(stored.checked_by), "file_name": document.file_name},
        )
