"""The audit trail. Call record() in the same transaction as the change it describes."""

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import insert
from sqlalchemy.orm import Session

from app.models import (
    Account,
    ApprovalRequest,
    AuditEvent,
    Charge,
    Client,
    ClientStatement,
    Department,
    Document,
    FxRate,
    Invitation,
    Match,
    Membership,
    Organization,
    Payback,
    PaymentFlag,
    PaymentProof,
    Project,
    Receipt,
    Rule,
    SplitSet,
    StatementImport,
    Vendor,
)
from app.repositories.tenant import TenantRepository

# What each entity's history keeps. Listed by name so nothing sensitive slips in: an invitation's
# token hash is deliberately absent.
_FIELDS: dict[type[object], tuple[str, ...]] = {
    Organization: ("name", "base_currency", "timezone", "plan"),
    Membership: ("user_id", "role", "department_id"),
    Client: ("name", "default_markup_bp", "version"),
    Project: (
        "name",
        "client_id",
        "budget_minor",
        "monthly_fee_minor",
        "headcount",
        "color_slot",
        "archived_at",
        "billing",
        "version",
    ),
    Invitation: ("email", "role", "expires_at", "accepted_at", "revoked_at"),
    Vendor: ("name", "aliases", "monthly", "version"),
    Document: ("file_name", "status", "project_id", "duplicate_of", "duplicate_reason"),
    Receipt: (
        "document_id",
        "vendor_id",
        "issued_on",
        "currency",
        "total_minor",
        "tax_minor",
        "invoice_number",
        "kind",
        "version",
    ),
    Account: ("name", "kind", "currency", "last4", "version"),
    StatementImport: ("account_id", "file_sha256", "row_count", "new_count"),
    Charge: (
        "account_id",
        "import_id",
        "posted_on",
        "description",
        "amount_minor",
        "currency",
        "vendor_id",
        "base_amount_minor",
        "fx_rate_used",
        "fee_minor",
    ),
    FxRate: ("on", "base", "quote", "rate", "source"),
    Match: (
        "receipt_id",
        "charge_id",
        "matched_minor",
        "score",
        "state",
        "fx_rate_used",
        "fx_rate_date",
        "fx_rate_source",
    ),
    Rule: ("priority", "conditions", "split", "enabled", "version"),
    SplitSet: ("charge_id", "version", "method", "rule_id", "reason", "is_current"),
    ClientStatement: (
        "project_id",
        "period",
        "state",
        "markup_bp",
        "total_minor",
        "number",
        "version",
    ),
    PaymentProof: (
        "document_id",
        "project_id",
        "amount_minor",
        "currency",
        "paid_on",
        "reference",
        "charge_id",
        "chosen_by",
        "statement_id",
    ),
    PaymentFlag: ("key", "rule", "charge_id", "words", "state", "decided_by"),
    Payback: (
        "document_id",
        "requested_by",
        "state",
        "reason",
        "decided_by",
        "charge_id",
        "paid_by",
    ),
    Department: ("name", "version"),
    ApprovalRequest: (
        "title",
        "kind",
        "amount_minor",
        "currency",
        "sent_by",
        "state",
        "to_user_id",
        "to_department_id",
        "decided_by",
        "reason",
        "document_id",
        "statement_id",
        "file_name",
    ),
}


def snapshot(row: object) -> dict[str, Any]:
    values = {name: getattr(row, name) for name in _FIELDS[type(row)]}
    return {name: _plain(value) for name, value in values.items()}


def _plain(value: Any) -> Any:  # noqa: ANN401
    if value is None or isinstance(value, int | str | list | dict):
        return value
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")  # 281.5, whether or not it came from the database
    return str(value)


class _AuditRepository(TenantRepository[AuditEvent]):
    model = AuditEvent


def record_many(
    session: Session,
    *,
    org_id: UUID,
    actor_id: UUID | None,
    action: str,
    changes: Sequence[tuple[UUID, dict[str, Any] | None, dict[str, Any] | None]],
) -> None:
    """The same event for many rows, in one trip. Each change is an id, before and after."""
    if changes:
        session.execute(
            insert(AuditEvent),
            [
                {
                    "org_id": org_id,
                    "actor_id": actor_id,
                    "action": action,
                    "entity": action.partition(".")[0],
                    "entity_id": entity_id,
                    "before": before,
                    "after": after,
                }
                for entity_id, before, after in changes
            ],
        )


def record(
    session: Session,
    *,
    org_id: UUID,
    actor_id: UUID | None,
    action: str,
    entity_id: UUID,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    at: datetime | None = None,
) -> None:
    """action is "entity.verb", for example "project.updated". at is only for sample data, whose
    history happened in the past."""
    _AuditRepository(session, org_id).add(
        AuditEvent(
            **({"created_at": at} if at is not None else {}),
            actor_id=actor_id,
            action=action,
            entity=action.partition(".")[0],
            entity_id=entity_id,
            before=before,
            after=after,
        )
    )
