"""Base for every repository whose rows belong to one organization.

This is the first lock: a repository cannot be made without an org_id, and every query it builds
filters on it. Row-level security is the second lock.
"""

import base64
import binascii
from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Select, func, select, text, tuple_
from sqlalchemy.orm import Session

from app.errors import ApiError
from app.models import (
    AuditEvent,
    Client,
    Document,
    DocumentEvent,
    Extraction,
    IdempotencyKey,
    Invitation,
    Project,
    Receipt,
    ReceiptLine,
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
)


def encode_cursor(row: TenantModel) -> str:
    raw = f"{row.created_at.isoformat()}|{row.id}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        when, _, row_id = base64.urlsafe_b64decode(cursor.encode()).decode().partition("|")
        moment = datetime.fromisoformat(when)
        if moment.tzinfo is None:
            raise ValueError
        return moment, UUID(row_id)
    except (binascii.Error, ValueError):
        raise ApiError(
            422, "invalid", "That page link isn't valid. Start from the first page.", "cursor"
        ) from None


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


def lock(session: Session, *parts: object) -> None:
    """Make requests that share these parts take turns until this transaction ends."""
    name = ":".join(str(part) for part in parts)
    session.execute(
        text("select pg_advisory_xact_lock(hashtextextended(:name, 0))"), {"name": name}
    )


def database_now(session: Session) -> datetime:
    return session.execute(select(func.now())).scalar_one()
