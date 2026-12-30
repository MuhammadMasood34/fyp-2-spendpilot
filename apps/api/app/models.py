"""Tables as Python classes. The migrations are the source of truth; a test compares the two."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PgUUID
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
    # Set only when a sample company is made. Nothing changes it afterwards.
    is_sample: Mapped[bool] = mapped_column(server_default=text("false"))


class Membership(Tenant, Base):
    __tablename__ = "memberships"
    # Inserts also run on databases that have not added department heads yet.
    __mapper_args__ = {"eager_defaults": False}  # noqa: RUF012
    __table_args__ = (
        UniqueConstraint("org_id", "user_id", name="uq_memberships_org_id_user_id"),
        Index("ix_memberships_user_id", "user_id"),
        Index("ix_memberships_org_id_department_id", "org_id", "department_id"),
        Index(
            "uq_memberships_department_head",
            "org_id",
            "department_id",
            unique=True,
            postgresql_where=text("is_department_head"),
        ),
        CheckConstraint(
            "not is_department_head or department_id is not null",
            name="ck_memberships_head_has_department",
        ),
        ForeignKeyConstraint(
            ["org_id", "department_id"],
            ["departments.org_id", "departments.id"],
            name="fk_memberships_department",
        ),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    role: Mapped[str]
    department_id: Mapped[UUID | None]
    is_department_head: Mapped[bool] = mapped_column(server_default=text("false"), deferred=True)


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
        UniqueConstraint("org_id", "id", name="uq_projects_org_id_id"),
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
    billing: Mapped[str] = mapped_column(server_default=text("'billable'"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class Vendor(Tenant, Base):
    __tablename__ = "vendors"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_vendors_org_id_id"),
        Index("ix_vendors_org_id_created_at", "org_id", "created_at", "id"),
    )

    name: Mapped[str]
    category: Mapped[str | None]
    aliases: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))
    monthly: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class Document(Tenant, Base):
    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_documents_org_id_id"),
        UniqueConstraint("org_id", "sha256", name="uq_documents_org_id_sha256"),
        ForeignKeyConstraint(
            ["org_id", "project_id"],
            ["projects.org_id", "projects.id"],
            name="fk_documents_project",
        ),
        ForeignKeyConstraint(
            ["org_id", "duplicate_of"],
            ["documents.org_id", "documents.id"],
            name="fk_documents_duplicate_of",
        ),
        Index("ix_documents_org_id_created_at", "org_id", "created_at", "id"),
        Index("ix_documents_org_id_uploaded_by", "org_id", "uploaded_by", "created_at"),
    )

    storage_path: Mapped[str]
    sha256: Mapped[str]
    image_hash: Mapped[str | None]
    source: Mapped[str]
    uploaded_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(server_default=text("'uploaded'"))
    file_name: Mapped[str]
    content_type: Mapped[str]
    size_bytes: Mapped[int]
    page_count: Mapped[int]
    project_id: Mapped[UUID | None]
    duplicate_of: Mapped[UUID | None]
    duplicate_reason: Mapped[str | None]
    failure_reason: Mapped[str | None]
    # receipt, or payment: a client's payment proof
    kind: Mapped[str] = mapped_column(server_default=text("'receipt'"))


def _document_link(table: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["org_id", "document_id"], ["documents.org_id", "documents.id"], name=f"fk_{table}_document"
    )


class DocumentEvent(Tenant, Base):
    __tablename__ = "document_events"
    __table_args__ = (
        _document_link("document_events"),
        UniqueConstraint(
            "document_id", "step", "attempt", name="uq_document_events_document_id_step_attempt"
        ),
    )

    document_id: Mapped[UUID]
    step: Mapped[str]
    attempt: Mapped[int]
    message: Mapped[str]
    duration_ms: Mapped[int]


class Extraction(Tenant, Base):
    """One reading of a document, by a model or a person. It never changes once written."""

    __tablename__ = "extractions"
    __table_args__ = (
        _document_link("extractions"),
        UniqueConstraint("document_id", "version", name="uq_extractions_document_id_version"),
        Index("ix_extractions_org_id_created_at", "org_id", "created_at"),
    )

    document_id: Mapped[UUID]
    version: Mapped[int]
    provider: Mapped[str]
    model: Mapped[str]
    prompt_version: Mapped[str]
    fields: Mapped[dict[str, Any]]
    confidence: Mapped[dict[str, Any]]
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]
    cost_micros: Mapped[int] = mapped_column(BigInteger)


class Receipt(Tenant, Base):
    __tablename__ = "receipts"
    __table_args__ = (
        UniqueConstraint("document_id", name="uq_receipts_document_id"),
        UniqueConstraint("org_id", "id", name="uq_receipts_org_id_id"),
        _document_link("receipts"),
        ForeignKeyConstraint(
            ["org_id", "vendor_id"], ["vendors.org_id", "vendors.id"], name="fk_receipts_vendor"
        ),
        Index("ix_receipts_org_id_vendor_id", "org_id", "vendor_id"),
    )

    document_id: Mapped[UUID]
    vendor_id: Mapped[UUID | None]
    issued_on: Mapped[date | None]
    currency: Mapped[str] = mapped_column(CHAR(3))
    total_minor: Mapped[int | None] = mapped_column(BigInteger)
    tax_minor: Mapped[int] = mapped_column(BigInteger)
    invoice_number: Mapped[str | None]
    kind: Mapped[str]
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class ReceiptLine(Tenant, Base):
    """created_at also keeps the lines in the order they are printed."""

    __tablename__ = "receipt_lines"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "receipt_id"],
            ["receipts.org_id", "receipts.id"],
            name="fk_receipt_lines_receipt",
        ),
        ForeignKeyConstraint(
            ["org_id", "suggested_project_id"],
            ["projects.org_id", "projects.id"],
            name="fk_receipt_lines_suggested_project",
        ),
        Index("ix_receipt_lines_receipt_id", "receipt_id", "created_at"),
    )

    receipt_id: Mapped[UUID]
    text: Mapped[str]
    amount_minor: Mapped[int | None] = mapped_column(BigInteger)
    suggested_project_id: Mapped[UUID | None]


class Account(Tenant, Base):
    """kind is bank or cash, and never changes. There is one cash account per currency."""

    __tablename__ = "accounts"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_accounts_org_id_id"),
        Index(
            "uq_accounts_org_id_currency_cash",
            "org_id",
            "currency",
            unique=True,
            postgresql_where=text("kind = 'cash'"),
        ),
    )

    name: Mapped[str]
    kind: Mapped[str] = mapped_column(server_default=text("'bank'"))
    currency: Mapped[str] = mapped_column(CHAR(3))
    last4: Mapped[str | None] = mapped_column(CHAR(4))
    holder_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


def _account_link(table: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["org_id", "account_id"], ["accounts.org_id", "accounts.id"], name=f"fk_{table}_account"
    )


class StatementImport(Tenant, Base):
    """One import that added something. mapping also answers for the account's next file."""

    __tablename__ = "statement_imports"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_statement_imports_org_id_id"),
        _account_link("statement_imports"),
        Index("ix_statement_imports_account_id", "account_id", "created_at"),
    )

    account_id: Mapped[UUID]
    file_sha256: Mapped[str]
    mapping: Mapped[dict[str, Any]]
    row_count: Mapped[int]
    new_count: Mapped[int]


