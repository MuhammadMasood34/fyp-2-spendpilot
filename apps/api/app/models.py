"""Tables as Python classes. The migrations are the source of truth; a test compares the two."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CHAR,
    BigInteger,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    type_annotation_map = {  # noqa: RUF012
        str: Text,
        datetime: DateTime(timezone=True),
        dict[str, Any]: JSONB(none_as_null=True),
    }

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Tenant:
    """Mixin for every table that belongs to one organization."""

    org_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"))


class User(Base):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("auth_id", name="uq_users_auth_id"),)

    auth_id: Mapped[UUID]
    name: Mapped[str]
    email: Mapped[str]


class Organization(Base):
    __tablename__ = "organizations"

    name: Mapped[str]
    base_currency: Mapped[str] = mapped_column(CHAR(3))
    timezone: Mapped[str]
    plan: Mapped[str] = mapped_column(server_default=text("'free'"))


class Membership(Tenant, Base):
    __tablename__ = "memberships"
    __table_args__ = (
        UniqueConstraint("org_id", "user_id", name="uq_memberships_org_id_user_id"),
        Index("ix_memberships_user_id", "user_id"),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    role: Mapped[str]


class Invitation(Tenant, Base):
    __tablename__ = "invitations"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_invitations_token_hash"),
        Index("ix_invitations_org_id_created_at", "org_id", "created_at", "id"),
    )

    email: Mapped[str]
    role: Mapped[str]
    token_hash: Mapped[str]
    expires_at: Mapped[datetime]
    accepted_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]
    invited_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))


class Client(Tenant, Base):
    __tablename__ = "clients"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_clients_org_id_id"),
        Index("ix_clients_org_id_created_at", "org_id", "created_at", "id"),
    )

    name: Mapped[str]
    default_markup_bp: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class Project(Tenant, Base):
    __tablename__ = "projects"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "client_id"], ["clients.org_id", "clients.id"], name="fk_projects_client"
        ),
        Index("ix_projects_org_id_created_at", "org_id", "created_at", "id"),
        Index(
            "uq_projects_org_id_color_slot",
            "org_id",
            "color_slot",
            unique=True,
            postgresql_where=text("color_slot is not null"),
        ),
    )

    client_id: Mapped[UUID | None]
    name: Mapped[str]
    budget_minor: Mapped[int | None] = mapped_column(BigInteger)
    monthly_fee_minor: Mapped[int | None] = mapped_column(BigInteger)
    headcount: Mapped[int | None]
    color_slot: Mapped[int | None]
    archived_at: Mapped[datetime | None]
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class AuditEvent(Tenant, Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        Index("ix_audit_events_org_id_entity", "org_id", "entity", "entity_id", "created_at"),
    )

    actor_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str]
    entity: Mapped[str]
    entity_id: Mapped[UUID]
    before: Mapped[dict[str, Any] | None]
    after: Mapped[dict[str, Any] | None]


class IdempotencyKey(Tenant, Base):
    __tablename__ = "idempotency_keys"
    __table_args__ = (
        UniqueConstraint("org_id", "user_id", "key", name="uq_idempotency_keys_org_id_user_id_key"),
        Index("ix_idempotency_keys_user_id_key", "user_id", "key"),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    key: Mapped[str]
    endpoint: Mapped[str]
    request_hash: Mapped[str]
    status_code: Mapped[int]
    response: Mapped[dict[str, Any]]
    expires_at: Mapped[datetime]
