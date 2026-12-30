"""Reads one document, from stored file to a receipt waiting for a person.

A job can run twice without harm. Steps are keyed by document, step and attempt, a model's answer
is saved as it arrives and used again on a second run, and a finished document is left alone.
No database transaction stays open while a model or storage is being waited for.

A model proposes; code decides. Nothing here approves anything.
"""

import logging
import time
import traceback
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import PurePosixPath
from typing import Any
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.orm import Session, sessionmaker

from app.bank import Bank
from app.db import act_as
from app.domain.checks import Checked, Context, check
from app.domain.dates import today_in
from app.domain.draft import PaymentDraft, ReceiptDraft
from app.domain.matching import AmountFit
from app.domain.money import Currency, show_money
from app.fx import NoRates, RateFinder
from app.models import Document, Extraction, Receipt
from app.reading.file_facts import gather
from app.reading.prepare import JPEG, PDF, Prepared, UnusableFile, locate, prepare, sniff
from app.reading.reader import (
    DocumentReader,
    ReaderUnavailable,
    ReadFailed,
    ReadHints,
    SpendingLimitReached,
    Usage,
)
from app.reading.twice import read_twice_if_needed
from app.receipts import ReceiptBook, found_copy
from app.repositories.bank import PROPOSED
from app.repositories.checks import FileCheckRepository
from app.repositories.people import OrganizationRepository
from app.repositories.receipts import (
    DocumentRepository,
    EventRepository,
    ExtractionRepository,
    VendorRepository,
)
from app.repositories.tenant import database_now
from app.storage import FileMissing, Storage, StorageError

log = logging.getLogger("spendpilot.reading")

FIRST, SECOND = "read", "reread"
UNFINISHED = ("uploaded", "reading", "checking", "matching")


@dataclass(frozen=True)
class Work:
    """What the worker needs to read documents."""

    sessions: sessionmaker[Session]
    storage: Storage
    reader: DocumentReader
    strong_reader: DocumentReader
    monthly_limit_micros: int
    # Exchange rates for matching. Without a source nothing is fetched, as in tests.
    rates: RateFinder = field(default_factory=lambda: RateFinder(NoRates()))
    # One cheap AI look at how each upload is drawn, for the receipt check. Off in tests and for
    # the sample company, which make no model calls of their own.
    look: bool = False


@dataclass
class _Second:
    """What the stronger model gave in this run. usage stays None when it was not asked."""

    draft: ReceiptDraft | None = None
    usage: Usage | None = None
    why: str | None = None


class Unreadable(Exception):
    """Reading ended without a receipt. The message is for the person who added it."""


def page_path(storage_path: str, number: int) -> str:
    """Where the picture of a PDF's page is kept, next to the PDF."""
    path = PurePosixPath(storage_path)
    return str(path.with_name(f"{path.stem}.page-{number}.jpg"))