class Charge(Tenant, Base):
    """Money the bank took, or gave back when negative. base_amount_minor is what it is booked at
    in the organization's currency. It is empty, never zero, until there is an exchange rate."""

    __tablename__ = "charges"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_charges_org_id_id"),
        UniqueConstraint("account_id", "fingerprint", name="uq_charges_account_id_fingerprint"),
        _account_link("charges"),
        ForeignKeyConstraint(
            ["org_id", "import_id"],
            ["statement_imports.org_id", "statement_imports.id"],
            name="fk_charges_import",
        ),
        ForeignKeyConstraint(
            ["org_id", "vendor_id"], ["vendors.org_id", "vendors.id"], name="fk_charges_vendor"
        ),
        Index("ix_charges_org_id_posted_on", "org_id", "posted_on", "id"),
    )

    account_id: Mapped[UUID]
    import_id: Mapped[UUID | None]  # Empty only on a cash account
    vendor_id: Mapped[UUID | None]
    posted_on: Mapped[date]
    description: Mapped[str]
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(CHAR(3))
    base_amount_minor: Mapped[int | None] = mapped_column(BigInteger)
    fx_rate_used: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))
    fee_minor: Mapped[int | None] = mapped_column(BigInteger)
    category: Mapped[str | None]
    fingerprint: Mapped[str]


