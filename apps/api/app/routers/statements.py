"""A project's costs by month, its forecast, and the client statements made from them. Owners only.

A statement starts as a draft whose lines follow the splits. Issuing it saves its lines and locks
them: their splits can't change until it is voided. Voiding keeps it in the history.
"""

from collections import defaultdict
from datetime import date
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Query, Response

from app import audit
from app.context import OrgCaller, OwnerDep
from app.domain.dates import today_in
from app.domain.forecast import (
    Cost,
    forecast,
    month_after,
    month_before,
    passes_budget_on,
    subscriptions,
)
from app.domain.money import SignedMoney
from app.domain.statements import csv_text, markup_of, plain_amount
from app.errors import ApiError, not_found, stale
from app.models import ClientStatement, Project
from app.repositories.bank import ChargeRepository
from app.repositories.people import OrganizationRepository
from app.repositories.splits import (
    DRAFT,
    ISSUED,
    VOIDED,
    ProjectLine,
    ProjectLineRepository,
    RuleRepository,
    StatementRepository,
)
from app.repositories.tenant import database_now, take_turns
from app.repositories.work import ClientRepository, ProjectRepository
from app.routers.projects import project_out
from app.schemas import (
    Billing,
    ChargeStatus,
    ForecastOut,
    ForecastSubscription,
    ProjectCharge,
    ProjectSummary,
    StatementBrief,
    StatementEdit,
    StatementIn,
    StatementLineOut,
    StatementOut,
    StatementState,
)

router = APIRouter(tags=["statements"])

MonthQuery = Annotated[date | None, Query(description="Any day in the month. This month if empty")]


def this_month(caller: OrgCaller) -> date:
    return today_in(caller.timezone, database_now(caller.session)).replace(day=1)


# A project's month


@router.get("/projects/{project_id}/summary")
def project_summary(project_id: UUID, caller: OwnerDep, month: MonthQuery = None) -> ProjectSummary:
    project = _project(caller, project_id)
    first = (month or this_month(caller)).replace(day=1)
    after = month_after(first)
    lines = ProjectLineRepository(caller.session, caller.org_id).of_project(
        project.id, first, after
    )
    spent = sum(item.line.amount_minor for item in lines)
    today = today_in(caller.timezone, database_now(caller.session))
    predicted = _forecast(caller, project, first, lines, today)
    fee = project.monthly_fee_minor
    return ProjectSummary(
        project=project_out(project, caller),
        month=first,
        spent=_money(spent, caller),
        charges=[_charge(item, caller) for item in lines],
        forecast=predicted,
        months=ChargeRepository(caller.session, caller.org_id).months(),
        profit=_money(fee - spent, caller) if fee else None,
        forecast_profit=(
            _money(fee - predicted.total.amount_minor, caller) if fee and predicted else None
        ),
        budget_passes_on=(
            passes_budget_on(
                spent, predicted.total.amount_minor, project.budget_minor, today, first
            )
            if predicted
            else None
        ),
    )


def _charge(item: ProjectLine, caller: OrgCaller) -> ProjectCharge:
    return ProjectCharge(
        charge_id=item.charge.id,
        posted_on=item.charge.posted_on,
        vendor_name=item.vendor_name,
        description=item.charge.description,
        share_bp=item.line.share_bp,
        amount=_money(item.line.amount_minor, caller),
        billing=Billing(item.line.billing),
        status=ChargeStatus.MATCHED,
        paid_in_cash=item.is_cash,
    )


def _forecast(
    caller: OrgCaller, project: Project, first: date, lines: list[ProjectLine], today: date
) -> ForecastOut | None:
    repository = ProjectLineRepository(caller.session, caller.org_id)
    before = month_before(first)
    history = repository.charges_by_vendor(month_before(before), first)
    vendors = {
        vendor.id: vendor for vendor in RuleRepository(caller.session, caller.org_id).vendors()
    }
    marked = {vendor_id for vendor_id, vendor in vendors.items() if vendor.monthly}
    regular = subscriptions(history, first, marked)
    expected: dict[UUID, int] = defaultdict(int)
    for item in repository.of_project(project.id, before, first):
        if item.charge.vendor_id in regular:
            expected[item.charge.vendor_id] += item.line.amount_minor
    costs = [
        Cost(item.charge.vendor_id, item.charge.posted_on, item.line.amount_minor) for item in lines
    ]
    found = forecast(costs, first, today, regular, expected)
    if found is None:
        return None
    return ForecastOut(
        total=_money(found.total_minor, caller),
        subscriptions=[
            ForecastSubscription(
                vendor_name=vendors[item.vendor_id].name
                if item.vendor_id in vendors
                else "A vendor",
                amount=_money(item.amount_minor, caller),
                charged=item.charged,
            )
            for item in found.subscriptions
        ],
        rest_so_far=_money(found.rest_so_far_minor, caller),
        days_passed=found.days_passed,
        days_left=found.days_left,
        rest_later=_money(found.rest_later_minor, caller),
    )


