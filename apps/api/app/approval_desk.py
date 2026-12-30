"""Approvals that move between people and departments, inside the app.

A request is sent to one person or one department. Whoever holds it approves it (optionally
sending it on for another layer), sends it to someone else, or rejects it with a reason. When it
is sent to a department, every member sees it and the first to act decides. Nobody approves their
own request, and a finished request never changes again (the database refuses it too).

An approval never creates, changes or pays a cost. A linked receipt can be opened from the request
by its reviewers. Only the sender, the people and departments it reached, and the owner can see it.
"""

from dataclasses import dataclass
from datetime import date
from typing import Any, Literal
from uuid import UUID

from app import audit
from app.approval_schemas import (
    ApprovalsOut,
    ApproveIn,
    DepartmentOut,
    DepartmentsOut,
    ForwardIn,
    LinkChoices,
    LinkOut,
    RejectIn,
    RequestIn,
    RequestOut,
    RequestRow,
    StepOut,
    TeammateOut,
)
from app.context import OrgCaller
from app.domain.money import Currency, SignedMoney, show_money
from app.errors import ApiError, not_found, stale
from app.invoices import label as invoice_label
from app.models import ApprovalRequest, ApprovalStep, Department, Document
from app.repositories.approvals import ApprovalRepository, DepartmentRepository, Teammate
from app.repositories.people import is_sample_email
from app.repositories.receipts import DocumentRepository, ReceiptRepository
from app.repositories.simple import SimpleRepository
from app.repositories.tenant import database_now, lock
from app.schemas import Role

WAITING = "waiting"
APPROVED = "approved"
REJECTED = "rejected"


@dataclass(frozen=True)
class Attachment:
    path: str
    name: str
    content_type: str


def _month(day: date) -> str:
    return day.strftime("%B %Y")


