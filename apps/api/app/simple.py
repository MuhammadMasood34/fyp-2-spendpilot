"""The simple screens: Home, Receipts, Bank check, Projects and Subscriptions.

One rule runs all of them: a cost counts only once a person saved its receipt, or said there is
no receipt for a bank payment. A bank payment on its own never counts. Everything here reads
through repositories that filter on the organization, and writes through the same code the older
screens used, so every change keeps its audit event.
"""

import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4

from app.approvals import Approvals
from app.bank import APPROVED, MUST_BE_CLEAR, Bank, is_cash, is_waiting
from app.context import OrgCaller
from app.domain.amounts import parse_amount
from app.domain.bank_text import cleaned
from app.domain.budget import budget_state
from app.domain.dates import today_in
from app.domain.forecast import month_after
from app.domain.kinds import kind_of
from app.domain.matching import AmountFit
from app.domain.money import Currency, SignedMoney, show_money
from app.domain.overview import month_to_open
from app.domain.statements import markup_of
from app.domain.subscriptions import find as find_subscriptions
from app.errors import ApiError, not_found
from app.file_checks import FileChecks
from app.jobs import reading_waits
from app.models import Charge, Document, Project, Receipt
from app.payment_flags import Outgoing, PaymentFlags
from app.receipts import ReceiptBook
from app.repositories.bank import CONFIRMED, PROPOSED
from app.repositories.finder import FinderRepository
from app.repositories.paybacks import PaybackRepository
from app.repositories.people import OrganizationRepository
from app.repositories.receipts import (
    BEING_READ,
    OPEN,
    DocumentRepository,
    ReceiptRepository,
)
from app.repositories.simple import (
    BookedLine,
    Booking,
    ChargeLink,
    DocumentFacts,
    SimpleRepository,
)
from app.repositories.splits import StatementRepository
from app.repositories.tenant import database_now
from app.repositories.work import ClientRepository, ProjectRepository
from app.review import receipt_out
from app.schemas import ApproveIn, LineOut, SplitIn, SplitMethod, SplitPartIn, SuggestionSource
from app.simple_schemas import (
    BankCheckOut,
    BankRow,
    BillOut,
    CostLine,
    DuplicateOf,
    FileCheckOut,
    HistoryItem,
    HomeOut,
    Member,
    Note,
    PaymentChoice,
    PriceRise,
    ProjectCost,
    ProjectCostOut,
    ProjectCostsOut,
    ReadDoubt,
    ReceiptList,
    ReceiptRow,
    ReceiptState,
    ReceiptView,
    SaveIn,
    Share,
    Slice,
    SubscriptionOut,
    SubscriptionsOut,
    TeamOut,
)

WHOLE = 10_000
# Fields a person confirms or changes on the review screen when the reading isn't sure of them.
ASKED = ("vendor", "issued_on", "currency", "total", "tax")
ROLE_WORDS = {"owner": "Owner", "finance": "Finance", "member": "Employee"}
CAN_DO = {
    "owner": "Everything",
    "finance": "Check receipts, bank check, client bills",
    "member": "Add receipts and see their own",
}
# What people did, in plain words. Other events, such as matching done by the app, are left out.
PLAIN = {
    "organization.created": "made the company",
    "document.added": "added a receipt from {name}",
    "document.approved": "saved the {name} receipt",
    "document.rejected": "set aside a receipt from {name}",
    "receipt.updated": "corrected what was read on a receipt",
    "receipt.vendor_changed": "corrected the seller on a receipt",
    "receipt.vendor_confirmed": "confirmed the seller on a receipt",
    "document.read_again": "read a receipt again with the stronger model",
    "statement.imported": "uploaded a bank statement",
    "charge.paid_in_cash": "marked a receipt as paid in cash",
    "rule.created": "asked to use the same project next time",
    "project.created": "added the project {name}",
    "project.updated": "changed the project {name}",
    "client.created": "added the client {name}",
    "invitation.created": "invited someone",
    "invitation.accepted": "joined the company",
    "finding.dismissed": "marked a price rise as seen",
    "match.undone": "undid a bank match",
    "document.checked": "checked a receipt the app asked about",
    "payment.added": "added a client's payment proof",
    "payment.arrived": "saw a client's payment arrive in the bank",
    "payment.removed": "set aside a client's payment proof",
    "invoice.created": "created an invoice",
    "invoice.cancelled": "cancelled an invoice",
    "payment.invoice": "linked a client's payment to an invoice",
    "payback.asked": "said they paid a receipt with their own money",
    "payback.approved": "approved paying someone back",
    "payback.declined": "declined paying someone back",
    "payback.paid": "marked someone as paid back",
    "payment_flag.fine": "said a bank payment the app asked about is fine",
    "payment_flag.not_ours": "said a bank payment was not the company's",
    "sample.reset": "reset the sample company",
    # These keep their own words in the event, for example 'approved "Team dinner"'.
    "department.created": "added a department",
    "membership.department": "changed someone's department",
    "approval.sent": "sent a request for approval",
    "approval.forwarded": "sent a request to someone else",
    "approval.approved": "approved a request",
    "approval.rejected": "rejected a request",
}
LATEST = 4
# Home shows at most this many payments that need checking.
HOME_FLAGS = 3
# Subscriptions and price rises look this far back.
SUBSCRIPTION_DAYS = 100
NO_RECEIPT_REASON = "No receipt. Counted by a person."