# Client statements


@router.get("/projects/{project_id}/statements")
def list_statements(project_id: UUID, caller: OwnerDep) -> list[StatementBrief]:
    project = _project(caller, project_id)
    statements = StatementRepository(caller.session, caller.org_id).of_project(project.id)
    return [_brief(statement, caller) for statement in statements]


@router.post("/projects/{project_id}/statements", status_code=201)
def create_statement(
    project_id: UUID, body: StatementIn, caller: OwnerDep, response: Response
) -> StatementOut:
    """A draft for the month. If there already is one, that draft.

    None is made when nothing is left to bill, as after the month's statement was issued: an empty
    draft would only sit in the history.
    """
    _take_turns(caller)
    project = _project(caller, project_id)
    if project.client_id is None:
        raise ApiError(422, "internal_project", "An internal project has no client to bill.")
    statements = StatementRepository(caller.session, caller.org_id)
    period = body.period.replace(day=1)
    found = statements.draft_for(project.id, period)
    if found is not None:
        response.status_code = 200
        return _statement_out(caller, found)
    client = ClientRepository(caller.session, caller.org_id).get(project.client_id)
    assert client is not None  # noqa: S101 - a foreign key holds it
    unsaved = ClientStatement(id=uuid4(), project_id=project.id, period=period, state=DRAFT)
    if not _draft_lines(caller, unsaved):
        raise ApiError(
            409,
            "nothing_to_bill",
            f"Nothing is left to bill for {period:%B %Y}: no billable costs are on {project.name} "
            "that aren't already on an issued statement.",
        )
    made = statements.add(
        ClientStatement(
            project_id=project.id,
            period=period,
            state=DRAFT,
            markup_bp=client.default_markup_bp,
            version=1,
        )
    )
    _record(caller, "statement.drafted", made, None)
    return _statement_out(caller, made)


@router.get("/statements/{statement_id}")
def get_statement(statement_id: UUID, caller: OwnerDep) -> StatementOut:
    return _statement_out(caller, _statement(caller, statement_id))


@router.patch("/statements/{statement_id}")
def edit_statement(statement_id: UUID, body: StatementEdit, caller: OwnerDep) -> StatementOut:
    _take_turns(caller)
    statement = _statement(caller, statement_id, for_update=True, version=body.version)
    if statement.state != DRAFT:
        raise ApiError(409, "not_draft", "Only a draft can change. Void this one first.")
    if statement.markup_bp != body.markup_bp:
        before = audit.snapshot(statement)
        statement.markup_bp = body.markup_bp
        statement.version += 1
        caller.session.flush()
        _record(caller, "statement.updated", statement, before)
    return _statement_out(caller, statement)


@router.post("/statements/{statement_id}/issue")
def issue_statement(statement_id: UUID, body: StatementEdit, caller: OwnerDep) -> StatementOut:
    """Lock its lines. markup_bp is what was on screen, so the total is what the owner saw."""
    _take_turns(caller)
    statement = _statement(caller, statement_id, for_update=True, version=body.version)
    if statement.state != DRAFT:
        raise ApiError(409, "not_draft", "This statement is already issued or voided.")
    if statement.markup_bp != body.markup_bp:
        raise stale("statement")
    lines = _draft_lines(caller, statement)
    if not lines:
        raise ApiError(409, "empty", "There are no billable costs in this month to put on it.")
    before = audit.snapshot(statement)
    costs = sum(item.line.amount_minor for item in lines)
    statements = StatementRepository(caller.session, caller.org_id)
    statements.add_lines(statement.id, [item.line.id for item in lines])
    statement.state = ISSUED
    statement.total_minor = costs + markup_of(costs, statement.markup_bp)
    statement.version += 1
    caller.session.flush()
    _record(caller, "statement.issued", statement, before)
    return _statement_out(caller, statement)


@router.post("/statements/{statement_id}/void")
def void_statement(statement_id: UUID, body: StatementEdit, caller: OwnerDep) -> StatementOut:
    """Frees its lines. It stays in the history, voided."""
    _take_turns(caller)
    statement = _statement(caller, statement_id, for_update=True, version=body.version)
    if statement.state != ISSUED:
        raise ApiError(409, "not_issued", "Only an issued statement can be voided.")
    before = audit.snapshot(statement)
    statement.state = VOIDED
    statement.version += 1
    caller.session.flush()
    _record(caller, "statement.voided", statement, before)
    return _statement_out(caller, statement)


