"""Approvals and departments as the API shows them."""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, StringConstraints, model_validator

from app.domain.money import SignedMoney
from app.schemas import Input, Version

DepartmentName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)
]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
ApprovalKind = Literal["payment", "document", "other"]
ApprovalState = Literal["waiting", "approved", "rejected"]


class DepartmentIn(Input):
    name: DepartmentName


class PlaceIn(Input):
    """Which department a person is in. None takes them out of every department."""

    department_id: UUID | None


class DepartmentHeadIn(Input):
    user_id: UUID | None


class DepartmentOut(BaseModel):
    id: UUID
    name: str
    people: list[str]
    head_user_id: UUID | None = None


class TeammateOut(BaseModel):
    user_id: UUID
    name: str
    department_id: UUID | None
    department: str | None


class DepartmentsOut(BaseModel):
    """Names only, so anyone in the company can choose where to send a request."""

    departments: list[DepartmentOut]
    people: list[TeammateOut]
    can_change: bool
    can_set_heads: bool = False


class Target(Input):
    """A person or a department: exactly one."""

    to_user_id: UUID | None = None
    to_department_id: UUID | None = None

    @model_validator(mode="after")
    def _one(self) -> Self:
        if (self.to_user_id is None) == (self.to_department_id is None):
            raise ValueError("Choose one person or one department.")
        return self


class RequestIn(Target):
    title: Title
    kind: ApprovalKind
    amount: SignedMoney | None = None
    note: Note | None = None
    upload_id: UUID | None = None
    file_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None = (
        None
    )
    document_id: UUID | None = None
    """A receipt this request is about. Only a reference: nothing about it changes."""
    statement_id: UUID | None = None
    """An invoice this request is about. Only a reference."""

    @model_validator(mode="after")
    def _amount_for_payment(self) -> Self:
        if self.kind == "payment" and (self.amount is None or self.amount.amount_minor <= 0):
            raise ValueError("Enter the amount for a payment.")
        if self.kind != "payment" and self.amount is not None:
            raise ValueError("Only a payment has an amount.")
        if self.document_id is not None and self.statement_id is not None:
            raise ValueError("Link a receipt or an invoice, not both.")
        return self


class ApproveIn(Input):
    """Approve. Name a next person or department for another layer, or none to finish."""

    version: Version
    note: Note | None = None
    next_user_id: UUID | None = None
    next_department_id: UUID | None = None

    @model_validator(mode="after")
    def _at_most_one(self) -> Self:
        if self.next_user_id is not None and self.next_department_id is not None:
            raise ValueError("Choose one person or one department.")
        return self


class ForwardIn(Target):
    version: Version
    note: Reason


class RejectIn(Input):
    version: Version
    reason: Reason


class StepOut(BaseModel):
    words: str
    """'Sara Ahmed (HR) sent to Logistics'."""
    note: str | None
    at: datetime


class LinkOut(BaseModel):
    kind: Literal["receipt", "invoice"]
    id: UUID
    label: str
    receipt_access: Literal["review", "file"] | None = None


class RequestRow(BaseModel):
    id: UUID
    title: str
    kind: ApprovalKind
    amount: SignedMoney | None
    state: ApprovalState
    where: str
    """'Waiting for Ali Raza (Logistics)', 'Approved' or 'Rejected'."""
    sent_by: str
    sent_by_id: UUID
    sent_at: datetime
    version: int


class RequestOut(RequestRow):
    note: str | None
    reason: str | None
    decided_by: str | None
    file_name: str | None
    link: LinkOut | None
    steps: list[StepOut]
    can_act: bool
    """It is waiting for this person, or for their department."""
    can_approve: bool
    """can_act, and they did not send it: nobody approves their own request."""


class ApprovalsOut(BaseModel):
    waiting: list[RequestRow]
    sent: list[RequestRow]


class FileLink(BaseModel):
    url: str


class LinkChoices(BaseModel):
    receipts: list[LinkOut]
    invoices: list[LinkOut]
