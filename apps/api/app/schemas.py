"""What goes in and out of the API. The TypeScript client is generated from these."""

import re
from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Literal, Self
from uuid import UUID
from zoneinfo import available_timezones

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.domain.checks import Doubt
from app.domain.draft import DraftKind, FieldName
from app.domain.duplicates import DuplicateReason
from app.domain.invitations import InvitationState, normalize_email
from app.domain.money import Currency, Money, SignedMoney

_EMAIL = re.compile(r"[^@\s]+@[^@\s.]+(\.[^@\s.]+)+")
_TIMEZONES = available_timezones()


def _email(value: str) -> str:
    value = normalize_email(value)
    if len(value) > 254 or not _EMAIL.fullmatch(value):
        raise ValueError("Enter a full email address, such as sana@example.com.")
    return value


def _timezone(value: str) -> str:
    if value not in _TIMEZONES:
        raise ValueError("That time zone isn't known.")
    return value


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Email = Annotated[str, AfterValidator(_email)]
Timezone = Annotated[str, AfterValidator(_timezone)]
MarkupBp = Annotated[int, Field(strict=True, ge=0, le=10_000)]
Headcount = Annotated[int, Field(strict=True, ge=0, le=100_000)]
Version = Annotated[int, Field(strict=True, ge=1)]
Token = Annotated[str, StringConstraints(min_length=20, max_length=200)]


class Role(StrEnum):
    OWNER = "owner"
    FINANCE = "finance"
    PROJECT_LEAD = "project_lead"
    MEMBER = "member"


