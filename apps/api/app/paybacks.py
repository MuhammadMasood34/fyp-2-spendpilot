"""Pay back the team: a receipt someone paid with their own money.

A person asks on their receipt. An owner approves it, choosing the project: the receipt is then
saved as a cash cost through the usual save, so it counts once, at that moment. Or the owner
declines it with a reason, and it never counts. "Mark as paid back" can link the bank transfer that
paid the person: that transfer is never a cost of its own, and pays back one request only.
Members see only their own requests and cannot decide.
"""

from uuid import UUID

from app import audit
from app.context import OrgCaller
from app.domain.money import Currency, SignedMoney
from app.errors import ApiError, not_found
from app.models import Payback, Receipt
from app.repositories.paybacks import PaybackRepository
from app.repositories.people import OrganizationRepository
from app.repositories.receipts import DocumentRepository, ReceiptRepository
from app.repositories.tenant import database_now, take_turns
from app.schemas import Role
from app.simple_schemas import PaybackOut, PaybacksOut, PaybackState

DECIDED = "approved"


class Paybacks:
    def __init__(self, caller: OrgCaller) -> None:
        self.caller = caller
        self.session = caller.session
        self.org_id = caller.org_id
        self.repo = PaybackRepository(caller.session, caller.org_id)

    @property
    def owner(self) -> bool:
        return self.caller.role is Role.OWNER

    def state_of(self, document_id: UUID) -> PaybackState | None:
        found = self.repo.of_document(document_id)
        if found is None or (not self.owner and found.requested_by != self.caller.user.id):
            return None
        return _state(found.state)

    def ask(self, document_id: UUID) -> PaybacksOut:
        """ "I paid with my own money", on a receipt this person may see and that isn't saved."""
        take_turns(self.session, self.org_id)
        documents = DocumentRepository(self.session, self.org_id, self.caller.sees_only)
        document = documents.get(document_id)
        if document is None or document.kind != "receipt":
            raise not_found("receipt")
        if self.repo.of_document(document_id) is not None:
            return self.list()
        if document.status == DECIDED:
            raise ApiError(
                409,
                "already_saved",
                "This receipt is already saved as a cost. Ask an owner to change how it was paid.",
            )
        if document.status in ("rejected", "duplicate", "failed"):
            raise ApiError(409, "closed", "This receipt can't be paid back.")
        made = self.repo.add(Payback(document_id=document.id, requested_by=self.caller.user.id))
        self._record("payback.asked", made, None)
        return self.list()

    def approve(self, payback_id: UUID, project_id: UUID) -> PaybacksOut:
        """Saves the receipt as a cash cost for one project. Only now does it count."""
        from app.simple import Simple  # Here, not at the top: simple imports what imports this.
        from app.simple_schemas import SaveIn, ShareIn

        found = self._asked(payback_id)
        receipt = self._receipt(found.document_id)
        if receipt.version is None:
            raise ApiError(409, "not_ready", "This receipt is still being read.")
        try:
            Simple(self.caller).save(
                receipt.id,
                SaveIn(
                    version=receipt.version,
                    shares=[ShareIn(project_id=project_id, share_bp=10_000)],
                    cash=True,
                ),
            )
        except ApiError as problem:
            if problem.body.code != "not_ready":
                raise
            raise ApiError(
                409,
                "not_ready",
                f"{problem.body.message} Open the receipt, check what was read, then approve.",
            ) from problem
        self._decide(found, "approved", None, "payback.approved")
        return self.list()

    def decline(self, payback_id: UUID, reason: str) -> PaybacksOut:
        found = self._asked(payback_id)
        self._decide(found, "declined", reason, "payback.declined")
        return self.list()

    def paid(self, payback_id: UUID, charge_id: UUID | None) -> PaybacksOut:
        """Mark an approved request as paid back, with the bank transfer if there is one."""
        from app.simple import Simple

        take_turns(self.session, self.org_id)
        found = self.repo.one(payback_id)
        if found is None:
            raise not_found("pay-back request")
        if found.state != "approved":
            raise ApiError(409, "not_approved", "Approve the request before paying it back.")
        if charge_id is not None:
            free = {row.charge_id for row in Simple(self.caller).bank_check().missing}
            if charge_id not in free:
                raise ApiError(
                    422,
                    "not_free",
                    "Choose a bank payment that has no receipt and isn't counted yet.",
                    "charge_id",
                )
        before = audit.snapshot(found)
        found.state = "paid_back"
        found.charge_id = charge_id
        found.paid_by = self.caller.user.id
        found.paid_at = database_now(self.session)
        found.version += 1
        self.session.flush()
        self._record("payback.paid", found, before)
        return self.list()

    def list(self) -> PaybacksOut:
        """An owner sees every request, with the bank payments that could be the transfer. A
        member sees only their own."""
        from app import sample
        from app.simple import Simple

        only = None if self.owner else self.caller.user.id
        names = dict(OrganizationRepository(self.session).people(self.org_id))
        described = self._described() if self.owner else {}
        rows = [
            PaybackOut(
                id=payback.id,
                document_id=document.id,
                person=names.get(payback.requested_by, "Someone"),
                mine=payback.requested_by == self.caller.user.id,
                vendor=vendor,
                on=receipt.issued_on if receipt else None,
                amount=(
                    SignedMoney(
                        amount_minor=receipt.total_minor, currency=Currency(receipt.currency)
                    )
                    if receipt is not None and receipt.total_minor is not None
                    else None
                ),
                state=_state(payback.state),
                reason=payback.reason,
                decided_by=names.get(payback.decided_by) if payback.decided_by else None,
                transfer=described.get(payback.charge_id) if payback.charge_id else None,
            )
            for payback, document, receipt, vendor in self.repo.listed(only)
        ]
        waiting = self.owner and any(row.state == "approved" for row in rows)
        return PaybacksOut(
            paybacks=rows,
            can_decide=self.owner,
            can_add_sample_claims=(
                self.owner
                and sample.is_school(self.caller)
                and bool(sample.missing_school_paybacks(self.caller))
            ),
            transfers=Simple(self.caller).bank_check().missing if waiting else [],
        )

    def _described(self) -> dict[UUID, str]:
        from app.repositories.bank import ChargeRepository

        charges = ChargeRepository(self.session, self.org_id)
        found: dict[UUID, str] = {}
        for charge_id in self.repo.transfers():
            charge = charges.get(charge_id)
            if charge is not None:
                found[charge_id] = f"{charge.description}, {charge.posted_on:%-d %b}"
        return found

    # Helpers

    def _asked(self, payback_id: UUID) -> Payback:
        take_turns(self.session, self.org_id)
        found = self.repo.one(payback_id)
        if found is None:
            raise not_found("pay-back request")
        if found.state != "asked":
            raise ApiError(409, "decided", "This request was already decided.")
        return found

    def _receipt(self, document_id: UUID) -> Receipt:
        receipt = ReceiptRepository(self.session, self.org_id).of_document(document_id)
        if receipt is None:
            raise ApiError(409, "not_ready", "This receipt is still being read.")
        return receipt

    def _decide(self, found: Payback, state: str, reason: str | None, action: str) -> None:
        before = audit.snapshot(found)
        found.state = state
        found.reason = reason
        found.decided_by = self.caller.user.id
        found.decided_at = database_now(self.session)
        found.version += 1
        self.session.flush()
        self._record(action, found, before)

    def _record(self, action: str, row: Payback, before: dict[str, object] | None) -> None:
        audit.record(
            self.session,
            org_id=self.org_id,
            actor_id=self.caller.user.id,
            action=action,
            entity_id=row.id,
            before=before,
            after=audit.snapshot(row),
        )


def _state(value: str) -> PaybackState:
    if value == "approved":
        return "approved"
    if value == "declined":
        return "declined"
    if value == "paid_back":
        return "paid_back"
    return "asked"