class FxRate(Tenant, Base):
    """1 `base` is worth `rate` `quote`. A correction is a new row, and the newest one counts."""

    __tablename__ = "fx_rates"
    __table_args__ = (Index("ix_fx_rates_org_id_date", "org_id", "date"),)

    on: Mapped[date] = mapped_column("date")
    base: Mapped[str] = mapped_column("from", CHAR(3))
    quote: Mapped[str] = mapped_column("to", CHAR(3))
    rate: Mapped[Decimal] = mapped_column(Numeric(18, 8))
    source: Mapped[str]


class Match(Tenant, Base):
    """One pair of receipt and charge, with the rate it was worked out with."""

    __tablename__ = "matches"
    __table_args__ = (
        UniqueConstraint("receipt_id", "charge_id", name="uq_matches_receipt_id_charge_id"),
        ForeignKeyConstraint(
            ["org_id", "receipt_id"],
            ["receipts.org_id", "receipts.id"],
            name="fk_matches_receipt",
        ),
        ForeignKeyConstraint(
            ["org_id", "charge_id"], ["charges.org_id", "charges.id"], name="fk_matches_charge"
        ),
        Index("ix_matches_charge_id", "charge_id"),
        Index("ix_matches_org_id_state", "org_id", "state"),
    )

    receipt_id: Mapped[UUID]
    charge_id: Mapped[UUID]
    matched_minor: Mapped[int] = mapped_column(BigInteger)
    score: Mapped[Decimal] = mapped_column(Numeric(5, 4))
    reasons: Mapped[dict[str, Any]]
    state: Mapped[str]
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    fx_rate_used: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))
    fx_rate_date: Mapped[date | None]
    fx_rate_source: Mapped[str | None]


class Rule(Tenant, Base):
    """When a charge's vendor is conditions["vendor_id"], suggest split. A person still approves."""

    __tablename__ = "rules"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_rules_org_id_id"),
        Index("ix_rules_org_id_priority", "org_id", "priority", "created_at"),
    )

    priority: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    conditions: Mapped[dict[str, Any]]
    split: Mapped[dict[str, Any]]
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class SplitSet(Tenant, Base):
    """One version of how a charge is shared. Its lines never change; only is_current does."""

    __tablename__ = "split_sets"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_split_sets_org_id_id"),
        UniqueConstraint("charge_id", "version", name="uq_split_sets_charge_id_version"),
        ForeignKeyConstraint(
            ["org_id", "charge_id"], ["charges.org_id", "charges.id"], name="fk_split_sets_charge"
        ),
        ForeignKeyConstraint(
            ["org_id", "rule_id"], ["rules.org_id", "rules.id"], name="fk_split_sets_rule"
        ),
        Index(
            "uq_split_sets_charge_id_current",
            "charge_id",
            unique=True,
            postgresql_where=text("is_current"),
        ),
        Index("ix_split_sets_org_id_charge_id", "org_id", "charge_id"),
    )

    charge_id: Mapped[UUID]
    version: Mapped[int]
    method: Mapped[str]
    rule_id: Mapped[UUID | None]
    reason: Mapped[str]
    is_current: Mapped[bool] = mapped_column(Boolean)


class SplitLine(Tenant, Base):
    """billing is billable, included or internal. Only billable lines go to a client."""

    __tablename__ = "split_lines"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_split_lines_org_id_id"),
        ForeignKeyConstraint(
            ["org_id", "split_set_id"],
            ["split_sets.org_id", "split_sets.id"],
            name="fk_split_lines_split_set",
        ),
        ForeignKeyConstraint(
            ["org_id", "project_id"],
            ["projects.org_id", "projects.id"],
            name="fk_split_lines_project",
        ),
        Index("ix_split_lines_split_set_id", "split_set_id"),
        Index("ix_split_lines_org_id_project_id", "org_id", "project_id"),
    )

    split_set_id: Mapped[UUID]
    project_id: Mapped[UUID]
    share_bp: Mapped[int]
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    billing: Mapped[str]