class ApprovalDesk:
    def __init__(self, caller: OrgCaller) -> None:
        self.caller = caller
        self.session = caller.session
        self.org_id = caller.org_id
        self.me = caller.user.id
        self.departments = DepartmentRepository(caller.session, caller.org_id)
        self.repo = ApprovalRepository(caller.session, caller.org_id)
        self._people: list[Teammate] | None = None
        self._names: dict[UUID, str] | None = None

    @property
    def owner(self) -> bool:
        return self.caller.role is Role.OWNER

    # Names

    @property
    def people(self) -> list[Teammate]:
        if self._people is None:
            self._people = self.departments.people()
        return self._people

    @property
    def department_names(self) -> dict[UUID, str]:
        if self._names is None:
            self._names = {item.id: item.name for item in self.departments.listed()}
        return self._names

    def _person(self, user_id: UUID) -> Teammate | None:
        return next((item for item in self.people if item.user_id == user_id), None)

    def _name(self, user_id: UUID | None) -> str:
        found = self._person(user_id) if user_id else None
        return found.name if found else "Someone"

    def _person_label(self, user_id: UUID, department_id: UUID | None = None) -> str:
        """'Ali Raza (Logistics)', or just the name when they are in no department."""
        found = self._person(user_id)
        if department_id is None and found is not None:
            department_id = found.department_id
        name = found.name if found else "Someone"
        department = self.department_names.get(department_id) if department_id else None
        return f"{name} ({department})" if department else name

    def _target(self, user_id: UUID | None, department_id: UUID | None) -> str:
        if user_id is not None:
            return self._person_label(user_id)
        if department_id is not None:
            return self.department_names.get(department_id, "a department")
        return "nobody"

    @property
    def my_department(self) -> UUID | None:
        found = self._person(self.me)
        return found.department_id if found else None

    # Departments

    def departments_out(self) -> DepartmentsOut:
        names = self.department_names
        heads = {
            item.department_id: item.user_id for item in self.people if item.is_department_head
        }
        return DepartmentsOut(
            departments=[
                DepartmentOut(
                    id=department_id,
                    name=name,
                    people=[
                        item.name for item in self.people if item.department_id == department_id
                    ],
                    head_user_id=heads.get(department_id),
                )
                for department_id, name in names.items()
            ],
            people=[
                TeammateOut(
                    user_id=item.user_id,
                    name=item.name,
                    department_id=item.department_id,
                    department=names.get(item.department_id) if item.department_id else None,
                )
                for item in self.people
            ],
            can_change=self.owner,
            can_set_heads=self.owner and self.departments.supports_heads,
        )

    def add_department(self, name: str) -> DepartmentsOut:
        lock(self.session, "departments", self.org_id)
        if self.departments.named(name) is not None:
            raise ApiError(
                409, "already_there", f"There is already a department called {name}.", "name"
            )
        made = self.departments.add(Department(name=name, version=1))
        audit.record(
            self.session,
            org_id=self.org_id,
            actor_id=self.me,
            action="department.created",
            entity_id=made.id,
            after={**audit.snapshot(made), "words": f"added the department {name}"},
        )
        self._names = None
        return self.departments_out()

    def place(self, user_id: UUID, department_id: UUID | None) -> DepartmentsOut:
        lock(self.session, "departments", self.org_id)
        membership = self.departments.membership(user_id)
        if membership is None:
            raise not_found("person")
        if department_id is not None and department_id not in self.department_names:
            raise ApiError(
                422, "unknown_department", "Choose one of the departments.", "department_id"
            )
        if membership.department_id != department_id:
            before = audit.snapshot(membership)
            membership.department_id = department_id
            if self.departments.supports_heads:
                membership.is_department_head = False
            self.session.flush()
            person = self._name(user_id)
            words = (
                f"put {person} in {self.department_names[department_id]}"
                if department_id
                else f"took {person} out of their department"
            )
            audit.record(
                self.session,
                org_id=self.org_id,
                actor_id=self.me,
                action="membership.department",
                entity_id=membership.id,
                before=before,
                after={**audit.snapshot(membership), "words": words},
            )
            self._people = None
        return self.departments_out()

    def set_head(self, department_id: UUID, user_id: UUID | None) -> DepartmentsOut:
        if not self.departments.supports_heads:
            raise ApiError(
                409,
                "department_heads_unavailable",
                "Update the database to migration 0014 to assign department heads.",
            )
        lock(self.session, "departments", self.org_id)
        name = self.department_names.get(department_id)
        if name is None:
            raise not_found("department")
        chosen = self.departments.membership(user_id) if user_id is not None else None
        if user_id is not None and (chosen is None or chosen.department_id != department_id):
            raise ApiError(422, "head_not_in_department", "Choose a member of this department.")
        previous = self.departments.head(department_id)
        if previous is chosen:
            return self.departments_out()
        if previous is not None:
            previous.is_department_head = False
            self.session.flush()
        if chosen is not None:
            chosen.is_department_head = True
        self._people = None
        words = (
            f"named {self._name(user_id)} as head of {name}"
            if user_id is not None
            else f"cleared the head of {name}"
        )
        audit.record(
            self.session,
            org_id=self.org_id,
            actor_id=self.me,
            action="department.head",
            entity_id=department_id,
            before={"head_user_id": str(previous.user_id) if previous else None},
            after={"head_user_id": str(user_id) if user_id else None, "words": words},
        )
        return self.departments_out()

    # Reading

    def listed(self) -> ApprovalsOut:
        waiting = [
            item
            for item in self.repo.waiting_for(self.me, self.my_department)
            if item.sent_by != self.me
        ]
        return ApprovalsOut(
            waiting=[self._row(item) for item in waiting],
            sent=[self._row(item) for item in self.repo.sent_by(self.me)],
        )

    def _visible(self, request_id: UUID) -> ApprovalRequest:
        found = self.repo.visible(request_id, self.me, self.my_department, everyone=self.owner)
        if found is None:
            raise not_found("request")
        return found

    def one(self, request_id: UUID) -> RequestOut:
        return self._out(self._visible(request_id))

    def file_path(self, request_id: UUID) -> str:
        found = self._visible(request_id)
        if found.file_path is None:
            raise not_found("file")
        return found.file_path

    def receipt_file_path(self, request_id: UUID) -> str:
        document = self._linked_receipt(self._visible(request_id))
        if document is None or self._receipt_access(document) is None:
            raise not_found("file")
        return document.storage_path

    def _where(self, item: ApprovalRequest) -> str:
        if item.state == APPROVED:
            return "Approved"
        if item.state == REJECTED:
            return "Rejected"
        return f"Waiting for {self._target(item.to_user_id, item.to_department_id)}"

    def _row(self, item: ApprovalRequest) -> RequestRow:
        return RequestRow(
            id=item.id,
            title=item.title,
            kind=item.kind,
            amount=SignedMoney(amount_minor=item.amount_minor, currency=Currency(item.currency))
            if item.amount_minor is not None and item.currency
            else None,
            state=item.state,
            where=self._where(item),
            sent_by=self._person_label(item.sent_by),
            sent_by_id=item.sent_by,
            sent_at=item.created_at,
            version=item.version,
        )

    def _holds(self, item: ApprovalRequest) -> bool:
        if item.state != WAITING or item.sent_by == self.me:
            return False
        if item.to_user_id is not None:
            return item.to_user_id == self.me
        return item.to_department_id is not None and item.to_department_id == self.my_department

    def _out(self, item: ApprovalRequest) -> RequestOut:
        steps = self.repo.steps([item.id])[item.id]
        holds = self._holds(item)
        return RequestOut(
            **self._row(item).model_dump(),
            note=item.note,
            reason=item.reason,
            decided_by=self._person_label(item.decided_by) if item.decided_by else None,
            file_name=item.file_name,
            link=self._link(item),
            steps=[self._step(step) for step in steps],
            can_act=holds,
            can_approve=holds and item.sent_by != self.me,
        )

    def _step(self, step: ApprovalStep) -> StepOut:
        actor = self._person_label(step.actor_id, step.actor_department_id)
        target = self._target(step.to_user_id, step.to_department_id)
        words = {
            "sent": f"{actor} sent to {target}",
            "forwarded": f"{actor} sent it to {target} instead",
            "approved": f"{actor} approved",
            "approved_and_sent": f"{actor} approved and sent to {target}",
            "rejected": f"{actor} rejected",
        }[step.action]
        return StepOut(words=words, note=step.note, at=step.created_at)

    # Links: only references

    def _linked_receipt(self, item: ApprovalRequest) -> Document | None:
        if item.document_id is None:
            return None
        return DocumentRepository(self.session, self.org_id).get(item.document_id)

    def _receipt_access(self, document: Document) -> Literal["review", "file"] | None:
        if self.owner or document.uploaded_by == self.me:
            return "review"
        return None if is_sample_email(self.caller.user.email) else "file"

    def _receipt_label(self, document: Document) -> str:
        receipt = ReceiptRepository(self.session, self.org_id).of_document(document.id)
        vendor = SimpleRepository(self.session, self.org_id).vendors_of_documents([document.id])
        parts = [vendor.get(document.id) or document.file_name]
        if receipt is not None and receipt.total_minor is not None:
            parts.append(show_money(receipt.total_minor, Currency(receipt.currency)))
        if receipt is not None and receipt.issued_on is not None:
            parts.append(receipt.issued_on.strftime("%-d %b %Y"))
        return "Receipt: " + ", ".join(parts)

    def _invoice_label(self, statement_id: UUID) -> str | None:
        found = self.repo.invoice(statement_id)
        if found is None or found[0].number is None:
            return None
        statement, project = found
        return (
            f"Invoice {invoice_label(statement.number)} for {project}, {_month(statement.period)}"  # type: ignore[arg-type]
        )

    def _link(self, item: ApprovalRequest) -> LinkOut | None:
        if item.document_id is not None:
            document = self._linked_receipt(item)
            if document is None:
                return None
            return LinkOut(
                kind="receipt",
                id=document.id,
                label=self._receipt_label(document),
                receipt_access=self._receipt_access(document),
            )
        if item.statement_id is not None:
            words = self._invoice_label(item.statement_id)
            return LinkOut(kind="invoice", id=item.statement_id, label=words) if words else None
        return None

    def link_choices(self) -> LinkChoices:
        """Receipts this person may see, and issued invoices for an owner."""
        from app.simple import Simple  # Here: simple imports a great deal.

        to_check, saved = Simple(self.caller).receipt_rows(limit=200)
        receipts = []
        for row in [*to_check, *saved]:
            if row.document_id is None:
                continue
            parts = [row.vendor]
            if row.amount is not None:
                parts.append(show_money(row.amount.amount_minor, row.amount.currency))
            if row.on is not None:
                parts.append(row.on.strftime("%-d %b %Y"))
            receipts.append(
                LinkOut(kind="receipt", id=row.document_id, label="Receipt: " + ", ".join(parts))
            )
        invoices = (
            [
                LinkOut(
                    kind="invoice",
                    id=statement.id,
                    label=f"Invoice {invoice_label(statement.number or 0)} for {project}, "
                    f"{_month(statement.period)}",
                )
                for statement, project in self.repo.invoices()
            ]
            if self.owner
            else []
        )
        return LinkChoices(receipts=receipts[:100], invoices=invoices)

    # Acting

    def _check_target(
        self, user_id: UUID | None, department_id: UUID | None, *, sender: UUID, field: str
    ) -> None:
        """A person in the company other than me and the sender, or a department with such a
        person in it."""
        if user_id is not None:
            if self._person(user_id) is None:
                raise ApiError(422, "unknown_person", "Choose someone in the company.", field)
            if user_id == self.me:
                raise ApiError(422, "not_yourself", "Choose someone other than yourself.", field)
            if user_id == sender:
                raise ApiError(
                    422, "not_the_sender", "The person who sent it can't approve it.", field
                )
        if department_id is not None:
            name = self.department_names.get(department_id)
            if name is None:
                raise ApiError(422, "unknown_department", "Choose one of the departments.", field)
            others = [
                item
                for item in self.people
                if item.department_id == department_id and item.user_id not in (self.me, sender)
            ]
            if not others:
                raise ApiError(
                    422,
                    "nobody_there",
                    f"Nobody else is in {name} yet. Choose someone else.",
                    field,
                )

    def create(self, body: RequestIn, attachment: Attachment | None) -> RequestOut:
        self._check_target(body.to_user_id, body.to_department_id, sender=self.me, field="to")
        if body.document_id is not None:
            document = DocumentRepository(self.session, self.org_id, self.caller.sees_only).get(
                body.document_id
            )
            if document is None or document.kind != "receipt":
                raise ApiError(
                    422, "unknown_receipt", "Choose one of your receipts.", "document_id"
                )
        if body.statement_id is not None and (
            not self.owner or self.repo.invoice(body.statement_id) is None
        ):
            raise ApiError(422, "unknown_invoice", "Choose one of the invoices.", "statement_id")
        made = self.repo.add(
            ApprovalRequest(
                title=body.title,
                kind=body.kind,
                amount_minor=body.amount.amount_minor if body.amount else None,
                currency=body.amount.currency.value if body.amount else None,
                note=body.note or None,
                file_path=attachment.path if attachment else None,
                file_name=attachment.name if attachment else None,
                content_type=attachment.content_type if attachment else None,
                document_id=body.document_id,
                statement_id=body.statement_id,
                sent_by=self.me,
                state=WAITING,
                to_user_id=body.to_user_id,
                to_department_id=body.to_department_id,
                version=1,
            )
        )
        self._step_and_audit(
            made,
            "sent",
            note=body.note or None,
            to_user_id=body.to_user_id,
            to_department_id=body.to_department_id,
            before=None,
        )
        self.session.refresh(made)
        return self._out(made)

    def _held(self, request_id: UUID, version: int) -> ApprovalRequest:
        """The request, locked, if it is still waiting for me."""
        visible = self._visible(request_id)
        found = self.repo.get_for_update(visible.id)
        if found is None:
            raise not_found("request")
        if found.state != WAITING:
            who = self._name(found.decided_by)
            done = "approved" if found.state == APPROVED else "rejected"
            raise ApiError(
                409,
                "finished",
                f"{who} already {done} this request. It is finished, so it can't be changed.",
            )
        if found.sent_by == self.me:
            raise ApiError(403, "own_request", "You can't approve your own request.")
        if not self._holds(found):
            raise ApiError(403, "not_yours", "This request is waiting for someone else.")
        if found.version != version:
            raise stale("request")
        return found

    def approve(self, request_id: UUID, body: ApproveIn) -> RequestOut:
        found = self._held(request_id, body.version)
        before = audit.snapshot(found)
        now = database_now(self.session)  # Before any change: one update finishes it.
        nxt = body.next_user_id or body.next_department_id
        if nxt is not None:
            self._check_target(
                body.next_user_id, body.next_department_id, sender=found.sent_by, field="next"
            )
            found.to_user_id, found.to_department_id = body.next_user_id, body.next_department_id
        else:
            found.state = APPROVED
            found.to_user_id = found.to_department_id = None
            found.decided_by = self.me
            found.decided_at = now
        found.version += 1
        self.session.flush()
        self._step_and_audit(
            found,
            "approved_and_sent" if nxt else "approved",
            note=body.note or None,
            to_user_id=body.next_user_id,
            to_department_id=body.next_department_id,
            before=before,
        )
        return self._out(found)

    def forward(self, request_id: UUID, body: ForwardIn) -> RequestOut:
        found = self._held(request_id, body.version)
        self._check_target(body.to_user_id, body.to_department_id, sender=found.sent_by, field="to")
        before = audit.snapshot(found)
        found.to_user_id, found.to_department_id = body.to_user_id, body.to_department_id
        found.version += 1
        self.session.flush()
        self._step_and_audit(
            found,
            "forwarded",
            note=body.note,
            to_user_id=body.to_user_id,
            to_department_id=body.to_department_id,
            before=before,
        )
        return self._out(found)

    def reject(self, request_id: UUID, body: RejectIn) -> RequestOut:
        found = self._held(request_id, body.version)
        before = audit.snapshot(found)
        now = database_now(self.session)  # Before any change: one update finishes it.
        found.state = REJECTED
        found.to_user_id = found.to_department_id = None
        found.decided_by = self.me
        found.decided_at = now
        found.reason = body.reason
        found.version += 1
        self.session.flush()
        self._step_and_audit(
            found,
            "rejected",
            note=body.reason,
            to_user_id=None,
            to_department_id=None,
            before=before,
        )
        return self._out(found)

    def _step_and_audit(
        self,
        item: ApprovalRequest,
        action: str,
        *,
        note: str | None,
        to_user_id: UUID | None,
        to_department_id: UUID | None,
        before: dict[str, Any] | None,
    ) -> None:
        step = self.repo.add_step(
            ApprovalStep(
                request_id=item.id,
                actor_id=self.me,
                actor_department_id=self.my_department,
                action=action,
                to_user_id=to_user_id,
                to_department_id=to_department_id,
                note=note,
            )
        )
        target = self._target(to_user_id, to_department_id)
        words = {
            "sent": f'sent "{item.title}" to {target}',
            "forwarded": f'sent "{item.title}" to {target} instead',
            "approved": f'approved "{item.title}"',
            "approved_and_sent": f'approved "{item.title}" and sent it to {target}',
            "rejected": f'rejected "{item.title}"',
        }[action]
        verb = {"approved_and_sent": "approved"}.get(action, action)
        audit.record(
            self.session,
            org_id=self.org_id,
            actor_id=self.me,
            action=f"approval.{verb}",
            entity_id=item.id,
            before=before,
            after={**audit.snapshot(item), "words": words, "step_id": str(step.id)},
        )
