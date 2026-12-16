"""What goes in and out of the API. The TypeScript client is generated from these."""

import re
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal, Self
from uuid import UUID
from zoneinfo import available_timezones

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from app.domain.invitations import InvitationState, normalize_email
from app.domain.money import Currency, Money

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


class Health(BaseModel):
    status: Literal["ok", "unavailable"]
    database: Literal["ok", "unavailable"]