class ReadDocument:
    def __init__(
        self,
        work: Work,
        org_id: UUID,
        document_id: UUID,
        attempt: int,
        *,
        strong: bool = False,
        setup_session: Session | None = None,
    ) -> None:
        """strong: a person asked to read it again, so only the stronger model is asked."""
        self._work = work
        self._org_id = org_id
        self._id = document_id
        self._attempt = attempt
        self._strong = strong
        self._setup_session = setup_session

    def run(self, *, content: bytes | None = None) -> None:
        try:
            self._run(content)
        except (UnusableFile, Unreadable) as problem:
            self.fail(problem.message if isinstance(problem, UnusableFile) else str(problem))
        except SpendingLimitReached as problem:
            log.warning("Reading stopped at a spending limit: %s", problem)
            self.fail("Reading is paused because the spending limit was reached. Ask an owner.")
        except ReaderUnavailable as problem:
            log.error("The model provider failed: %s", problem)
            self.fail("The reading service didn't answer. Try again in a few minutes.")
        except FileMissing:
            self.fail("The file is missing. Add it again.")
        except StorageError as problem:
            log.error("Storage failed: %s", problem)
            self.fail("We couldn't open the stored file. Try again.")
        except Exception as error:
            # Where it happened, but not the error's own text, which can quote the document.
            where = "".join(traceback.format_tb(error.__traceback__))
            log.error("Reading failed with %s\n%s", type(error).__name__, where)
            self.fail("Something went wrong on our side while reading this. Try again.")

    def fail(self, reason: str) -> None:
        with self._transaction() as session:
            document = self._mine(session)
            if document is None or document.status not in UNFINISHED:
                return
            document.failure_reason = reason
            book = ReceiptBook(session, self._org_id, None)
            receipt = book.receipts.of_document(self._id) if self._strong else None
            if receipt is None:
                document.status = "failed"
                return
            # Reading again didn't work: the first reading stands, as it was.
            book.settle(document, receipt, book.current(receipt)[0])

    def _run(self, content: bytes | None) -> None:
        from app import sample

        with self._transaction() as session:
            document = self._mine(session)
            if document is None or document.status not in UNFINISHED:
                return  # Already finished, so this is a second run.
            document.status = "reading"
            path, name, kind = document.storage_path, document.file_name, document.kind
            if content is None and name in sample.SCHOOL_UPLOADS:
                organization = OrganizationRepository(session).current(self._org_id)
                if organization is not None and organization.is_sample:
                    content = sample.school_upload(name, kind, document.sha256)
                    if content is not None:
                        self._work = sample.recorded_work(
                            self._work.sessions, self._work.storage, name
                        )
                        document.source = sample.SOURCE

        content, prepared = self._open(path, name, content)
        if kind == "payment":
            self._payment(prepared, name)
        else:
            self._receipt(content, prepared, name)
        self._look(prepared)

    def _receipt(self, content: bytes, prepared: Prepared, name: str) -> None:
        context = self._context(prepared)
        first = None if self._strong else self._first(content, prepared, context, name)
        second = _Second()

        result = read_twice_if_needed(
            lambda: first,
            lambda: self._second(prepared, second, may_fail=first is not None),
            context,
            after_first=self._say_checked,
        )
        if second.usage is not None:
            # Saved after comparing, so the newest reading holds the confidence of both.
            confidence = self._confidence(content, result.checked) if result else {}
            with self._transaction() as session:
                self._save(session, SECOND, second.draft, second.usage, second.why, confidence)
        if result is None:
            raise Unreadable("We couldn't read this file. Try again, or add a clearer copy.")
        if result.checked.values.kind == "not_a_receipt":
            raise Unreadable("This doesn't look like a receipt or an invoice.")
        if second.draft is not None:
            self._say("rechecked", f"Checked again: {_sums(result.checked)}")
        with self._transaction() as session:
            document = self._mine(session)
            if document is not None:
                document.status = "matching"
        self._finish(result.checked, context.base_currency)

    # Payment proofs

    def _payment(self, prepared: Prepared, name: str) -> None:
        """Read a client's payment proof into its own form. Whether the money arrived is decided
        later, by code, from the bank statement."""
        saved = self._saved(FIRST)
        draft: PaymentDraft | None = None
        if saved is not None:
            try:
                draft = PaymentDraft.model_validate(saved.fields)
            except ValidationError:
                draft = None
        else:
            hints = ReadHints(prepared.page_text)
            with self._transaction() as session:
                spent = ExtractionRepository(session, self._org_id).spent_this_month_micros()
            reader = self._work.reader
            if spent + reader.worst_cost_micros(prepared.pages, hints) > (
                self._work.monthly_limit_micros
            ):
                raise SpendingLimitReached("this organization's monthly limit")
            why = None
            try:
                reading = reader.read_payment(prepared.pages, hints)
                draft, usage = reading.draft, reading.usage
            except ReadFailed as problem:
                usage, why = problem.usage, problem.why
            with self._transaction() as session:
                self._save_payment(session, draft, usage, why)
                self._event(session, FIRST, f"Read {name}", usage.seconds_ms)
        if draft is None:
            raise Unreadable("We couldn't read this file. Try again, or add a clearer copy.")
        if draft.kind == "not_a_payment":
            raise Unreadable("This doesn't look like a payment proof.")
        with self._transaction() as session:
            from app.payments import fill_proof  # Here: payments imports the bank, as we do.

            document = self._mine(session)
            if document is None or document.status not in UNFINISHED:
                return
            fill_proof(session, self._org_id, document, draft, self._base(session))
            document.status = "ready"
            self._event(session, "found", "Found the amount, date and reference")

    def _base(self, session: Session) -> Currency:
        organization = OrganizationRepository(session).current(self._org_id)
        if organization is None:
            raise Unreadable("This organization no longer exists.")
        return Currency(organization.base_currency)

    def _save_payment(
        self, session: Session, draft: PaymentDraft | None, usage: Usage, why: str | None
    ) -> None:
        ExtractionRepository(session, self._org_id).add(
            Extraction(
                document_id=self._id,
                version=self._version(FIRST),
                provider=usage.provider,
                model=usage.model,
                prompt_version=usage.prompt_version,
                fields=draft.model_dump() if draft else {"error": why},
                confidence={},
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cost_micros=usage.cost_micros,
            )
        )

    # Steps

    def _open(self, path: str, name: str, content: bytes | None) -> tuple[bytes, Prepared]:
        started = time.monotonic()
        if content is None:
            content = self._work.storage.download(path)
        prepared = prepare(content)
        pages = len(prepared.pages)
        if sniff(content) == PDF:
            for number, page in enumerate(prepared.pages, start=1):
                self._work.storage.save(page_path(path, number), page, JPEG)
        detail = f", {pages} pages" if pages > 1 else ""
        turned = " and turned it upright" if prepared.turned else ""
        facts = gather(content, prepared.page_text)
        with self._transaction() as session:
            document = self._mine(session)
            if document is not None:
                document.image_hash = prepared.image_hash
            FileCheckRepository(session, self._org_id).save_facts(self._id, facts)
            self._event(session, "opened", f"Opened {name}{detail}{turned}", _since(started))
        return content, prepared

    def _look(self, prepared: Prepared) -> None:
        """The AI look for the receipt check. Only a hint, so any failure just leaves it out."""
        if not self._work.look:
            return
        with self._transaction() as session:
            checks = FileCheckRepository(session, self._org_id)
            if checks.has_look(self._id):
                return
            spent = ExtractionRepository(session, self._org_id).spent_this_month_micros()
        reader = self._work.reader
        if spent + reader.worst_cost_micros(prepared.pages[:1], ReadHints()) > (
            self._work.monthly_limit_micros
        ):
            return
        try:
            found, _ = reader.look(prepared.pages)
        except (ReaderUnavailable, SpendingLimitReached) as problem:
            log.warning("No AI look: %s", problem)
            return
        if found is None:
            return
        with self._transaction() as session:
            FileCheckRepository(session, self._org_id).save_look(self._id, found.model_dump())

    def _context(self, prepared: Prepared) -> Context:
        with self._transaction() as session:
            organization = OrganizationRepository(session).current(self._org_id)
            if organization is None:
                raise Unreadable("This organization no longer exists.")
            vendors = VendorRepository(session, self._org_id)
            return Context(
                today=today_in(organization.timezone, database_now(session)),
                base_currency=Currency(organization.base_currency),
                page_text=prepared.page_text,
                vendors=vendors.known(),
                currencies_used=vendors.currencies_used(),
            )

    def _first(
        self, content: bytes, prepared: Prepared, context: Context, name: str
    ) -> ReceiptDraft | None:
        saved = self._saved(FIRST)
        if saved is not None:
            return _draft(saved)
        draft, usage, why = self._ask(self._work.reader, prepared)
        confidence = self._confidence(content, check(draft, context)) if draft else {}
        message = f"Read {name}" if draft else "Couldn't make sense of it the first time"
        with self._transaction() as session:
            self._save(session, FIRST, draft, usage, why, confidence)
            self._event(session, FIRST, message, usage.seconds_ms)
        return draft

    def _second(
        self, prepared: Prepared, second: "_Second", *, may_fail: bool
    ) -> ReceiptDraft | None:
        """Ask the stronger model. may_fail means the first reading can stand, doubts and all."""
        saved = self._saved(SECOND)
        if saved is not None:
            second.draft = _draft(saved)
            return second.draft
        try:
            second.draft, second.usage, second.why = self._ask(self._work.strong_reader, prepared)
        except (SpendingLimitReached, ReaderUnavailable) as problem:
            if not may_fail:
                raise
            log.warning("No second reading: %s", problem)
            return None
        if second.draft is not None:
            self._say(SECOND, "Read it again with a stronger model", second.usage.seconds_ms)
        return second.draft

    def _ask(
        self, reader: DocumentReader, prepared: Prepared
    ) -> tuple[ReceiptDraft | None, Usage, str | None]:
        hints = ReadHints(prepared.page_text)
        with self._transaction() as session:
            spent = ExtractionRepository(session, self._org_id).spent_this_month_micros()
        worst = reader.worst_cost_micros(prepared.pages, hints)
        if spent + worst > self._work.monthly_limit_micros:
            raise SpendingLimitReached("this organization's monthly limit")
        try:
            reading = reader.read(prepared.pages, hints)
        except ReadFailed as problem:
            log.warning("A reading was not usable: %s", problem.why)
            return None, problem.usage, problem.why
        return reading.draft, reading.usage, None

    def _say_checked(self, checked: Checked) -> None:
        if checked.values.kind == "not_a_receipt":
            return
        lines = len(checked.values.lines)
        counted = f"{lines} line{'' if lines == 1 else 's'}"
        total = "and the total" if checked.values.total_minor is not None else "but no total"
        with self._transaction() as session:
            document = self._mine(session)
            if document is not None:
                document.status = "checking"
            self._event(session, "found", f"Found {counted} {total}")
            self._event(session, "checked", f"Checked the sums: {_sums(checked)}")

    def _finish(self, checked: Checked, base: Currency) -> None:
        with self._transaction() as session:
            organization = OrganizationRepository(session).current(self._org_id)
            # A sample company keeps its made-up rate and never asks the rates service.
            sample = organization is not None and organization.is_sample
            bank = Bank(session, self._org_id, None, base, None if sample else self._work.rates)
            values = checked.values
            soon = [(values.currency, values.issued_on)] if values.issued_on else []
            # Rates are fetched before taking turns: nobody waits while the service answers.
            bank.take_turns(also=bank.wanted_for(soon))
            book = ReceiptBook(session, self._org_id, None)
            document = self._mine(session)
            if document is None or document.status not in UNFINISHED:
                return
            existing = book.receipts.of_document(self._id)
            if existing is not None:
                book.reread(document, existing, checked)
                receipt, new_vendor = existing, False
            else:
                receipt, new_vendor = book.save_reading(document, checked)
            vendor = book.vendors.get(receipt.vendor_id) if receipt.vendor_id else None
            if vendor is not None:
                message = (
                    f"Added {vendor.name} as a new vendor"
                    if new_vendor
                    else f"Recognized {vendor.name}"
                )
                self._event(session, "vendor", message)
            others = book.documents.others_read(self._id)
            book.settle(document, receipt, checked)
            if book.suspected_duplicate(document):
                self._event(session, "compared", found_copy(document.duplicate_reason))
            elif book.documents.copies_of(self._id):
                self._event(session, "compared", "Found a later copy of this receipt")
            elif others:
                receipts = f"{others} other receipt{'' if others == 1 else 's'}"
                self._event(session, "compared", f"Compared with {receipts}: no duplicate")
            self._match(session, bank, receipt)

    def _match(self, session: Session, bank: Bank, receipt: Receipt) -> None:
        """Look for the bank charge. It is only ever proposed."""
        near = bank.candidates(receipt.id)
        bank.run_matching()
        if not near:
            return
        charges = f"{len(near)} bank charge{'' if len(near) == 1 else 's'}"
        self._event(session, "searched", f"Searched {charges} near its date")
        if bank.matches.of_receipt(receipt.id, PROPOSED):
            self._event(session, "matched", "Found a charge that fits")
        elif any(item.reasons.amount is AmountFit.NO_RATE for item in near):
            self._event(session, "matched", "Stopped matching: no exchange rate for the date")
        else:
            self._event(session, "matched", "Found no charge that fits")

    # Saving

    @staticmethod
    def _confidence(content: bytes, checked: Checked) -> dict[str, Any]:
        """The checks, and where on a PDF's pages each quote is."""
        quotes = {
            str(name): (found.evidence, found.page or 1)
            for name, found in checked.fields.items()
            if found.evidence
        }
        boxes = {name: asdict(box) for name, box in locate(content, quotes).items()}
        return {**checked.confidence(), "boxes": boxes}

    def _version(self, step: str) -> int:
        """Two readings per attempt, so a version says which attempt and model it was."""
        return self._attempt * 2 - (1 if step == FIRST else 0)

    def _saved(self, step: str) -> Extraction | None:
        with self._transaction() as session:
            return ExtractionRepository(session, self._org_id).version(
                self._id, self._version(step)
            )

    def _save(
        self,
        session: Session,
        step: str,
        draft: ReceiptDraft | None,
        usage: Usage,
        why: str | None,
        confidence: dict[str, Any],
    ) -> None:
        ExtractionRepository(session, self._org_id).add(
            Extraction(
                document_id=self._id,
                version=self._version(step),
                provider=usage.provider,
                model=usage.model,
                prompt_version=usage.prompt_version,
                fields=draft.model_dump() if draft else {"error": why},
                confidence=confidence,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cost_micros=usage.cost_micros,
            )
        )

    def _say(self, step: str, message: str, duration_ms: int = 0) -> None:
        with self._transaction() as session:
            self._event(session, step, message, duration_ms)

    def _event(self, session: Session, step: str, message: str, duration_ms: int = 0) -> None:
        EventRepository(session, self._org_id).say(
            self._id, step=step, attempt=self._attempt, message=message, duration_ms=duration_ms
        )

    def _mine(self, session: Session) -> Document | None:
        return DocumentRepository(session, self._org_id).get_for_update(self._id)

    @contextmanager
    def _transaction(self) -> Iterator[Session]:
        if self._setup_session is not None:
            # School setup owns the enclosing transaction and has already set its organization.
            with self._setup_session.begin_nested():
                yield self._setup_session
            return
        with self._work.sessions() as session, session.begin():
            act_as(session, org_id=self._org_id)
            yield session


def _since(started: float) -> int:
    return round((time.monotonic() - started) * 1000)


def _draft(saved: Extraction) -> ReceiptDraft | None:
    try:
        return ReceiptDraft.model_validate(saved.fields)
    except ValidationError:
        return None


def _sums(checked: Checked) -> str:
    values, sums = checked.values, checked.sums
    if sums.adds_up:
        return "they add up to the total"
    if sums.adds_up is None or sums.sum_minor is None or values.total_minor is None:
        return "there was nothing to add up"
    added, total = (
        show_money(amount, values.currency) for amount in (sums.sum_minor, values.total_minor)
    )
    return f"they come to {added}, but the total reads {total}"
