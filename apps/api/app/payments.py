"""Client payments: did the money in a client's payment proof really arrive in the bank?

The proof is read like a receipt, but code compares it with the bank's money-in rows
(app.domain.client_payments). Only a bank row makes a payment count as arrived, never the picture,
and one bank row settles only one payment, which the database enforces too. Money in never counts
as spending: spending comes only from saved receipts and "I don't have it".
"""

from datetime import date
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit
from app.bank import Bank
from app.context import OrgCaller
from app.domain.amounts import parse_amount
from app.domain.client_payments import (
    Covered,
    MoneyIn,
    Proof,
    Result,
    compare,
    reference_key,
)
from app.domain.currencies import settle_currency
from app.domain.draft import PaymentDraft
from app.domain.money import Currency, SignedMoney
from app.errors import ApiError, not_found
from app.file_checks import FileChecks
from app.models import Charge, ClientStatement, Document, PaymentProof
from app.repositories.payments import PaymentRepository, ProofFacts
from app.repositories.receipts import BEING_READ, DocumentRepository
from app.repositories.tenant import take_turns
from app.simple_schemas import BankLine, PaymentRow, PaymentsOut


def fill_proof(
    session: Session, org_id: UUID, document: Document, draft: PaymentDraft, base: Currency
) -> None:
    """Turn what was read into values. Anything unclear stays empty, so nothing is guessed."""
    proof = PaymentRepository(session, org_id).of_document_for_update(document.id)
    if proof is None:
        return
    amount = parse_amount(draft.amount) if draft.amount else None
    currency = settle_currency(
        draft.currency, f"{draft.currency or ''} {draft.amount or ''}", vendor_used=(), base=base
    ).currency.value
    paid_on: date | None = None
    try:
        paid_on = date.fromisoformat(draft.paid_on) if draft.paid_on else None
    except ValueError:
        paid_on = None
    proof.amount_minor = amount if amount and amount > 0 else None
    proof.currency = currency
    proof.paid_on = paid_on
    proof.reference = (draft.reference or None) and (draft.reference or "")[:120]
    proof.sender = (draft.sender or None) and (draft.sender or "")[:200]
    proof.receiver = (draft.receiver or None) and (draft.receiver or "")[:200]
    proof.version += 1
    session.flush()


def add_proof(caller: OrgCaller, document: Document, project_id: UUID) -> None:
    """Called when the file is added, before it is read."""
    proof = PaymentRepository(caller.session, caller.org_id).add(
        # The clock, not the transaction's start: of two proofs added at once, the first is first.
        PaymentProof(
            document_id=document.id, project_id=project_id, created_at=func.clock_timestamp()
        )
    )
    audit.record(
        caller.session,
        org_id=caller.org_id,
        actor_id=caller.user.id,
        action="payment.added",
        entity_id=proof.id,
        after=audit.snapshot(proof),
    )


