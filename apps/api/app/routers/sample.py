"""The sample company: open one to look around, and reset it to start the demo again."""

import logging
import traceback
from datetime import timedelta
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Request, Response
from sqlalchemy.orm import Session

from app import audit, sample
from app.context import CallerDep, OwnerDep
from app.db import act_as
from app.errors import ApiError
from app.models import Organization
from app.paybacks import Paybacks
from app.repositories.people import OrganizationRepository, Person
from app.repositories.tenant import database_now, lock
from app.routers.people import organization_out
from app.sample_people import SignIns, refuse_sample_login
from app.schemas import OrganizationOut, Role
from app.simple_schemas import PaybacksOut
from app.storage import Storage, StorageError

router = APIRouter(prefix="/sample", tags=["sample"])
logger = logging.getLogger("spendpilot.sample")

# Each one copies ten files into storage. Plenty for a demo, too few to fill a bucket.
SAMPLES_PER_HOUR = 6


@router.post("", status_code=201)
def open_sample(
    caller: CallerDep,
    request: Request,
    response: Response,
    later: BackgroundTasks,
    scenario: sample.SampleScenario = sample.SampleScenario.SCHOOL,
) -> OrganizationOut:
    """Your sample company. The first time, it is made, and its receipts are read just after.

    It is kept apart from your own companies and clearly named. Asking twice gives the same one.
    """
    refuse_sample_login(caller.user.email)
    # Two clicks at once make one company: the second waits here, then finds the first.
    lock(caller.session, "sample", caller.user.id)
    existing = OrganizationRepository(caller.session).newest_sample(
        caller.user.id, sample.CATALOG[scenario].name
    )
    if existing is not None:
        response.status_code = 200
        return _out(caller.session, existing)
    return _out(caller.session, _build(caller.session, caller.user, request, later, scenario))


@router.post("/reset", status_code=201)
def reset_sample(caller: OwnerDep, request: Request, later: BackgroundTasks) -> OrganizationOut:
    """Start the sample company again, as it was when it was made.

    Only a sample company, and only its owner. Nothing is deleted: the old copy keeps its data and
    its history, and is no longer listed. The new one takes its place.
    """
    if not caller.is_sample:
        raise ApiError(403, "not_sample", "Only a sample company can be reset. Yours never can.")
    lock(caller.session, "sample", caller.user.id)
    organizations = OrganizationRepository(caller.session)
    current = organizations.current(caller.org_id)
    if current is None:
        raise ApiError(404, "sample_missing", "This sample company couldn't be opened.")
    if organizations.newest_sample(caller.user.id, current.name) != caller.org_id:
        raise ApiError(409, "already_reset", "This sample company was already reset. Reload.")
    scenario = next(
        (key for key, data in sample.CATALOG.items() if data.name == current.name), None
    )
    if scenario is None:
        raise ApiError(409, "sample_unavailable", "This sample doesn't have a reset template.")
    old = caller.org_id
    made = _build(caller.session, caller.user, request, later, scenario)
    act_as(caller.session, user_id=caller.user.id, org_id=old)
    audit.record(
        caller.session,
        org_id=old,
        actor_id=caller.user.id,
        action="sample.reset",
        entity_id=old,
        after={"replaced_by": str(made)},
    )
    return _out(caller.session, made)


@router.post("/reimbursements")
def add_sample_reimbursements(caller: OwnerDep, request: Request) -> PaybacksOut:
    """Add missing reimbursement examples to the current Horizon School sample."""
    if not sample.is_school(caller):
        raise ApiError(403, "not_sample_school", "Open The Horizon School sample to add examples.")
    if not sample.ready(sample.SampleScenario.SCHOOL):
        raise ApiError(503, "sample_unavailable", "The sample receipts aren't available here.")
    storage: Storage = request.app.state.storage
    uploaded_paths: list[str] = []
    try:
        sample.add_school_paybacks(caller, request.app.state.sessions, storage, uploaded_paths)
        return Paybacks(caller).list()
    except Exception as error:
        if uploaded_paths:
            storage.delete(uploaded_paths)
        where = "".join(traceback.format_tb(error.__traceback__))
        logger.warning("Sample reimbursements failed with %s\n%s", type(error).__name__, where)
        raise ApiError(
            503, "sample_setup_failed", "Couldn't add the sample reimbursements. Try again."
        ) from None


def _build(
    session: Session,
    person: Person,
    request: Request,
    later: BackgroundTasks,
    scenario: sample.SampleScenario,
) -> UUID:
    if not sample.ready(scenario):
        raise ApiError(503, "sample_unavailable", "The sample company isn't available here.")
    since = database_now(session) - timedelta(hours=1)
    if OrganizationRepository(session).samples_made_since(person.id, since) >= SAMPLES_PER_HOUR:
        raise ApiError(429, "too_many_samples", "That's a lot of resets. Try again in an hour.")
    storage: Storage = request.app.state.storage
    sign_ins: SignIns | None = getattr(request.app.state, "sign_ins", None)
    logins = sign_ins.ensure() if sign_ins is not None else {}
    school = scenario is sample.SampleScenario.SCHOOL
    uploaded_paths: list[str] | None = [] if school else None
    sessions = request.app.state.sessions
    try:
        made = sample.build(
            session, storage, person, scenario, logins, uploaded_paths=uploaded_paths
        )
        if uploaded_paths is not None:
            sample.complete_school(session, sessions, storage, made, uploaded_paths)
        else:
            later.add_task(sample.read, sessions, storage, made)
    except Exception as error:
        if uploaded_paths:
            storage.delete(uploaded_paths)
        if isinstance(error, StorageError):
            raise ApiError(
                503, "storage_unavailable", "File storage didn't answer. Try again."
            ) from None
        if not school:
            raise
        where = "".join(traceback.format_tb(error.__traceback__))
        logger.warning("School sample setup failed with %s\n%s", type(error).__name__, where)
        raise ApiError(
            503, "sample_setup_failed", "The Horizon School couldn't be set up. Try again."
        ) from None
    return made.org_id


def _out(session: Session, org_id: UUID) -> OrganizationOut:
    organization = session.get(Organization, org_id)
    if organization is None:
        raise ApiError(500, "sample_missing", "The sample company couldn't be opened. Try again.")
    return organization_out(organization, Role.OWNER.value)
