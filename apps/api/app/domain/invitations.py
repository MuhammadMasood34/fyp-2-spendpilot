"""Rules for invitation links: how tokens are made, and when a link still works."""

import hashlib
import secrets
from datetime import datetime, timedelta
from enum import StrEnum

LIFETIME = timedelta(days=7)


class InvitationState(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    REVOKED = "revoked"
    EXPIRED = "expired"


def new_token() -> str:
    """256 random bits. Shown to the owner once and never stored."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """What the database keeps. A plain hash is enough because the token is random."""
    return hashlib.sha256(token.encode()).hexdigest()


def normalize_email(email: str) -> str:
    return email.strip().lower()


def invitation_state(
    *,
    now: datetime,
    expires_at: datetime,
    accepted_at: datetime | None,
    revoked_at: datetime | None,
) -> InvitationState:
    if accepted_at is not None:
        return InvitationState.ACCEPTED
    if revoked_at is not None:
        return InvitationState.REVOKED
    if now >= expires_at:
        return InvitationState.EXPIRED
    return InvitationState.PENDING