FIELD_WORDS = {
    "vendor": "seller",
    "issued_on": "date",
    "currency": "currency",
    "total": "total",
    "tax": "tax",
    "invoice_number": "receipt number",
    "lines": "items",
}


OWN_WORDS = ("approval.", "department.", "membership.")


def _own_words(action: str, after: dict[str, Any] | None) -> str | None:
    """Approvals and departments keep their own words in the event."""
    if not action.startswith(OWN_WORDS):
        return None
    words = (after or {}).get("words")
    return words if isinstance(words, str) and words else None


def corrected(after: dict[str, Any] | None) -> str | None:
    """A person's correction in plain words: each field, from what to what, and what the AI read
    when that was different. None when the event holds no field changes."""
    if not after or not (after.get("changes") or after.get("confirmed")):
        return None
    code = after.get("currency")
    currency = Currency(code) if isinstance(code, str) and code in Currency else None

    def shown(field: str, value: object) -> str:
        if value is None:
            return "nothing"
        if field in ("total", "tax") and isinstance(value, int) and currency is not None:
            return show_money(value, currency)
        if field == "issued_on" and isinstance(value, str):
            try:
                return f"{date.fromisoformat(value):%-d %b %Y}"
            except ValueError:
                return value
        return str(value)

    parts: list[str] = []
    for change in after.get("changes") or []:
        field = str(change.get("field"))
        words = FIELD_WORDS.get(field, field)
        if field == "lines":
            parts.append("changed the items")
            continue
        before, now = shown(field, change.get("before")), shown(field, change.get("after"))
        text = f"changed the {words} from {before} to {now}"
        ai = change.get("ai")
        if field in ("total", "tax") and isinstance(ai, str):
            ai = parse_amount(ai)
        if ai is not None and shown(field, ai) == before:
            text = f"changed the {words} from {before} (as the AI read it) to {now}"
        elif ai is not None:
            text += f" (the AI read {shown(field, ai)})"
        parts.append(text)
    confirmed = [FIELD_WORDS.get(str(name), str(name)) for name in after.get("confirmed") or []]
    if confirmed:
        parts.append(f"confirmed the {' and '.join(confirmed)} as read")
    vendor = after.get("vendor")
    return "; ".join(parts) + (f" on the {vendor} receipt" if vendor else " on a receipt")


def pretty(description: str) -> str:
    """Bank text as a name: "CODEVAULT TEAM" becomes "Codevault Team"."""
    words = re.sub(r"\.(example|com|io|ai|net|org)\b.*$", "", description, flags=re.IGNORECASE)
    words = cleaned(words) or words
    return " ".join(word.capitalize() for word in words.split())


def state_of(document: Document) -> ReceiptState:
    if document.status in BEING_READ:
        return "reading"
    if document.status == "failed":
        return "failed"
    if document.status == APPROVED:
        return "done"
    if ReceiptBook.suspected_duplicate(document):
        return "duplicate"
    return "check"


def note_of(charge: Charge | None) -> Note | None:
    if charge is None:
        return None
    if is_waiting(charge):
        return "waiting"
    if is_cash(charge):
        return "cash"
    return None


