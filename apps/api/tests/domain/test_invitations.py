from datetime import UTC, datetime, timedelta

import pytest

from app.domain.invitations import (
    LIFETIME,
    InvitationState,
    hash_token,
    invitation_state,
    new_token,
    normalize_email,
)

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)


def state(
    *,
    expires: datetime = NOW + LIFETIME,
    accepted: datetime | None = None,
    revoked: datetime | None = None,
) -> InvitationState:
    return invitation_state(now=NOW, expires_at=expires, accepted_at=accepted, revoked_at=revoked)


def test_a_fresh_invitation_is_pending_for_seven_days() -> None:
    assert timedelta(days=7) == LIFETIME
    assert state() is InvitationState.PENDING
    assert state(expires=NOW + timedelta(seconds=1)) is InvitationState.PENDING


def test_it_expires_at_the_exact_moment() -> None:
    assert state(expires=NOW) is InvitationState.EXPIRED


def test_accepted_and_revoked_win_over_expired() -> None:
    past = NOW - timedelta(days=30)
    assert state(expires=past, accepted=past) is InvitationState.ACCEPTED
    assert state(expires=past, revoked=past) is InvitationState.REVOKED


def test_tokens_are_long_random_and_never_equal_their_hash() -> None:
    tokens = {new_token() for _ in range(200)}
    assert len(tokens) == 200
    for token in tokens:
        assert len(token) >= 43
        assert hash_token(token) != token
        assert hash_token(token) == hash_token(token)
        assert len(hash_token(token)) == 64


@pytest.mark.parametrize("text", ["Sana@Example.com", "  sana@example.com ", "SANA@EXAMPLE.COM"])
def test_email_addresses_compare_without_case(text: str) -> None:
    assert normalize_email(text) == "sana@example.com"
