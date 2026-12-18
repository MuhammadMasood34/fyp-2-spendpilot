from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query, Response

from app import audit
from app.context import OrgCaller, OwnerDep
from app.domain.color_slots import free_slot
from app.domain.dates import today_in
from app.domain.forecast import month_after
from app.domain.money import Currency, Money, SignedMoney
from app.errors import ApiError, not_found, stale
from app.idempotency import IdempotencyHeader, create_once
from app.models import Project
from app.repositories.splits import ProjectLineRepository
from app.repositories.tenant import database_now, lock
from app.repositories.work import ClientRepository, ProjectRepository
from app.schemas import Page, ProjectEdit, ProjectIn, ProjectOut

router = APIRouter(prefix="/projects", tags=["projects"])


def _out(
    project: Project, currency: Currency, clients: dict[UUID, str], spent: int = 0
) -> ProjectOut:
    def money(amount: int | None) -> Money | None:
        return None if amount is None else Money(amount_minor=amount, currency=currency)

    return ProjectOut(
        id=project.id,
        name=project.name,
        client_id=project.client_id,
        client_name=clients[project.client_id] if project.client_id else None,
        budget=money(project.budget_minor),
        monthly_fee=money(project.monthly_fee_minor),
        headcount=project.headcount,
        billing="included" if project.billing == "included" else "billable",
        color_slot=project.color_slot,
        archived_at=project.archived_at,
        version=project.version,
        spent_this_month=SignedMoney(amount_minor=spent, currency=currency),
    )


def _spent(caller: OrgCaller, ids: list[UUID]) -> dict[UUID, int]:
    first = today_in(caller.timezone, database_now(caller.session)).replace(day=1)
    return ProjectLineRepository(caller.session, caller.org_id).spent(
        ids, first, month_after(first)
    )


def project_out(project: Project, caller: OrgCaller) -> ProjectOut:
    ids = {project.client_id} if project.client_id else set()
    names = ClientRepository(caller.session, caller.org_id).names(ids)
    spent = _spent(caller, [project.id]).get(project.id, 0)
    return _out(project, caller.currency, names, spent)


_one = project_out


def _minor(money: Money | None, caller: OrgCaller, field: str) -> int | None:
    """Project amounts are kept in the organization's own currency."""
    if money is None:
        return None
    if money.currency != caller.currency:
        raise ApiError(
            422, "wrong_currency", f"Use {caller.currency}, your organization's currency.", field
        )
    return money.amount_minor


def _check_client(client_id: UUID | None, caller: OrgCaller) -> None:
    if client_id is None:
        return
    if ClientRepository(caller.session, caller.org_id).get(client_id) is None:
        raise ApiError(422, "unknown_client", "Choose one of your clients.", "client_id")


@router.get("")
def list_projects(
    caller: OwnerDep,
    archived: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: str | None = None,
) -> Page[ProjectOut]:
    place = Project.archived_at.is_not(None) if archived else Project.archived_at.is_(None)
    rows, next_cursor = ProjectRepository(caller.session, caller.org_id).page(
        limit=limit, cursor=cursor, where=[place]
    )
    names = ClientRepository(caller.session, caller.org_id).names(
        {row.client_id for row in rows if row.client_id}
    )
    spent = _spent(caller, [row.id for row in rows])
    return Page(
        items=[_out(row, caller.currency, names, spent.get(row.id, 0)) for row in rows],
        next_cursor=next_cursor,
    )


@router.get("/{project_id}")
def get_project(project_id: UUID, caller: OwnerDep) -> ProjectOut:
    project = ProjectRepository(caller.session, caller.org_id).get(project_id)
    if project is None:
        raise not_found("project")
    return _one(project, caller)


@router.post("", status_code=201)
def create_project(
    body: ProjectIn, caller: OwnerDep, response: Response, idempotency_key: IdempotencyHeader = None
) -> ProjectOut:
    def create() -> tuple[UUID, ProjectOut]:
        lock(caller.session, "project-colors", caller.org_id)
        _check_client(body.client_id, caller)
        projects = ProjectRepository(caller.session, caller.org_id)
        project = projects.add(
            Project(
                name=body.name,
                client_id=body.client_id,
                budget_minor=_minor(body.budget, caller, "budget"),
                monthly_fee_minor=_minor(body.monthly_fee, caller, "monthly_fee"),
                headcount=body.headcount,
                billing=body.billing,
                color_slot=free_slot(projects.colors_in_use()) if body.client_id else None,
                version=1,
            )
        )
        audit.record(
            caller.session,
            org_id=caller.org_id,
            actor_id=caller.user.id,
            action="project.created",
            entity_id=project.id,
            after=audit.snapshot(project),
        )
        return caller.org_id, _one(project, caller)

    return create_once(
        caller.session,
        response,
        key=idempotency_key,
        endpoint="POST /v1/projects",
        user_id=caller.user.id,
        org_id=caller.org_id,
        body=body,
        returns=ProjectOut,
        create=create,
    )


@router.patch("/{project_id}")
def edit_project(project_id: UUID, body: ProjectEdit, caller: OwnerDep) -> ProjectOut:
    lock(caller.session, "project-colors", caller.org_id)
    projects = ProjectRepository(caller.session, caller.org_id)
    project = projects.get_for_update(project_id)
    if project is None:
        raise not_found("project")
    if project.version != body.version:
        raise stale("project")

    changes = _changes(body, project, caller)
    if not changes:
        return _one(project, caller)

    before = audit.snapshot(project)
    for name, value in changes.items():
        setattr(project, name, value)

    # Colors belong to active client projects. Anything else gives its color back.
    if project.client_id is None or project.archived_at is not None:
        project.color_slot = None
    elif project.color_slot is None:
        with caller.session.no_autoflush:
            project.color_slot = free_slot(projects.colors_in_use())

    project.version += 1
    caller.session.flush()
    action = "project.updated"
    if "archived_at" in changes:
        action = "project.archived" if project.archived_at else "project.restored"
    audit.record(
        caller.session,
        org_id=caller.org_id,
        actor_id=caller.user.id,
        action=action,
        entity_id=project.id,
        before=before,
        after=audit.snapshot(project),
    )
    return _one(project, caller)


def _changes(body: ProjectEdit, project: Project, caller: OrgCaller) -> dict[str, Any]:
    """The columns this edit really changes."""
    sent = body.model_fields_set
    wanted: dict[str, Any] = {}
    if "name" in sent:
        if body.name is None:
            raise ApiError(422, "invalid", "This is required.", "name")
        wanted["name"] = body.name
    if "client_id" in sent:
        _check_client(body.client_id, caller)
        wanted["client_id"] = body.client_id
    if "budget" in sent:
        wanted["budget_minor"] = _minor(body.budget, caller, "budget")
    if "monthly_fee" in sent:
        wanted["monthly_fee_minor"] = _minor(body.monthly_fee, caller, "monthly_fee")
    if "headcount" in sent:
        wanted["headcount"] = body.headcount
    if "billing" in sent:
        if body.billing is None:
            raise ApiError(422, "invalid", "Choose billable or included.", "billing")
        wanted["billing"] = body.billing
    if body.archived is not None and body.archived != (project.archived_at is not None):
        wanted["archived_at"] = database_now(caller.session) if body.archived else None
    return {name: value for name, value in wanted.items() if getattr(project, name) != value}
