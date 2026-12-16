"""The audit trail. Call record() in the same transaction as the change it describes."""

from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.models import AuditEvent, Client, Invitation, Membership, Organization, Project
from app.repositories.tenant import TenantRepository

# What each entity's history keeps. Listed by name so nothing sensitive slips in: an invitation's
# token hash is deliberately absent.
_FIELDS: dict[type[object], tuple[str, ...]] = {
    Organization: ("name", "base_currency", "timezone", "plan"),
    Membership: ("user_id", "role"),
    Client: ("name", "default_markup_bp", "version"),
    Project: (
        "name",
        "client_id",
        "budget_minor",
        "monthly_fee_minor",
        "headcount",
        "color_slot",
        "archived_at",
        "version",
    ),
    Invitation: ("email", "role", "expires_at", "accepted_at", "revoked_at"),
}


def snapshot(row: object) -> dict[str, Any]:
    values = {name: getattr(row, name) for name in _FIELDS[type(row)]}
    return {
        name: value if value is None or isinstance(value, int | str) else str(value)
        for name, value in values.items()
    }


class _AuditRepository(TenantRepository[AuditEvent]):
    model = AuditEvent


def record(
    session: Session,
    *,
    org_id: UUID,
    actor_id: UUID | None,
    action: str,
    entity_id: UUID,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> None:
    """action is "entity.verb", for example "project.updated"."""
    _AuditRepository(session, org_id).add(
        AuditEvent(
            actor_id=actor_id,
            action=action,
            entity=action.partition(".")[0],
            entity_id=entity_id,
            before=before,
            after=after,
        )
    )
