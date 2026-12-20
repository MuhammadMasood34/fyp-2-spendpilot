"""Client invoices, made from a project's client bill. Owners only.

An invoice is an issued client statement with a number. Its lines and total are saved when it is
made and never change: the database keeps a cost on at most one issued statement, and cancelling
(voiding) frees its costs. It counts as paid only from money that arrived in the bank: a payment
proof whose bank row was found. A screenshot alone never pays an invoice.
"""

from datetime import date
from uuid import UUID

from app import audit
from app.context import OrgCaller
from app.domain.dates import today_in
from app.domain.forecast import month_after
from app.domain.kinds import kind_of
from app.domain.money import Currency, SignedMoney, show_money
from app.domain.statements import markup_of
from app.errors import ApiError, not_found, stale
from app.invoice_pdf import Invoice, Line, render
from app.models import ClientStatement, PaymentProof, Project
from app.repositories.invoices import InvoiceRepository, Linked, arrived_minor
from app.repositories.people import OrganizationRepository
from app.repositories.splits import ISSUED, VOIDED, ProjectLineRepository, StatementRepository
from app.repositories.tenant import take_turns
from app.repositories.work import ClientRepository, ProjectRepository
from app.simple_schemas import (
    CostLine,
    InvoiceChoice,
    InvoiceOut,
    InvoiceProof,
    InvoiceState,
    ProjectMoneyOut,
)

EVER = (date(1900, 1, 1), date(9999, 1, 1))


def label(number: int) -> str:
    return f"INV-{number:04d}"