class ClientStatement(Tenant, Base):
    """A draft has no lines of its own: they are worked out when it is shown. Issuing saves them,
    with the total. period is the first day of the month."""

    __tablename__ = "client_statements"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_client_statements_org_id_id"),
        ForeignKeyConstraint(
            ["org_id", "project_id"],
            ["projects.org_id", "projects.id"],
            name="fk_client_statements_project",
        ),
        Index("ix_client_statements_org_id_project_id", "org_id", "project_id", "period"),
        Index(
            "uq_client_statements_org_id_number",
            "org_id",
            "number",
            unique=True,
            postgresql_where=text("number is not null"),
        ),
    )

    project_id: Mapped[UUID]
    period: Mapped[date]
    # An invoice's number, unique in the company. Set when it is made from the client bill.
    number: Mapped[int | None]
    state: Mapped[str] = mapped_column(server_default=text("'draft'"))
    markup_bp: Mapped[int]
    total_minor: Mapped[int | None] = mapped_column(BigInteger)
    share_token_hash: Mapped[str | None]
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class ClientStatementLine(Tenant, Base):
    __tablename__ = "client_statement_lines"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "statement_id"],
            ["client_statements.org_id", "client_statements.id"],
            name="fk_client_statement_lines_statement",
        ),
        ForeignKeyConstraint(
            ["org_id", "split_line_id"],
            ["split_lines.org_id", "split_lines.id"],
            name="fk_client_statement_lines_split_line",
        ),
        Index("ix_client_statement_lines_statement_id", "statement_id"),
        Index("ix_client_statement_lines_split_line_id", "split_line_id"),
    )

    statement_id: Mapped[UUID]
    split_line_id: Mapped[UUID]


class PaymentProof(Tenant, Base):
    """A client's payment proof. charge_id is the bank's money-in row that shows it arrived:
    only that makes it count, and one row settles one payment."""

    __tablename__ = "payment_proofs"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_payment_proofs_org_id_id"),
        UniqueConstraint("document_id", name="uq_payment_proofs_document_id"),
        _document_link("payment_proofs"),
        ForeignKeyConstraint(
            ["org_id", "project_id"],
            ["projects.org_id", "projects.id"],
            name="fk_payment_proofs_project",
        ),
        ForeignKeyConstraint(
            ["org_id", "charge_id"],
            ["charges.org_id", "charges.id"],
            name="fk_payment_proofs_charge",
        ),
        Index(
            "uq_payment_proofs_org_id_charge_id",
            "org_id",
            "charge_id",
            unique=True,
            postgresql_where=text("charge_id is not null"),
        ),
        Index("ix_payment_proofs_org_id_created_at", "org_id", "created_at"),
        ForeignKeyConstraint(
            ["org_id", "statement_id"],
            ["client_statements.org_id", "client_statements.id"],
            name="fk_payment_proofs_statement",
        ),
        Index("ix_payment_proofs_org_id_statement_id", "org_id", "statement_id"),
    )

    document_id: Mapped[UUID]
    project_id: Mapped[UUID]
    amount_minor: Mapped[int | None] = mapped_column(BigInteger)
    currency: Mapped[str | None] = mapped_column(CHAR(3))
    paid_on: Mapped[date | None]
    reference: Mapped[str | None]
    sender: Mapped[str | None]
    receiver: Mapped[str | None]
    charge_id: Mapped[UUID | None]
    chosen_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    # The invoice this payment is for, if a person linked one.
    statement_id: Mapped[UUID | None]


class FileCheck(Tenant, Base):
    """The receipt check's facts about one file, its AI look, and who said "I checked it"."""

    __tablename__ = "file_checks"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_file_checks_org_id_id"),
        UniqueConstraint("document_id", name="uq_file_checks_document_id"),
        _document_link("file_checks"),
    )

    document_id: Mapped[UUID]
    facts: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'"))
    look: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    checked_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    checked_at: Mapped[datetime | None]
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class PaymentFlag(Tenant, Base):
    """A bank payment going out that the payment check asks a person to look at. key stays the same
    when the check runs again. state: open, fine ("This is fine") or not_ours ("Not ours")."""

    __tablename__ = "payment_flags"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_payment_flags_org_id_id"),
        UniqueConstraint("org_id", "key", name="uq_payment_flags_org_id_key"),
        ForeignKeyConstraint(
            ["org_id", "charge_id"],
            ["charges.org_id", "charges.id"],
            name="fk_payment_flags_charge",
        ),
        Index("ix_payment_flags_org_id_charge_id", "org_id", "charge_id"),
    )

    key: Mapped[str]
    rule: Mapped[str]
    charge_id: Mapped[UUID]
    charge_ids: Mapped[list[UUID]] = mapped_column(
        ARRAY(PgUUID(as_uuid=True)), server_default=text("'{}'")
    )
    words: Mapped[str]
    state: Mapped[str] = mapped_column(server_default=text("'open'"))
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None]
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class Payback(Tenant, Base):
    """A receipt someone paid with their own money. state: asked, approved, declined or
    paid_back. charge_id is the bank transfer that paid the person back: never a cost itself."""

    __tablename__ = "paybacks"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_paybacks_org_id_id"),
        UniqueConstraint("document_id", name="uq_paybacks_document_id"),
        _document_link("paybacks"),
        ForeignKeyConstraint(
            ["org_id", "charge_id"], ["charges.org_id", "charges.id"], name="fk_paybacks_charge"
        ),
        Index(
            "uq_paybacks_org_id_charge_id",
            "org_id",
            "charge_id",
            unique=True,
            postgresql_where=text("charge_id is not null"),
        ),
        Index("ix_paybacks_org_id_created_at", "org_id", "created_at"),
    )

    document_id: Mapped[UUID]
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    state: Mapped[str] = mapped_column(server_default=text("'asked'"))
    reason: Mapped[str | None]
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None]
    charge_id: Mapped[UUID | None]
    paid_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    paid_at: Mapped[datetime | None]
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


