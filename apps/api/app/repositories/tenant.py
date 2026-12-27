"""Base for every repository whose rows belong to one organization.

This is the first lock: a repository cannot be made without an org_id, and every query it builds
filters on it. Row-level security is the second lock.
"""

import base64
import binascii
from collections.abc import Sequence
from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Select, func, select, text, tuple_
from sqlalchemy.orm import Session

from app.errors import ApiError
from app.models import (
    Account,
    ApprovalRequest,
    ApprovalStep,
    AuditEvent,
    Charge,
    Client,
    ClientStatement,
    ClientStatementLine,
    Department,
    Document,
    DocumentEvent,
    Extraction,
    FileCheck,
    FxRate,
    IdempotencyKey,
    Invitation,
    Match,
    Payback,
    PaymentFlag,
    PaymentProof,
    Project,
    Receipt,
    ReceiptLine,
    Rule,
    SplitLine,
    SplitSet,
    StatementImport,
    Vendor,
)

type TenantModel = (
    Client
    | Project
    | Invitation
    | AuditEvent
    | IdempotencyKey
    | Vendor
    | Document
    | DocumentEvent
    | Extraction
    | Receipt
    | ReceiptLine
    | Account
    | StatementImport
    | Charge
    | FxRate
    | Match
    | Rule
    | SplitSet
    | SplitLine
    | ClientStatement
    | ClientStatementLine
    | PaymentProof
    | FileCheck
    | PaymentFlag
    | Payback
    | Department
    | ApprovalRequest
    | ApprovalStep
)


def encode_cursor(row: TenantModel) -> str:
    return encode_place(row.created_at, row.id)


def decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    when, row_id = _split(cursor)
    try:
        moment = datetime.fromisoformat(when)
    except ValueError:
        raise _bad_cursor() from None
    if moment.tzinfo is None:
        raise _bad_cursor()
    return moment, row_id


def encode_place(when: date, row_id: UUID) -> str:
    return base64.urlsafe_b64encode(f"{when.isoformat()}|{row_id}".encode()).decode()


def decode_place(cursor: str) -> tuple[date, UUID]:
    """For lists in the order of a day rather than of when a row was added."""
    when, row_id = _split(cursor)
    try:
        return date.fromisoformat(when), row_id
    except ValueError:
        raise _bad_cursor() from None


def _split(cursor: str) -> tuple[str, UUID]:
    try:
        when, _, row_id = base64.urlsafe_b64decode(cursor.encode()).decode().partition("|")
        return when, UUID(row_id)
    except (binascii.Error, ValueError):
        raise _bad_cursor() from None


def _bad_cursor() -> ApiError:
    return ApiError(
        422, "invalid", "That page link isn't valid. Start from the first page.", "cursor"
    )


class TenantRepository[M: TenantModel]:
    model: type[M]

    def __init__(self, session: Session, org_id: UUID) -> None:
        self._session = session
        self._org_id = org_id

    def _rows(self) -> Select[M]:
        return select(self.model).where(self.model.org_id == self._org_id)

    def get(self, row_id: UUID) -> M | None:
        return self._session.scalar(self._rows().where(self.model.id == row_id))

    def get_for_update(self, row_id: UUID) -> M | None:
        return self._session.scalar(self._rows().where(self.model.id == row_id).with_for_update())

    def add(self, row: M) -> M:
        row.org_id = self._org_id
        self._session.add(row)
        self._session.flush()
        return row

    def page(
        self,
        *,
        limit: int,
        cursor: str | None,
        where: Sequence[ColumnElement[bool]] = (),
        newest_first: bool = False,
    ) -> tuple[list[M], str | None]:
        place = tuple_(self.model.created_at, self.model.id)
        query = self._rows().where(*where)
        if cursor is not None:
            after = decode_cursor(cursor)
            query = query.where(place < after if newest_first else place > after)
        order: tuple[Any, ...] = (
            (self.model.created_at.desc(), self.model.id.desc())
            if newest_first
            else (self.model.created_at, self.model.id)
        )
        rows = list(self._session.scalars(query.order_by(*order).limit(limit + 1)))
        more = len(rows) > limit
        rows = rows[:limit]
        return rows, encode_cursor(rows[-1]) if more else None


TAKING_TURNS = "taking_turns"


def take_turns(session: Session, org_id: UUID) -> None:
    """The company's own lock: what one person decides changes what others may. Others wait until
    this transaction ends, so nothing slow outside the database may happen after it."""
    lock(session, "receipts", org_id)
    session.info[TAKING_TURNS] = True


def taking_turns(session: Session) -> bool:
    return bool(session.info.get(TAKING_TURNS))


def lock(session: Session, *parts: object) -> None:
    """Make requests that share these parts take turns until this transaction ends."""
    name = ":".join(str(part) for part in parts)
    session.execute(
        text("select pg_advisory_xact_lock(hashtextextended(:name, 0))"), {"name": name}
    )


def database_now(session: Session) -> datetime:
    return session.execute(select(func.now())).scalar_one()