class Payments:
    def __init__(self, caller: OrgCaller) -> None:
        self.caller = caller
        self.session = caller.session
        self.org_id = caller.org_id
        self.repo = PaymentRepository(caller.session, caller.org_id)
        self.base = caller.currency
        self._invoice_labels: dict[UUID, str] | None = None

    def _bank(self) -> Bank:
        return Bank(self.session, self.org_id, self.caller.user.id, self.base, self.caller.rates)

    def _money(self, amount_minor: int, currency: str) -> SignedMoney:
        return SignedMoney(amount_minor=amount_minor, currency=Currency(currency))

    def _line(self, charge: Charge, expected: int | None = None) -> BankLine:
        return BankLine(
            charge_id=charge.id,
            on=charge.posted_on,
            description=charge.description,
            amount=self._money(-charge.amount_minor, charge.currency),
            expected=self._money(expected, charge.currency) if expected is not None else None,
        )

    def _convert(self, amount: int, source: str, target: str, on: date) -> int | None:
        if target != self.base.value:
            return None
        try:
            return self._bank().estimate(amount, Currency(source), on)
        except ValueError:
            return None

    def results(self, *, settle: bool) -> list[tuple[ProofFacts, Result | None]]:
        """Each proof's result, oldest first. With settle, a proof whose money arrived in exactly
        one bank row is linked to it, with an audit event."""
        if settle:
            take_turns(self.session, self.org_id)
        facts = self.repo.listed()
        rows = self.repo.money_in()
        money_in = [
            MoneyIn(row.id, row.posted_on, -row.amount_minor, row.currency, row.description)
            for row in rows
        ]
        covered = [Covered(*span) for span in self.repo.covered()]
        used_rows = {fact.proof.charge_id for fact in facts if fact.proof.charge_id}
        references: set[str] = set()
        out: list[tuple[ProofFacts, Result | None]] = []
        for fact in facts:
            proof = fact.proof
            key = reference_key(proof.reference)
            if fact.document.status in BEING_READ or fact.document.status == "failed":
                out.append((fact, None))
                continue
            if proof.charge_id is not None:
                out.append((fact, Result("arrived")))
                if key:
                    references.add(key)
                continue
            result = compare(
                Proof(
                    proof.id,
                    proof.amount_minor,
                    proof.currency,
                    proof.paid_on,
                    proof.reference,
                    proof.sender,
                ),
                money_in,
                covered,
                used_references=frozenset(references),
                used_rows=frozenset(used_rows),
                convert=self._convert,
            )
            if key and result.used != "reference":
                references.add(key)
            if settle and result.state == "arrived" and result.row is not None:
                self._link(proof, result.row.charge_id, chosen_by=None)
                used_rows.add(result.row.charge_id)
            out.append((fact, result))
        return out

    def _link(self, proof: PaymentProof, charge_id: UUID, *, chosen_by: UUID | None) -> None:
        before = audit.snapshot(proof)
        proof.charge_id = charge_id
        proof.chosen_by = chosen_by
        proof.version += 1
        self.session.flush()
        audit.record(
            self.session,
            org_id=self.org_id,
            actor_id=chosen_by,
            action="payment.arrived",
            entity_id=proof.id,
            before=before,
            after=audit.snapshot(proof),
        )

    def _row(self, fact: ProofFacts, result: Result | None) -> PaymentRow:
        proof, document = fact.proof, fact.document
        amount = (
            self._money(proof.amount_minor, proof.currency)
            if proof.amount_minor is not None and proof.currency
            else None
        )
        row = PaymentRow(
            invoice_id=proof.statement_id,
            invoice_label=self._labels().get(proof.statement_id) if proof.statement_id else None,
            document_id=document.id,
            project_id=proof.project_id,
            project=fact.project_name,
            file_name=document.file_name,
            state="reading",
            amount=amount,
            paid_on=proof.paid_on,
            reference=proof.reference,
            sender=proof.sender,
            receiver=proof.receiver,
        )
        if document.status == "failed":
            row.state, row.failure = "failed", document.failure_reason
            return row
        if result is None:
            return row
        row.state = result.state
        row.used = result.used
        row.check = FileChecks(self.caller).for_proof(document.id, proof.paid_on)
        if proof.charge_id is not None:
            charge = self.repo.charge(proof.charge_id)
            row.bank = self._line(charge) if charge else None
        elif result.row is not None:
            charge = self.repo.charge(result.row.charge_id)
            row.bank = self._line(charge) if charge else None
        row.choices = [
            self._line(charge, choice.expected_minor)
            for choice in result.choices
            if (charge := self.repo.charge(choice.row.charge_id)) is not None
        ]
        return row

    def list(self) -> PaymentsOut:
        results = self.results(settle=True)
        return PaymentsOut(
            has_statement=bool(self.repo.covered()),
            rows=[self._row(fact, result) for fact, result in reversed(results)],
        )

    def view(self, document_id: UUID) -> PaymentRow:
        from app.invoices import Invoices  # Here: invoices imports simple, which imports this.

        for fact, result in self.results(settle=True):
            if fact.document.id == document_id:
                row = self._row(fact, result)
                row.invoices = Invoices(self.caller).choices(fact.proof)
                return row
        raise not_found("payment")

    def _labels(self) -> dict[UUID, str]:
        """Invoice numbers by id, read once per request."""
        if self._invoice_labels is None:
            from app.invoices import label

            self._invoice_labels = {
                statement.id: label(statement.number)
                for statement in self.session.scalars(
                    select(ClientStatement).where(
                        ClientStatement.org_id == self.org_id, ClientStatement.number.is_not(None)
                    )
                )
                if statement.number is not None
            }
        return self._invoice_labels

    def link_invoice(self, document_id: UUID, statement_id: UUID | None) -> PaymentRow:
        """Say which invoice a client's payment is for. It counts towards it only once the money
        is in the bank."""
        from app.invoices import Invoices

        take_turns(self.session, self.org_id)
        proof = self.repo.of_document_for_update(document_id)
        if proof is None:
            raise not_found("payment")
        if statement_id is not None:
            Invoices(self.caller).check_link(proof, statement_id)
        if proof.statement_id == statement_id:
            return self.view(document_id)
        before = audit.snapshot(proof)
        proof.statement_id = statement_id
        proof.version += 1
        self.session.flush()
        audit.record(
            self.session,
            org_id=self.org_id,
            actor_id=self.caller.user.id,
            action="payment.invoice",
            entity_id=proof.id,
            before=before,
            after=audit.snapshot(proof),
        )
        return self.view(document_id)

    def choose(self, document_id: UUID, charge_id: UUID) -> PaymentRow:
        """A person picks the bank row, from the rows code offered."""
        take_turns(self.session, self.org_id)
        for fact, result in self.results(settle=False):
            if fact.document.id != document_id:
                continue
            if result is None or result.state != "choose":
                raise ApiError(409, "nothing_to_choose", "This payment has nothing to choose.")
            if charge_id not in {choice.row.charge_id for choice in result.choices}:
                raise ApiError(422, "not_offered", "Choose one of the bank rows shown.")
            self._link(fact.proof, charge_id, chosen_by=self.caller.user.id)
            return self.view(document_id)
        raise not_found("payment")

    def remove(self, document_id: UUID) -> None:
        """Set a proof aside. It frees its bank row; the history keeps everything."""
        take_turns(self.session, self.org_id)
        proof = self.repo.of_document_for_update(document_id)
        document = DocumentRepository(self.session, self.org_id).get_for_update(document_id)
        if proof is None or document is None:
            raise not_found("payment")
        before = audit.snapshot(proof)
        proof.charge_id = None
        proof.version += 1
        document.status = "rejected"
        self.session.flush()
        audit.record(
            self.session,
            org_id=self.org_id,
            actor_id=self.caller.user.id,
            action="payment.removed",
            entity_id=proof.id,
            before=before,
            after=audit.snapshot(proof),
        )