class Simple:
    def __init__(self, caller: OrgCaller) -> None:
        self.caller = caller
        self.session = caller.session
        self.org_id = caller.org_id
        self.base = caller.currency
        self.repo = SimpleRepository(caller.session, caller.org_id)
        self.bank = Bank(
            caller.session, caller.org_id, caller.user.id, caller.currency, caller.rates
        )

    # Small helpers

    def money(self, amount_minor: int, currency: Currency | None = None) -> SignedMoney:
        return SignedMoney(amount_minor=amount_minor, currency=currency or self.base)

    def show(self, amount_minor: int, currency: Currency | None = None) -> str:
        return show_money(amount_minor, currency or self.base)

    def month(self, chosen: date | None) -> tuple[date, date]:
        today = today_in(self.caller.timezone, database_now(self.session))
        with_data = self.bank.charges.months()
        first = month_to_open(chosen, today, with_data, sample=self.caller.is_sample)
        return first, month_after(first)

    def projects(self) -> dict[UUID, Project]:
        return {
            project.id: project
            for project in ProjectRepository(self.session, self.org_id).in_order()
        }

    def people(self) -> dict[UUID, str]:
        return dict(OrganizationRepository(self.session).people(self.org_id))

    def share(self, project_id: UUID, share_bp: int, amount: int | None) -> Share:
        project = self.projects_cache.get(project_id)
        return Share(
            project_id=project_id,
            name=project.name if project else "A project",
            color_slot=project.color_slot if project else None,
            share_bp=share_bp,
            amount=None if amount is None else self.money(amount),
        )

    @property
    def projects_cache(self) -> dict[UUID, Project]:
        if not hasattr(self, "_projects"):
            self._projects = self.projects()
        return self._projects

    # The rule: what counts

    def counted(self, first: date, after: date) -> list[BookedLine]:
        """Split lines that count: the receipt is saved, or a person said there is none."""
        return [
            line
            for line in self.repo.booked_lines(first, after)
            if line.document_id is None or line.document_status == APPROVED
        ]

    # Receipts

    def receipt_rows(self, limit: int = 300) -> tuple[list[ReceiptRow], list[ReceiptRow]]:
        facts = self.repo.documents(limit)
        if self.caller.sees_only is not None:
            facts = [fact for fact in facts if fact.document.uploaded_by == self.caller.user.id]
        receipts = [fact.receipt.id for fact in facts if fact.receipt is not None]
        bookings = self.repo.bookings(receipts)
        first_lines = self.repo.first_lines(receipts)
        names = self.people()
        waits = reading_waits(self.session, [fact.document for fact in facts])
        to_check: list[ReceiptRow] = []
        saved: list[ReceiptRow] = []
        for fact in facts:
            row = self._row(fact, bookings, first_lines, names)
            if wait := waits.get(fact.document.id):
                row.reading_delayed = wait.slow(fact.document.status)
                if row.reading_delayed and fact.vendor_name is None:
                    row.vendor = fact.document.file_name
            (saved if row.state == "done" else to_check).append(row)
        if self.caller.sees_only is None:
            saved.extend(self._without_receipt())
        saved.sort(key=lambda row: row.on or date.min, reverse=True)
        return to_check, saved

    def _row(
        self,
        fact: DocumentFacts,
        bookings: dict[UUID, Booking],
        first_lines: dict[UUID, str],
        names: dict[UUID, str],
    ) -> ReceiptRow:
        document, receipt = fact.document, fact.receipt
        state = state_of(document)
        booking = bookings.get(receipt.id) if receipt else None
        vendor = fact.vendor_name or ("Reading…" if state == "reading" else document.file_name)
        currency = Currency(receipt.currency) if receipt else self.base
        own = (
            self.money(receipt.total_minor, currency)
            if receipt and receipt.total_minor is not None
            else None
        )
        amount, original, projects = own, None, []
        if state == "done" and booking is not None:
            if booking.charge.base_amount_minor is not None:
                amount = self.money(booking.charge.base_amount_minor)
            if currency != self.base:
                original = own
            projects = [
                self.share(project_id, share, value)
                for project_id, _, share, value in booking.parts
            ]
        line = first_lines.get(receipt.id) if receipt else None
        return ReceiptRow(
            document_id=document.id,
            charge_id=booking.charge.id if booking else None,
            vendor=vendor,
            on=receipt.issued_on if receipt else None,
            kind=kind_of(fact.vendor_name, line),
            state=state,
            amount=amount,
            original=original,
            projects=projects if self.caller.sees_only is None else [],
            note=note_of(booking.charge) if booking and state == "done" else None,
            added_by=names.get(document.uploaded_by),
        )

    def _without_receipt(self) -> list[ReceiptRow]:
        """Bank payments a person counted without a receipt."""
        charges = [
            charge for charge in self.repo.bank_charges() if charge.base_amount_minor is not None
        ]
        ids = [charge.id for charge in charges]
        confirmed = {link.charge_id for link in self.repo.links(ids) if link.state == CONFIRMED}
        split = self.repo.split_charges(ids)
        mine = [charge for charge in charges if charge.id in split and charge.id not in confirmed]
        parts = self.repo.split_parts([charge.id for charge in mine])
        return [
            ReceiptRow(
                document_id=None,
                charge_id=charge.id,
                vendor=pretty(charge.description),
                on=charge.posted_on,
                kind=kind_of(charge.description),
                state="done",
                amount=self.money(charge.base_amount_minor or 0),
                original=None,
                projects=[
                    self.share(project_id, share, value)
                    for project_id, _, share, value in parts.get(charge.id, [])
                ],
                note="no_receipt",
                added_by=None,
            )
            for charge in mine
        ]

    def receipt_list(self) -> ReceiptList:
        to_check, saved = self.receipt_rows()
        return ReceiptList(to_check=to_check, saved=saved)

    # Home

    def home(self, chosen: date | None) -> HomeOut:
        first, after = self.month(chosen)
        lines = self.counted(first, after)
        by_project: dict[UUID, int] = defaultdict(int)
        by_type: dict[str, int] = defaultdict(int)
        charges: set[UUID] = set()
        kinds = self._kinds_of_charges(lines)
        for line in lines:
            by_project[line.project_id] += line.amount_minor
            by_type[kinds.get(line.charge.id, "Other")] += line.amount_minor
            charges.add(line.charge.id)
        to_check, saved = self.receipt_rows()
        bank = self.bank_check()
        rise = next(
            (item for item in self.subscriptions().items if item.rose and not item.seen), None
        )
        projects = self.projects_cache
        return HomeOut(
            month=first,
            spent=self.money(sum(line.amount_minor for line in lines)),
            saved=len(charges),
            to_check=sum(row.state in ("check", "duplicate") for row in to_check),
            missing=len(bank.missing),
            now_on_statement=len(bank.found),
            price_rise=PriceRise(key=rise.key, vendor=rise.name, was=rise.previous, now=rise.amount)
            if rise
            else None,
            by_project=sorted(
                (
                    Slice(
                        label=projects[project_id].name if project_id in projects else "Project",
                        project_id=project_id,
                        color_slot=projects[project_id].color_slot
                        if project_id in projects
                        else None,
                        amount=self.money(amount),
                    )
                    for project_id, amount in by_project.items()
                ),
                key=lambda item: -item.amount.amount_minor,
            ),
            by_type=sorted(
                (
                    Slice(label=label, project_id=None, color_slot=None, amount=self.money(amount))
                    for label, amount in by_type.items()
                ),
                key=lambda item: -item.amount.amount_minor,
            ),
            latest=[row for row in saved if row.on and first <= row.on < after][:LATEST],
            flags=[flag for flag in bank.flags if flag.state == "open"][:HOME_FLAGS],
            budgets=[
                project
                for project in self.project_costs(first).projects
                if project.budget_state in ("close", "over")
            ],
        )

    def _kinds_of_charges(self, lines: Iterable[BookedLine]) -> dict[UUID, str]:
        found: dict[UUID, str] = {}
        for line in lines:
            if line.charge.id not in found:
                text = None if is_cash(line.charge) else line.charge.description
                found[line.charge.id] = kind_of(line.vendor_name, text)
        return found

    # One receipt

    def view(self, document_id: UUID) -> ReceiptView:
        documents = DocumentRepository(self.session, self.org_id, self.caller.sees_only)
        found = documents.opened(document_id)
        if found is None:
            raise not_found("receipt")
        document, receipt = found.document, found.receipt
        state = state_of(document)
        is_owner = self.caller.sees_only is None
        wait = reading_waits(self.session, [document]).get(document.id)
        delayed = wait is not None and wait.slow(document.status)
        base = ReceiptView(
            document_id=document.id,
            receipt_id=receipt.id if receipt else None,
            version=receipt.version if receipt else None,
            state=state,
            file_name=document.file_name,
            vendor=found.vendor_name,
            on=receipt.issued_on if receipt else None,
            kind=kind_of(found.vendor_name),
            total=None,
            booked=None,
            lines=[],
            added_by=found.added_by,
            doubt=None,
            payment="none",
            sentence="",
            charge_id=None,
            choices=[],
            shares=[],
            shares_reason=None,
            equal=False,
            duplicate_of=None,
            # After a failed "Read again" the first reading stands, with the reason beside it.
            failure=document.failure_reason if state in ("failed", "check") else None,
            can_save=False,
            is_owner=is_owner,
            reading_delayed=delayed,
            can_retry_reading=delayed and wait is not None and not wait.queued,
        )
        out = receipt_out(self.caller, found)
        if receipt is None or out is None:
            return base
        currency = Currency(receipt.currency)
        base.total = out.total
        base.tax = out.tax
        base.lines = out.lines
        base.kind = kind_of(found.vendor_name, out.lines[0].text if out.lines else None)
        if state == "duplicate" and document.duplicate_of:
            base.duplicate_of = self._original(document.duplicate_of)
        if not is_owner:
            return base

        mine = self.bank.matches.of_receipt(receipt.id, CONFIRMED)
        booked_charge = mine[0][1] if mine else None
        if state == "done":
            done = self._done_view(base, receipt, booked_charge, currency)
            done.check = self._check(document, receipt, out.lines, booked_charge)
            done.locked = self._locked(booked_charge)
            return done

        unsure = [name for name in MUST_BE_CLEAR if not getattr(out.fields, name).clear]
        bank_amount: SignedMoney | None = None
        if booked_charge is not None and not is_cash(booked_charge):
            self._paid_by(base, booked_charge, receipt, currency)
            bank_amount = self.money(booked_charge.amount_minor, Currency(booked_charge.currency))
        elif booked_charge is not None and is_waiting(booked_charge):
            base.payment, base.sentence = "waiting", self._waiting_words()
        elif booked_charge is not None:
            base.payment = "cash"
            base.sentence = "Paid in cash, so it won't be on the bank statement."
        else:
            self._find_payment(base, receipt, currency)
            if base.payment == "bank" and base.charge_id:
                charge = self.bank.charges.get(base.charge_id)
                if charge is not None:
                    bank_amount = self.money(charge.amount_minor, Currency(charge.currency))
        if unsure:
            base.doubt = ReadDoubt(
                fields=unsure,
                read=out.total,
                suggested=out.suggested_total,
                bank=bank_amount,
                on=receipt.issued_on,
                currency=currency.value,
            )
        if base.booked is None and receipt.total_minor is not None and receipt.issued_on:
            estimate = self.bank.estimate(receipt.total_minor, currency, receipt.issued_on)
            base.booked = None if estimate is None else self.money(estimate)
        self._suggest(base, receipt, document)
        base.can_save = state == "check" and not unsure
        base.unsure = [name for name in ASKED if not getattr(out.fields, name).clear]
        book = ReceiptBook(self.session, self.org_id, self.caller.user.id)
        base.can_read_again = book.why_not_read_again(document) is None
        proposed = self.bank.charges.get(base.charge_id) if base.charge_id else None
        base.check = self._check(document, receipt, out.lines, booked_charge or proposed)
        return base

    def _locked(self, charge: Charge | None) -> str | None:
        """A saved cost on an issued invoice can't change until that invoice is cancelled."""
        if charge is None:
            return None
        current = self.bank.splits.splits.current(charge.id)
        if current is None:
            return None
        held = StatementRepository(self.session, self.org_id).held(
            line.id for line in current.lines
        )
        if not held:
            return None
        statement = held[0].statement
        name = (
            f"invoice INV-{statement.number:04d}"
            if statement.number
            else f"the client bill for {statement.period:%B %Y}"
        )
        return (
            f"This receipt is on {name} for {held[0].project_name}, so it can't be changed. "
            "Cancel that invoice first to change it."
        )

    def _check(
        self,
        document: Document,
        receipt: Receipt,
        lines: Sequence[LineOut],
        charge: Charge | None,
    ) -> FileCheckOut:
        """The receipt check, with the bank payment it is matched to, if any."""
        bank: tuple[int, int, bool] | None = None
        if (
            charge is not None
            and not is_cash(charge)
            and receipt.total_minor is not None
            and charge.amount_minor > 0
        ):
            if receipt.currency == charge.currency:
                bank = (receipt.total_minor, charge.amount_minor, False)
            elif charge.currency == self.base.value:
                expected = self.bank.estimate(
                    receipt.total_minor, Currency(receipt.currency), charge.posted_on
                )
                if expected is not None:
                    bank = (expected, charge.amount_minor, True)
        amounts = [line.amount.amount_minor for line in lines if line.amount is not None]
        return FileChecks(self.caller).for_receipt(document, receipt, amounts, bank)

    def _done_view(
        self, base: ReceiptView, receipt: Receipt, charge: Charge | None, currency: Currency
    ) -> ReceiptView:
        base.can_save = True
        if charge is None:
            return base
        if charge.base_amount_minor is not None:
            base.booked = self.money(charge.base_amount_minor)
        parts = self.repo.split_parts([charge.id]).get(charge.id, [])
        base.shares = [self.share(project, share, value) for project, _, share, value in parts]
        split = self.bank.splits.splits.current(charge.id)
        base.equal = bool(split and split.split.method == SplitMethod.EQUAL.value)
        if is_waiting(charge):
            base.payment, base.sentence = "waiting", self._waiting_words()
            found = self._found_now(receipt.id)
            if found is not None:
                base.payment = "found"
                base.charge_id = found.id
                base.sentence = (
                    f"Now on your bank statement: {self.show(found.amount_minor)} on "
                    f"{found.posted_on:%-d %b}. Use the bank amount so it is counted once."
                )
        elif is_cash(charge):
            base.payment = "cash"
            base.sentence = "Paid in cash, so it won't be on the bank statement."
        else:
            self._paid_by(base, charge, receipt, currency)
        return base

    def _waiting_words(self) -> str:
        return "Not on your bank statement yet. We'll look again when you upload the next one."

    def _found_now(self, receipt_id: UUID) -> Charge | None:
        rows = self.bank.matches.of_receipt(receipt_id, PROPOSED)
        bank_rows = [row for row in rows if not is_cash(row[1])]
        return bank_rows[0][1] if bank_rows else None

    def _paid_by(
        self, base: ReceiptView, charge: Charge, receipt: Receipt, currency: Currency
    ) -> None:
        base.payment = "bank"
        base.charge_id = charge.id
        paid = self.show(charge.amount_minor, Currency(charge.currency))
        if currency != Currency(charge.currency) and receipt.total_minor is not None:
            bill = show_money(receipt.total_minor, currency)
            fee = charge.fee_minor
            if fee is None:
                fee = self._fee_from_candidates(receipt.id, charge.id)
            sentence = f"Your card paid {paid} for this {bill} bill."
            if fee and fee > 0:
                sentence += (
                    f" That includes a {self.show(fee, Currency(charge.currency))} bank fee."
                )
            base.sentence = sentence
        else:
            base.sentence = f"Found on your bank statement: {paid} on {charge.posted_on:%-d %b}."

    def _fee_from_candidates(self, receipt_id: UUID, charge_id: UUID) -> int | None:
        for candidate in self.bank.candidates(receipt_id):
            if candidate.charge_id == charge_id:
                return candidate.reasons.fee_minor
        rows = self.bank.matches.of_receipt(receipt_id, PROPOSED)
        for match, charge, _ in rows:
            if charge.id == charge_id:
                fee = match.reasons.get("fee_minor")
                return int(fee) if isinstance(fee, int) else None
        return None

    def _find_payment(self, base: ReceiptView, receipt: Receipt, currency: Currency) -> None:
        """Which bank payment this receipt is. Two that could fit means asking the person."""
        proposed = [
            row for row in self.bank.matches.of_receipt(receipt.id, PROPOSED) if not is_cash(row[1])
        ]
        options = [
            candidate for candidate in self.bank.candidates(receipt.id) if candidate.can_be_proposed
        ]
        option_ids = [candidate.charge_id for candidate in options]
        for _, proposed_charge, _ in proposed:
            if proposed_charge.id not in option_ids:
                option_ids.insert(0, proposed_charge.id)
        confident = bool(proposed) and bool(proposed[0][0].reasons.get("confident"))
        if proposed and (confident or len(option_ids) <= 1):
            self._paid_by(base, proposed[0][1], receipt, currency)
            return
        if len(option_ids) == 1:
            only = self.bank.charges.get(option_ids[0])
            if only is not None:
                self._paid_by(base, only, receipt, currency)
                return
        if len(option_ids) > 1:
            base.payment = "choose"
            base.sentence = "Two or more bank payments could be this receipt."
            for charge_id in option_ids[:4]:
                choice = self.bank.charges.get(charge_id)
                if choice is not None:
                    base.choices.append(
                        PaymentChoice(
                            charge_id=choice.id,
                            on=choice.posted_on,
                            description=pretty(choice.description),
                            amount=self.money(choice.amount_minor, Currency(choice.currency)),
                        )
                    )
            return
        base.payment = "none"
        if self._no_rate_yet(receipt.id):
            base.sentence = (
                "There's no exchange rate for this day yet, so we can't compare it with the bank."
            )
        else:
            base.sentence = self._waiting_words()

    def _no_rate_yet(self, receipt_id: UUID) -> bool:
        return any(
            candidate.reasons.amount is AmountFit.NO_RATE and candidate.might_be_the_one
            for candidate in self.bank.candidates(receipt_id)
        )

    def _suggest(self, base: ReceiptView, receipt: Receipt, document: Document) -> None:
        """Projects to select already, and why. Nothing is selected when nothing says which."""
        approvals = Approvals(self.caller, self.bank)
        side = approvals.receipt_side(receipt, document)
        found = self.bank.splits.suggest_for_receipt(side, base.charge_id or uuid4())
        if found is None:
            return
        source, choice = found
        worked = self.bank.splits.work_out(WHOLE, choice)
        base.shares = [
            self.share(project.id, part.share_bp, None)
            for project, part in zip(worked.projects, worked.parts, strict=True)
        ]
        base.equal = choice.method in (SplitMethod.EQUAL, SplitMethod.HEADCOUNT)
        vendor = side.vendor_name or "this vendor"
        base.shares_reason = {
            SuggestionSource.RULE: f"Same as last time for {vendor}.",
            SuggestionSource.LINES: "The receipt's lines name these projects.",
            SuggestionSource.LAST_SPLITS: f"Same as the last {vendor} payment.",
            SuggestionSource.UPLOADER: "Chosen when the receipt was added.",
            SuggestionSource.ONLY_PROJECT: None,
        }.get(source)

    def _original(self, document_id: UUID) -> DuplicateOf:
        documents = DocumentRepository(self.session, self.org_id, self.caller.sees_only)
        found = documents.opened(document_id)
        if found is None or found.receipt is None:
            return DuplicateOf(
                document_id=None, vendor="Another receipt", on=None, total=None, added_by=None
            )
        receipt = found.receipt
        return DuplicateOf(
            document_id=document_id,
            vendor=found.vendor_name or "Another receipt",
            on=receipt.issued_on,
            total=self.money(receipt.total_minor, Currency(receipt.currency))
            if receipt.total_minor is not None
            else None,
            added_by=found.added_by,
        )

    # Saving

    def save(self, receipt_id: UUID, body: SaveIn) -> UUID:
        """Save projects, confirm the bank payment if there is one, and approve, in one press."""
        approvals = Approvals(self.caller, self.bank)
        bank = approvals.bank
        bank.take_turns(also=bank.valuing(bank.candidates_facts(receipt_id)))
        receipt = ReceiptRepository(self.session, self.org_id).get_for_update(receipt_id)
        if receipt is None:
            raise not_found("receipt")
        document = DocumentRepository(self.session, self.org_id).get_for_update(receipt.document_id)
        if document is None:
            raise not_found("receipt")
        if receipt.version != body.version:
            raise ApiError(409, "stale", "This receipt changed. Look again and save.")
        split = self._split_in(body)
        if document.status == APPROVED:
            self._change_projects(approvals, receipt, split, body.next_time)
            receipt.version += 1
            return document.id
        if document.status not in OPEN:
            raise ApiError(409, "closed", "This receipt can't be saved yet.")
        checked = approvals.book.current(receipt)[0]
        if any(name in checked.unsure for name in MUST_BE_CLEAR):
            raise ApiError(409, "not_ready", "Confirm the total and date first.")
        if approvals.book.suspected_duplicate(document):
            raise ApiError(409, "not_ready", "Say whether this is the same receipt twice first.")
        confirmed = bank.matches.of_receipt(receipt.id, CONFIRMED)
        if body.cash:
            if confirmed and not is_cash(confirmed[0][1]):
                raise ApiError(409, "already_matched", "This receipt has a bank payment.")
            charge = bank.mark_cash(receipt, checked)
        elif confirmed:
            charge = confirmed[0][1]
        elif body.charge_id is not None:
            charge_found = bank.charges.get(body.charge_id)
            if charge_found is None or is_cash(charge_found):
                raise not_found("bank payment")
            charge = charge_found
        else:
            charge = bank.mark_cash(receipt, checked, waiting=True)
        approvals.approve(
            document,
            receipt,
            ApproveIn(
                version=receipt.version,
                charge_id=charge.id,
                split=split,
                always=body.next_time and receipt.vendor_id is not None,
            ),
        )
        receipt.version += 1
        bank.run_matching()
        return document.id

    def _split_in(self, body: SaveIn) -> SplitIn:
        ids = [part.project_id for part in body.shares]
        if len(set(ids)) != len(ids):
            raise ApiError(422, "invalid", "Choose each project once.", "shares")
        known = self.projects_cache
        if any(project_id not in known or known[project_id].archived_at for project_id in ids):
            raise ApiError(422, "unknown_project", "Choose a project from the list.", "shares")
        if body.equal:
            return SplitIn(
                method=SplitMethod.EQUAL,
                parts=[SplitPartIn(project_id=project_id) for project_id in ids],
            )
        if sum(part.share_bp for part in body.shares) != WHOLE:
            raise ApiError(422, "shares", "The shares must add up to 100%.", "shares")
        return SplitIn(
            method=SplitMethod.PERCENTAGE,
            parts=[
                SplitPartIn(project_id=part.project_id, share_bp=part.share_bp)
                for part in body.shares
                if part.share_bp > 0
            ],
        )

    def _change_projects(
        self, approvals: Approvals, receipt: Receipt, split: SplitIn, next_time: bool
    ) -> None:
        rows = approvals.bank.matches.of_receipt(receipt.id, CONFIRMED)
        if not rows:
            raise ApiError(409, "not_booked", "This receipt has no saved cost.")
        charge = approvals.bank.charges.get_for_update(rows[0][1].id)
        assert charge is not None  # noqa: S101 - the match holds it
        if charge.base_amount_minor is None:
            raise ApiError(409, "waiting_for_rate", "This cost has no value yet.")
        current = approvals.splits.splits.current(charge.id)
        approvals.splits.save(
            charge,
            approvals.splits.work_out(charge.base_amount_minor, split),
            based_on=current.split.version if current else None,
            reason="Projects changed by a person.",
        )
        if next_time and receipt.vendor_id is not None:
            approvals.always(receipt, split)

    def use_bank(self, receipt_id: UUID, charge_id: UUID) -> UUID:
        approvals = Approvals(self.caller, self.bank)
        approvals.bank.take_turns()
        receipt = ReceiptRepository(self.session, self.org_id).get_for_update(receipt_id)
        if receipt is None:
            raise not_found("receipt")
        document = DocumentRepository(self.session, self.org_id).get_for_update(receipt.document_id)
        if document is None:
            raise not_found("receipt")
        approvals.move_to_bank(document, receipt, charge_id)
        receipt.version += 1
        approvals.bank.run_matching()
        return document.id

    def no_receipt(self, charge_id: UUID, project_id: UUID) -> None:
        """Count a bank payment without its receipt, all of it to one project."""
        self.bank.take_turns()
        charge = self.bank.charges.get_for_update(charge_id)
        if charge is None or is_cash(charge):
            raise not_found("bank payment")
        links = self.repo.links([charge.id])
        if any(link.state == CONFIRMED for link in links):
            raise ApiError(409, "has_receipt", "This payment already has a receipt.")
        if self.bank.splits.splits.current(charge.id) is not None:
            raise ApiError(409, "already_counted", "This payment is already counted.")
        if charge.id in PaybackRepository(self.session, self.org_id).transfers():
            raise ApiError(
                409, "paid_back", "This payment paid someone back. Its receipt is the cost."
            )
        if charge.base_amount_minor is None:
            raise ApiError(409, "waiting_for_rate", "This payment has no value yet.")
        project = self.projects_cache.get(project_id)
        if project is None or project.archived_at is not None:
            raise ApiError(422, "unknown_project", "Choose a project from the list.", "project_id")
        split = SplitIn(
            method=SplitMethod.PERCENTAGE,
            parts=[SplitPartIn(project_id=project_id, share_bp=WHOLE)],
        )
        self.bank.splits.save(
            charge,
            self.bank.splits.work_out(charge.base_amount_minor, split),
            based_on=None,
            reason=NO_RECEIPT_REASON,
        )

    # Bank check

    def bank_check(self) -> BankCheckOut:
        charges = list(self.repo.bank_charges())
        ids = [charge.id for charge in charges]
        links = self.repo.links(ids)
        split = self.repo.split_charges(ids)
        waiting = self.repo.waiting_receipts()
        by_charge: dict[UUID, list[ChargeLink]] = defaultdict(list)
        for link in links:
            by_charge[link.charge_id].append(link)
        missing: list[BankRow] = []
        has: list[BankRow] = []
        found: list[BankRow] = []
        outgoing: list[Outgoing] = []
        # Transfers that paid a person back: the receipt behind them is the cost, not these.
        paid_back = PaybackRepository(self.session, self.org_id).transfers()
        for charge in charges:
            if charge.id in paid_back:
                continue
            mine = by_charge.get(charge.id, [])
            confirmed = next((link for link in mine if link.state == CONFIRMED), None)
            proposed = [link for link in mine if link.state == PROPOSED]
            name = confirmed.vendor_name if confirmed and confirmed.vendor_name else None
            row = BankRow(
                charge_id=charge.id,
                on=charge.posted_on,
                name=name or pretty(charge.description),
                kind=kind_of(name, charge.description),
                amount=self.money(
                    charge.base_amount_minor
                    if charge.base_amount_minor is not None
                    else charge.amount_minor,
                    self.base
                    if charge.base_amount_minor is not None
                    else Currency(charge.currency),
                ),
                document_id=confirmed.document_id if confirmed else None,
                receipt_id=confirmed.receipt_id if confirmed else None,
                state="has",
            )
            outgoing.append(
                Outgoing(
                    charge.id,
                    charge.posted_on,
                    pretty(charge.description),
                    row.name,
                    row.amount.amount_minor,
                    row.amount.currency.value,
                )
            )
            if confirmed is not None:
                if confirmed.document_status != APPROVED:
                    row.state = "check"
                has.append(row)
                continue
            if charge.id in split:
                continue  # counted without a receipt
            moved = next((link for link in proposed if link.receipt_id in waiting), None)
            if moved is not None:
                row.state, row.document_id, row.receipt_id = (
                    "found",
                    moved.document_id,
                    moved.receipt_id,
                )
                row.name = moved.vendor_name or row.name
                found.append(row)
                continue
            checking = next((link for link in proposed if link.document_status in OPEN), None)
            if checking is not None:
                row.state, row.document_id = "check", checking.document_id
                row.name = checking.vendor_name or row.name
                has.append(row)
                continue
            if charge.amount_minor > 0:
                missing.append(row)
        return BankCheckOut(
            has_statement=bool(charges),
            missing=missing,
            has=has,
            found=found,
            flags=PaymentFlags(self.caller).run(outgoing, self.bank.estimate),
        )

    # Projects

    def project_costs(self, chosen: date | None) -> ProjectCostsOut:
        first, after = self.month(chosen)
        lines = self.counted(first, after)
        spent: dict[UUID, int] = defaultdict(int)
        for line in lines:
            spent[line.project_id] += line.amount_minor
        clients = self._clients()
        return ProjectCostsOut(
            month=first,
            projects=[
                self._cost(project, spent.get(project.id, 0), clients)
                for project in sorted(
                    self.projects_cache.values(),
                    key=lambda item: (item.client_id is None, item.color_slot or 0, item.name),
                )
                if project.archived_at is None or spent.get(project.id)
            ],
        )

    def _clients(self) -> dict[UUID, str]:
        ids = {project.client_id for project in self.projects_cache.values() if project.client_id}
        return ClientRepository(self.session, self.org_id).names(ids)

    def _cost(self, project: Project, spent: int, clients: dict[UUID, str]) -> ProjectCost:
        return ProjectCost(
            project_id=project.id,
            name=project.name,
            color_slot=project.color_slot,
            client_name=clients.get(project.client_id) if project.client_id else None,
            spent=self.money(spent),
            budget=self.money(project.budget_minor) if project.budget_minor else None,
            budget_state=budget_state(spent, project.budget_minor),
            version=project.version,
        )

    def project_cost(self, project_id: UUID, chosen: date | None) -> ProjectCostOut:
        project = self.projects_cache.get(project_id)
        if project is None:
            raise not_found("project")
        first, after = self.month(chosen)
        lines = [line for line in self.counted(first, after) if line.project_id == project_id]
        return ProjectCostOut(
            month=first,
            project=self._cost(project, sum(line.amount_minor for line in lines), self._clients()),
            lines=self._cost_lines(lines),
        )

    def _cost_lines(self, lines: Sequence[BookedLine]) -> list[CostLine]:
        return [
            CostLine(
                document_id=line.document_id,
                vendor=line.vendor_name or pretty(line.charge.description),
                on=line.charge.posted_on,
                kind=kind_of(
                    line.vendor_name, None if is_cash(line.charge) else line.charge.description
                ),
                amount=self.money(line.amount_minor),
                note="no_receipt" if line.document_id is None else note_of(line.charge),
            )
            for line in lines
        ]

    def bill_lines(self, project_id: UUID, first: date, after: date) -> list[BookedLine]:
        """What the client is billed for: the project's counted costs of those days, less
        payments a person said were not ours and costs an invoice already holds."""
        not_ours = PaymentFlags(self.caller).not_ours()
        taken = StatementRepository(self.session, self.org_id).taken_line_ids(uuid4())
        return [
            line
            for line in self.counted(first, after)
            if line.project_id == project_id
            and line.charge.id not in not_ours
            and line.line_id not in taken
        ]

    def bill(self, project_id: UUID, chosen: date | None, fee_percent: int) -> BillOut:
        project = self.projects_cache.get(project_id)
        if project is None:
            raise not_found("project")
        first, after = self.month(chosen)
        lines = self.bill_lines(project_id, first, after)
        everything = [line for line in self.counted(first, after) if line.project_id == project_id]
        held = StatementRepository(self.session, self.org_id).taken_line_ids(uuid4())
        subtotal = sum(line.amount_minor for line in lines)
        fee = markup_of(subtotal, fee_percent * 100)
        return BillOut(
            month=first,
            project=project.name,
            client_name=self._clients().get(project.client_id) if project.client_id else None,
            lines=self._cost_lines(lines),
            subtotal=self.money(subtotal),
            fee_percent=fee_percent,
            fee=self.money(fee),
            total=self.money(subtotal + fee),
            on_invoice=sum(line.line_id in held for line in everything),
        )

    # Subscriptions

    def team(self) -> TeamOut:
        """The people, and what they did, in plain words. Only things a person did are listed."""
        members = self.repo.members()
        names = {user_id: name for user_id, name, _, _ in members}
        people = [
            Member(
                name=name,
                email=email,
                role=ROLE_WORDS.get(role, role.title()),
                can_do=CAN_DO.get(role, ""),
            )
            for _, name, email, role in members
        ]
        events = [
            event for event in self.repo.history(200) if event.action in PLAIN and event.actor_id
        ]
        vendors = self.repo.vendors_of_documents(
            {event.entity_id for event in events if event.action.startswith("document.")}
        )
        history: list[HistoryItem] = []
        for event in events[:60]:
            what = (
                corrected(event.after)
                or _own_words(event.action, event.after)
                or PLAIN[event.action]
            )
            named = vendors.get(event.entity_id) or (event.after or {}).get("name")
            if "{name}" in what:
                what = what.replace("{name}", str(named)) if named else what.replace(" {name}", "")
            history.append(
                HistoryItem(
                    who=names.get(event.actor_id, "Someone") if event.actor_id else "Someone",
                    what=what,
                    when=event.created_at,
                )
            )
        return TeamOut(people=people, history=history)

    def subscriptions(self) -> SubscriptionsOut:
        today = today_in(self.caller.timezone, database_now(self.session))
        latest = max(self.bank.charges.months(), default=today.replace(day=1))
        since = min(today, latest + timedelta(days=31)) - timedelta(days=SUBSCRIPTION_DAYS)
        finder = FinderRepository(self.session, self.org_id)
        dismissed = finder.dismissed()
        found = find_subscriptions(finder.charges(since))
        items = [
            SubscriptionOut(
                name=item.name
                if " " in item.name or item.name[:1].isupper()
                else pretty(item.name),
                kind=kind_of(item.name),
                next_on=item.next_on,
                amount=self.money(item.amount_minor),
                previous=self.money(item.previous_minor),
                rose=item.rose,
                key=item.rise_key,
                seen=item.rise_key in dismissed,
            )
            for item in found
        ]
        for item in items:
            if item.name.isupper():
                item.name = pretty(item.name)
        return SubscriptionsOut(
            items=items, monthly=self.money(sum(item.amount.amount_minor for item in items))
        )
