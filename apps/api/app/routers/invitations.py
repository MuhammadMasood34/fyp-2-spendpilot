"""Invitations: a link the owner copies and sends.

The token travels in request bodies, never in a URL, so it stays out of server logs.
"""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response

from app import audit
from app.context import Caller, CallerDep, OwnerDep
from app.db import act_as
from app.domain.invitations import (
    LIFETIME,
    InvitationState,
    hash_token,
    invitation_state,
    new_token,
)
from app.errors import ApiError, not_found
from app.idempotency import IdempotencyHeader, create_once
from app.models import Invitation, Organization
from app.repositories.people import OrganizationRepository
from app.repositories.tenant import database_now, lock
from app.repositories.work import InvitationRepository
from app.routers.people import organization_out
from app.sample_people import refuse_sample_login
from app.schemas import (
    InvitationCreated,
    InvitationIn,
    InvitationOut,
    InvitationPreview,
    InvitationToken,
    OrganizationOut,
    Page,
    Role,
)

router = APIRouter(prefix="/invitations", tags=["invitations"])


def _state(invitation: Invitation, now: datetime) -> InvitationState:
    return invitation_state(
        now=now,
        expires_at=invitation.expires_at,
        accepted_at=invitation.accepted_at,
        revoked_at=invitation.revoked_at,
    )


def _out(invitation: Invitation, now: datetime) -> InvitationOut:
    return InvitationOut(
        id=invitation.id,
        email=invitation.email,
        role=Role(invitation.role),
        state=_state(invitation, now),
        created_at=invitation.created_at,
        expires_at=invitation.expires_at,
    )


@router.get("")
def list_invitations(
    caller: OwnerDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: str | None = None,
) -> Page[InvitationOut]:
    rows, next_cursor = InvitationRepository(caller.session, caller.org_id).page(
        limit=limit, cursor=cursor, newest_first=True
    )
    now = database_now(caller.session)
    return Page(items=[_out(row, now) for row in rows], next_cursor=next_cursor)


@router.post("", status_code=201)
def create_invitation(
    body: InvitationIn,
    caller: OwnerDep,
    response: Response,
    idempotency_key: IdempotencyHeader = None,
) -> InvitationCreated:
    """The link's token is in this response only. A repeat with the same key returns it as null."""

    def create() -> tuple[UUID, InvitationCreated]:
        lock(caller.session, "invitation", caller.org_id, body.email)
        now = database_now(caller.session)
        if OrganizationRepository(caller.session).has_member_with_email(caller.org_id, body.email):
            raise ApiError(409, "already_member", "That person is already a member.", "email")
        invitations = InvitationRepository(caller.session, caller.org_id)
        if invitations.pending_for(body.email, now) is not None:
            raise ApiError(
                409,
                "already_invited",
                "That address already has an open invitation. Revoke it to make a new link.",
                "email",
            )
        token = new_token()
        invitation = invitations.add(
            Invitation(
                email=body.email,
                role=body.role,
                token_hash=hash_token(token),
                expires_at=now + LIFETIME,
                invited_by=caller.user.id,
            )
        )
        audit.record(
            caller.session,
            org_id=caller.org_id,
            actor_id=caller.user.id,
            action="invitation.created",
            entity_id=invitation.id,
            after=audit.snapshot(invitation),
        )
        return caller.org_id, InvitationCreated(**_out(invitation, now).model_dump(), token=token)

    return create_once(
        caller.session,
        response,
        key=idempotency_key,
        endpoint="POST /v1/invitations",
        user_id=caller.user.id,
        org_id=caller.org_id,
        body=body,
        returns=InvitationCreated,
        create=create,
        to_store=lambda result: result.without_token(),
    )


@router.post("/{invitation_id}/revoke")
def revoke_invitation(invitation_id: UUID, caller: OwnerDep) -> InvitationOut:
    invitation = InvitationRepository(caller.session, caller.org_id).get_for_update(invitation_id)
    if invitation is None:
        raise not_found("invitation")
    now = database_now(caller.session)
    if invitation.accepted_at is not None:
        raise ApiError(409, "already_accepted", "This invitation was already accepted.")
    if invitation.revoked_at is None:
        before = audit.snapshot(invitation)
        invitation.revoked_at = now
        caller.session.flush()
        audit.record(
            caller.session,
            org_id=caller.org_id,
            actor_id=caller.user.id,
            action="invitation.revoked",
            entity_id=invitation.id,
            before=before,
            after=audit.snapshot(invitation),
        )
    return _out(invitation, now)


def _open(token: str, caller: Caller) -> tuple[Invitation, Organization, InvitationState]:
    """Find the invitation for a link, check it is for this person, and act in its organization."""
    token_hash = hash_token(token)
    act_as(caller.session, invitation_hash=token_hash)
    invitation = InvitationRepository.by_hash(caller.session, token_hash)
    if invitation is None:
        raise ApiError(404, "invitation_not_found", "This link isn't valid. Ask for a new one.")
    if invitation.email != caller.user.email:
        raise ApiError(
            403,
            "wrong_email",
            "This invitation is for another email address. Sign in with the address it was sent "
            "to.",
        )
    act_as(caller.session, org_id=invitation.org_id)
    # Read it again and hold it, so two clicks cannot both accept it.
    locked = InvitationRepository(caller.session, invitation.org_id).get_for_update(invitation.id)
    organization = OrganizationRepository(caller.session).current(invitation.org_id)
    if locked is None or organization is None:
        raise not_found("invitation")
    return locked, organization, _state(locked, database_now(caller.session))


_ENDED = {
    InvitationState.ACCEPTED: "This invitation was already used.",
    InvitationState.REVOKED: "This invitation was withdrawn. Ask for a new one.",
    InvitationState.EXPIRED: "This invitation has expired. Ask for a new one.",
}


def _refuse_ended(state: InvitationState) -> None:
    if state is not InvitationState.PENDING:
        raise ApiError(410, f"invitation_{state}", _ENDED[state])


@router.post("/preview")
def preview_invitation(body: InvitationToken, caller: CallerDep) -> InvitationPreview:
    invitation, organization, state = _open(body.token, caller)
    _refuse_ended(state)
    return InvitationPreview(organization_name=organization.name, role=Role(invitation.role))


@router.post("/accept")
def accept_invitation(body: InvitationToken, caller: CallerDep) -> OrganizationOut:
    refuse_sample_login(caller.user.email)
    invitation, organization, state = _open(body.token, caller)
    organizations = OrganizationRepository(caller.session)
    existing = organizations.membership(organization.id, caller.user.id)
    if existing is not None:
        # Already inside, for example after a double click. Nothing to grant.
        return organization_out(organization, existing[1])
    _refuse_ended(state)

    before = audit.snapshot(invitation)
    invitation.accepted_at = database_now(caller.session)
    membership = organizations.add_member(organization.id, caller.user.id, invitation.role)
    audit.record(
        caller.session,
        org_id=organization.id,
        actor_id=caller.user.id,
        action="invitation.accepted",
        entity_id=invitation.id,
        before=before,
        after=audit.snapshot(invitation),
    )
    audit.record(
        caller.session,
        org_id=organization.id,
        actor_id=caller.user.id,
        action="membership.created",
        entity_id=membership.id,
        after=audit.snapshot(membership),
    )
    return organization_out(organization, invitation.role)