# Finance and project lead exist in the data model but have no permissions built yet.
InvitableRole = Literal["owner", "member"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Page[T](BaseModel):
    items: list[T]
    next_cursor: str | None


class OrganizationIn(Input):
    name: Name
    base_currency: Currency
    timezone: Timezone


class OrganizationOut(BaseModel):
    id: UUID
    name: str
    base_currency: Currency
    timezone: str
    role: Role


class Me(BaseModel):
    id: UUID
    name: str
    email: str
    organizations: list[OrganizationOut]


class ClientIn(Input):
    name: Name
    default_markup_bp: MarkupBp = 0


class ClientEdit(Input):
    version: Version
    name: Name | None = None
    default_markup_bp: MarkupBp | None = None


class ClientOut(BaseModel):
    id: UUID
    name: str
    default_markup_bp: int
    version: int


class ProjectIn(Input):
    """A project with no client is internal."""

    name: Name
    client_id: UUID | None = None
    budget: Money | None = None
    monthly_fee: Money | None = None
    headcount: Headcount | None = None


class ProjectEdit(Input):
    """Only the fields that are sent change. Sending null clears a field."""

    version: Version
    name: Name | None = None
    client_id: UUID | None = None
    budget: Money | None = None
    monthly_fee: Money | None = None
    headcount: Headcount | None = None
    archived: bool | None = None


class ProjectOut(BaseModel):
    id: UUID
    name: str
    client_id: UUID | None
    client_name: str | None
    budget: Money | None
    monthly_fee: Money | None
    headcount: int | None
    color_slot: int | None
    archived_at: datetime | None
    version: int


class InvitationIn(Input):
    email: Email
    role: InvitableRole


class InvitationOut(BaseModel):
    id: UUID
    email: str
    role: Role
    state: InvitationState
    created_at: datetime
    expires_at: datetime


class InvitationCreated(InvitationOut):
    """The token is in the first response only. It is never stored, so it can't be resent."""

    token: str | None

    def without_token(self) -> Self:
        return self.model_copy(update={"token": None})


class InvitationToken(Input):
    token: Token


class InvitationPreview(BaseModel):
    organization_name: str
    role: Role


class ProjectName(BaseModel):
    """All that someone adding a receipt may know about a project."""

    id: UUID
    name: str


# Documents and receipts


class DocumentStatus(StrEnum):
    UPLOADED = "uploaded"
    READING = "reading"
    CHECKING = "checking"
    MATCHING = "matching"
    READY = "ready"
    NEEDS_CHECK = "needs_check"
    APPROVED = "approved"
    DUPLICATE = "duplicate"
    REJECTED = "rejected"
    FAILED = "failed"


class UploadIn(Input):
    size_bytes: Annotated[int, Field(strict=True, ge=1)]


class UploadLink(BaseModel):
    """Send the file to url with PUT, then create the document with upload_id."""

    upload_id: UUID
    url: str


class DocumentIn(Input):
    upload_id: UUID
    file_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    project_id: UUID | None = None


class DocumentRow(BaseModel):
    """One line in the Inbox list."""

    id: UUID
    file_name: str
    status: DocumentStatus
    created_at: datetime
    vendor_name: str | None
    total: SignedMoney | None
    possible_duplicate: bool
    unsure: list[FieldName]


class DocumentAdded(BaseModel):
    """already_added means this exact file was here before, and nothing was added.

    document is null when it belongs to someone whose receipts you may not see.
    """

    result: Literal["added", "already_added"]
    document: DocumentRow | None


class DocumentPage(Page[DocumentRow]):
    waiting: int
    """How many are waiting for a person, on every page together."""


class VendorName(BaseModel):
    id: UUID
    name: str


class Place(BaseModel):
    """Where something is on a page, in ten-thousandths of the page's width and height."""

    page: int
    x: int
    y: int
    width: int
    height: int


class FieldOut(BaseModel):
    clear: bool
    by_person: bool
    doubts: list[Doubt]
    evidence: str | None
    place: Place | None


class FieldsOut(BaseModel):
    vendor: FieldOut
    issued_on: FieldOut
    currency: FieldOut
    total: FieldOut
    tax: FieldOut


class LineOut(BaseModel):
    text: str
    amount: SignedMoney | None


class ReceiptOut(BaseModel):
    id: UUID
    version: int
    kind: DraftKind
    vendor: VendorName | None
    similar_vendor: VendorName | None
    issued_on: date | None
    currency: Currency
    total: SignedMoney | None
    tax: SignedMoney
    invoice_number: str | None
    lines: list[LineOut]
    fields: FieldsOut
    adds_up: bool | None
    suggested_total: SignedMoney | None


class DuplicateOut(BaseModel):
    """The receipt this one looks like. original is null when you may not see it."""

    reason: DuplicateReason
    original: DocumentRow | None


class EventOut(BaseModel):
    step: str
    message: str
    duration_ms: int
    created_at: datetime


class Progress(BaseModel):
    """What happened to a document in its latest attempt. The Inbox asks for this every second."""

    status: DocumentStatus
    failure_reason: str | None
    events: list[EventOut]


class DocumentOut(DocumentRow, Progress):
    added_by: str
    project_name: str | None
    duplicate: DuplicateOut | None
    receipt: ReceiptOut | None


class FileOut(BaseModel):
    """Links that work for a few minutes. pages are pictures; original is the file itself."""

    original: str
    pages: list[str]


class ResolveDuplicate(Input):
    action: Literal["remove", "keep"]


class LineIn(Input):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    amount: SignedMoney | None


class ReceiptEdit(Input):
    """Only the fields that are sent change. A field that is sent counts as checked by a person,
    even when its value stays the same."""

    version: Version
    issued_on: date | None = None
    currency: Currency | None = None
    total: SignedMoney | None = None
    tax: SignedMoney | None = None
    invoice_number: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] | (
        None
    ) = None
    lines: Annotated[list[LineIn], Field(max_length=200)] | None = None


class VendorChoice(Input):
    """Either a vendor from the list, or a name."""

    vendor_id: UUID | None = None
    name: Name | None = None

    @model_validator(mode="after")
    def _one_of_them(self) -> Self:
        if (self.vendor_id is None) == (self.name is None):
            raise ValueError("Choose a vendor or enter a name.")
        return self


class VendorPreview(BaseModel):
    """What a correction would do. Nothing has changed yet."""

    vendor_name: str
    renames: bool
    other_receipts: int


class VendorCorrection(VendorChoice):
    """Changing every receipt needs the number of other receipts the person agreed to."""

    version: Version
    apply_to: Literal["this", "all"]
    other_receipts: Annotated[int, Field(strict=True, ge=0)] | None = None


class Health(BaseModel):
    status: Literal["ok", "unavailable"]
    database: Literal["ok", "unavailable"]