class FindingDismissal(Tenant, Base):
    """A Money Finder finding a person put aside. Deleted when they bring it back."""

    __tablename__ = "finding_dismissals"
    __table_args__ = (UniqueConstraint("org_id", "key", name="uq_finding_dismissals_org_id_key"),)

    key: Mapped[str]
    dismissed_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))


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


class Department(Tenant, Base):
    """A group of people in a company, such as HR or Finance. Each person is in at most one."""

    __tablename__ = "departments"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_departments_org_id_id"),
        Index("uq_departments_org_id_name", "org_id", text("lower(name)"), unique=True),
    )

    name: Mapped[str]
    version: Mapped[int] = mapped_column(server_default=text("1"))


def _department_link(table: str, column: str, name: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["org_id", column], ["departments.org_id", "departments.id"], name=f"fk_{table}_{name}"
    )


class ApprovalRequest(Tenant, Base):
    """A decision that moves between people and departments. state: waiting, approved or
    rejected. While waiting it is held by one person or one department. It never touches a cost:
    a linked receipt or invoice is only a reference."""

    __tablename__ = "approval_requests"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_approval_requests_org_id_id"),
        _document_link("approval_requests"),
        ForeignKeyConstraint(
            ["org_id", "statement_id"],
            ["client_statements.org_id", "client_statements.id"],
            name="fk_approval_requests_statement",
        ),
        _department_link("approval_requests", "to_department_id", "department"),
        Index("ix_approval_requests_org_id_created_at", "org_id", "created_at"),
        Index("ix_approval_requests_org_id_sent_by", "org_id", "sent_by"),
        Index("ix_approval_requests_org_id_to_user_id", "org_id", "to_user_id"),
        Index("ix_approval_requests_org_id_to_department_id", "org_id", "to_department_id"),
    )

    title: Mapped[str]
    kind: Mapped[str]
    amount_minor: Mapped[int | None] = mapped_column(BigInteger)
    currency: Mapped[str | None]
    note: Mapped[str | None]
    file_path: Mapped[str | None]
    file_name: Mapped[str | None]
    content_type: Mapped[str | None]
    document_id: Mapped[UUID | None]
    statement_id: Mapped[UUID | None]
    sent_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    state: Mapped[str] = mapped_column(server_default=text("'waiting'"))
    to_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    to_department_id: Mapped[UUID | None]
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None]
    reason: Mapped[str | None]
    version: Mapped[int] = mapped_column(server_default=text("1"))


class ApprovalStep(Tenant, Base):
    """One step of a request's timeline: who did what, to whom, with what note. Never changed."""

    __tablename__ = "approval_steps"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "request_id"],
            ["approval_requests.org_id", "approval_requests.id"],
            name="fk_approval_steps_request",
        ),
        _department_link("approval_steps", "actor_department_id", "actor_department"),
        _department_link("approval_steps", "to_department_id", "department"),
        Index("ix_approval_steps_org_id_request_id", "org_id", "request_id", "created_at"),
        Index("ix_approval_steps_org_id_to_department_id", "org_id", "to_department_id"),
        Index("ix_approval_steps_org_id_to_user_id", "org_id", "to_user_id"),
    )

    request_id: Mapped[UUID]
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    actor_department_id: Mapped[UUID | None]
    action: Mapped[str]
    to_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    to_department_id: Mapped[UUID | None]
    note: Mapped[str | None]