class Invoices:
    def __init__(self, caller: OrgCaller) -> None:
        self.caller = caller
        self.session = caller.session
        self.org_id = caller.org_id
        self.base = caller.currency
        self.repo = InvoiceRepository(caller.session, caller.org_id)

    def money(self, amount_minor: int) -> SignedMoney:
        return SignedMoney(amount_minor=amount_minor, currency=self.base)

    def _project(self, project_id: UUID) -> Project:
        project = ProjectRepository(self.session, self.org_id).get(project_id)
        if project is None:
            raise not_found("project")
        return project

    # Making one

    def create(self, project_id: UUID, first: date, fee_percent: int) -> InvoiceOut:
        """The month's client bill as a numbered invoice: the costs no other invoice holds, less
        payments a person said were not ours."""
        from app.simple import Simple  # Here, not at the top: simple imports what imports this.

        take_turns(self.session, self.org_id)
        project = self._project(project_id)
        if project.client_id is None:
            raise ApiError(422, "internal_project", "An internal project has no client to bill.")
        lines = Simple(self.caller).bill_lines(project.id, first, month_after(first))
        if not lines:
            raise ApiError(
                409,
                "nothing_to_bill",
                f"Nothing is left to bill for {first:%B %Y}: every cost of {project.name} that "
                "month is already on an invoice, or there are none.",
            )
        costs = sum(line.amount_minor for line in lines)
        markup_bp = fee_percent * 100
        made = self.repo.add(
            ClientStatement(
                project_id=project.id,
                period=first,
                state=ISSUED,
                markup_bp=markup_bp,
                total_minor=costs + markup_of(costs, markup_bp),
                number=self.repo.next_number(),
                version=1,
            )
        )
        line_ids = [line.line_id for line in lines if line.line_id is not None]
        StatementRepository(self.session, self.org_id).add_lines(made.id, line_ids)
        self._record("invoice.created", made, None)
        return self._out(made, project, self._linked([made.id]))

    def cancel(self, statement_id: UUID, version: int) -> InvoiceOut:
        """Cancelling frees its costs for another invoice. It stays in the history."""
        take_turns(self.session, self.org_id)
        found = self.repo.get_for_update(statement_id)
        if found is None or found.number is None:
            raise not_found("invoice")
        if found.version != version:
            raise stale("invoice")
        if found.state != ISSUED:
            raise ApiError(409, "not_issued", "This invoice is already cancelled.")
        before = audit.snapshot(found)
        found.state = VOIDED
        found.version += 1
        self.session.flush()
        self._record("invoice.cancelled", found, before)
        return self._out(found, self._project(found.project_id), self._linked([found.id]))

    # Reading

    def of_project(self, project_id: UUID) -> ProjectMoneyOut:
        from app.simple import Simple

        project = self._project(project_id)
        invoices = self.repo.of_project(project.id)
        linked = self._linked([invoice.id for invoice in invoices])
        proofs = self.repo.proofs(project_id=project.id)
        paid = sum(arrived_minor(item.charge) for item in proofs)
        spent = sum(
            line.amount_minor
            for line in Simple(self.caller).counted(*EVER)
            if line.project_id == project.id
        )
        return ProjectMoneyOut(
            invoices=[self._out(invoice, project, linked) for invoice in invoices],
            client_paid=self.money(paid),
            spent=self.money(spent),
            left_after_purchases=self.money(paid - spent),
        )

    def one(self, statement_id: UUID) -> InvoiceOut:
        found = self.repo.get(statement_id)
        if found is None or found.number is None:
            raise not_found("invoice")
        return self._out(found, self._project(found.project_id), self._linked([found.id]))

    def pdf(self, statement_id: UUID) -> tuple[str, bytes]:
        out = self.one(statement_id)
        organization = OrganizationRepository(self.session).current(self.org_id)
        show = self._show
        made = Invoice(
            number=out.label,
            issued_on=f"{out.issued_on:%-d %B %Y}",
            period=f"{out.month:%B %Y}",
            seller=organization.name if organization else "",
            client=out.client_name or "",
            project=out.project,
            lines=[
                Line(line.vendor, f"{line.on:%-d %b %Y}", show(line.amount)) for line in out.lines
            ],
            costs=show(out.costs),
            fee_label=f"Our fee ({out.fee_percent}%)",
            fee=show(out.fee),
            total=show(out.total),
        )
        return f"{out.label} {out.project}.pdf".replace('"', ""), render(made)

    def _show(self, money: SignedMoney) -> str:
        return show_money(money.amount_minor, Currency(money.currency))

    def _linked(self, statement_ids: list[UUID]) -> dict[UUID, list[Linked]]:
        found: dict[UUID, list[Linked]] = {}
        for item in self.repo.proofs(statement_ids=statement_ids):
            if item.statement_id is not None:
                found.setdefault(item.statement_id, []).append(item)
        return found

    def _out(
        self, invoice: ClientStatement, project: Project, linked: dict[UUID, list[Linked]]
    ) -> InvoiceOut:
        assert invoice.number is not None  # noqa: S101 - only numbered ones come here
        ids = StatementRepository(self.session, self.org_id).line_ids(invoice.id)
        lines = ProjectLineRepository(self.session, self.org_id).by_ids(ids)
        costs = sum(item.line.amount_minor for item in lines)
        fee = markup_of(costs, invoice.markup_bp)
        total = invoice.total_minor if invoice.total_minor is not None else costs + fee
        proofs = linked.get(invoice.id, [])
        paid = sum(arrived_minor(item.charge) for item in proofs)
        client = (
            ClientRepository(self.session, self.org_id).get(project.client_id)
            if project.client_id
            else None
        )
        return InvoiceOut(
            id=invoice.id,
            number=invoice.number,
            label=label(invoice.number),
            project_id=project.id,
            project=project.name,
            client_name=client.name if client else None,
            month=invoice.period,
            issued_on=today_in(self.caller.timezone, invoice.created_at),
            state=_state(invoice.state, paid, total),
            lines=[
                CostLine(
                    document_id=None,
                    vendor=item.vendor_name or item.charge.description,
                    on=item.charge.posted_on,
                    kind=kind_of(item.vendor_name, item.charge.description),
                    amount=self.money(item.line.amount_minor),
                    note=None,
                )
                for item in lines
            ],
            costs=self.money(costs),
            fee_percent=invoice.markup_bp // 100,
            fee=self.money(fee),
            total=self.money(total),
            paid=self.money(paid),
            left=self.money(max(0, total - paid)),
            proofs=[
                InvoiceProof(
                    document_id=item.document_id,
                    amount=(
                        SignedMoney(
                            amount_minor=item.proof.amount_minor, currency=item.proof.currency
                        )
                        if item.proof.amount_minor is not None and item.proof.currency
                        else None
                    ),
                    arrived=item.charge is not None,
                )
                for item in proofs
            ],
            version=invoice.version,
        )

    # Payments

    def choices(self, proof: PaymentProof) -> list[InvoiceChoice]:
        """The project's open invoices this payment could be for. One is suggested when the
        payment's amount is exactly what is left on it."""
        project = self._project(proof.project_id)
        invoices = [item for item in self.repo.of_project(project.id) if item.state == ISSUED]
        linked = self._linked([item.id for item in invoices])
        made = [self._out(item, project, linked) for item in invoices]
        return [
            InvoiceChoice(
                id=item.id,
                label=item.label,
                left=item.left,
                suggested=(
                    proof.currency == self.base.value
                    and proof.amount_minor == item.left.amount_minor
                    and item.left.amount_minor > 0
                ),
            )
            for item in made
            if item.state != "paid" or item.id == proof.statement_id
        ]

    def check_link(self, proof: PaymentProof, statement_id: UUID) -> ClientStatement:
        found = self.repo.get(statement_id)
        if found is None or found.number is None:
            raise not_found("invoice")
        if found.project_id != proof.project_id:
            raise ApiError(422, "other_project", "Choose an invoice of this payment's project.")
        if found.state != ISSUED:
            raise ApiError(409, "not_issued", "This invoice is cancelled.")
        return found

    def _record(
        self, action: str, invoice: ClientStatement, before: dict[str, object] | None
    ) -> None:
        audit.record(
            self.session,
            org_id=self.org_id,
            actor_id=self.caller.user.id,
            action=action,
            entity_id=invoice.id,
            before=before,
            after=audit.snapshot(invoice),
        )


def _state(state: str, paid: int, total: int) -> InvoiceState:
    if state == VOIDED:
        return "cancelled"
    if paid <= 0:
        return "unpaid"
    if paid < total:
        return "part_paid"
    return "paid"