@router.get(
    "/statements/{statement_id}/csv",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}}},
)
def statement_csv(statement_id: UUID, caller: OwnerDep) -> Response:
    """The statement as a spreadsheet. A cell can never run as a formula."""
    out = _statement_out(caller, _statement(caller, statement_id))
    rows = [["Item", "Date", "Share", "Amount", "Currency"]]
    for line in out.lines:
        rows.append(
            [
                line.item,
                line.posted_on.isoformat(),
                _percent(line.share_bp),
                _decimal(line.amount),
                line.amount.currency,
            ]
        )
    rows.append(["Costs", "", "", _decimal(out.costs), out.costs.currency])
    rows.append(
        [f"Handling {_percent(out.markup_bp)}", "", "", _decimal(out.markup), out.markup.currency]
    )
    rows.append(["To invoice", "", "", _decimal(out.to_invoice), out.to_invoice.currency])
    name = f"{out.project_name} {out.period:%Y-%m}.csv".replace('"', "")
    return Response(
        content=csv_text(rows),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


# Helpers


def _take_turns(caller: OrgCaller) -> None:
    """Statements and splits wait for each other, so a line is never on two at once."""
    take_turns(caller.session, caller.org_id)


def _project(caller: OrgCaller, project_id: UUID) -> Project:
    project = ProjectRepository(caller.session, caller.org_id).get(project_id)
    if project is None:
        raise not_found("project")
    return project


def _statement(
    caller: OrgCaller, statement_id: UUID, *, for_update: bool = False, version: int | None = None
) -> ClientStatement:
    statements = StatementRepository(caller.session, caller.org_id)
    found = statements.get_for_update(statement_id) if for_update else statements.get(statement_id)
    if found is None:
        raise not_found("statement")
    if version is not None and found.version != version:
        raise stale("statement")
    return found


def _draft_lines(caller: OrgCaller, statement: ClientStatement) -> list[ProjectLine]:
    """Billable lines of the month that no other issued statement holds, oldest first."""
    lines = ProjectLineRepository(caller.session, caller.org_id).of_project(
        statement.project_id, statement.period, month_after(statement.period)
    )
    taken = StatementRepository(caller.session, caller.org_id).taken_line_ids(statement.id)
    found = [
        item
        for item in lines
        if item.line.billing == Billing.BILLABLE and item.line.id not in taken
    ]
    return sorted(found, key=lambda item: (item.charge.posted_on, item.charge.id))


def _lines_of(caller: OrgCaller, statement: ClientStatement) -> list[ProjectLine]:
    if statement.state == DRAFT:
        return _draft_lines(caller, statement)
    ids = StatementRepository(caller.session, caller.org_id).line_ids(statement.id)
    return ProjectLineRepository(caller.session, caller.org_id).by_ids(ids)


def _statement_out(caller: OrgCaller, statement: ClientStatement) -> StatementOut:
    project = _project(caller, statement.project_id)
    client = (
        ClientRepository(caller.session, caller.org_id).get(project.client_id)
        if project.client_id
        else None
    )
    organization = OrganizationRepository(caller.session).current(caller.org_id)
    lines = _lines_of(caller, statement)
    costs = sum(item.line.amount_minor for item in lines)
    markup = markup_of(costs, statement.markup_bp)
    return StatementOut(
        **_brief(statement, caller).model_dump(),
        project_id=project.id,
        project_name=project.name,
        client_name=client.name if client else None,
        organization_name=organization.name if organization else "",
        markup_bp=statement.markup_bp,
        lines=[
            StatementLineOut(
                split_line_id=item.line.id,
                charge_id=item.charge.id,
                posted_on=item.charge.posted_on,
                item=item.vendor_name or item.charge.description,
                share_bp=item.line.share_bp,
                amount=_money(item.line.amount_minor, caller),
            )
            for item in lines
        ],
        costs=_money(costs, caller),
        markup=_money(markup, caller),
        to_invoice=_money(costs + markup, caller),
    )


def _brief(statement: ClientStatement, caller: OrgCaller) -> StatementBrief:
    return StatementBrief(
        id=statement.id,
        period=statement.period,
        state=StatementState(statement.state),
        total=_money(statement.total_minor, caller) if statement.total_minor is not None else None,
        version=statement.version,
        created_at=statement.created_at,
    )


def _record(
    caller: OrgCaller, action: str, statement: ClientStatement, before: dict[str, object] | None
) -> None:
    audit.record(
        caller.session,
        org_id=caller.org_id,
        actor_id=caller.user.id,
        action=action,
        entity_id=statement.id,
        before=before,
        after=audit.snapshot(statement),
    )


def _money(amount: int, caller: OrgCaller) -> SignedMoney:
    return SignedMoney(amount_minor=amount, currency=caller.currency)


def _percent(share_bp: int) -> str:
    whole, part = divmod(share_bp, 100)
    return f"{whole}%" if not part else f"{whole}.{part:02d}".rstrip("0") + "%"


def _decimal(money: SignedMoney) -> str:
    return plain_amount(money.amount_minor)
