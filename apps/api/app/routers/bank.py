"""Accounts, bank statements, charges and exchange rates. Owners only."""

import hashlib
from dataclasses import asdict, replace
from datetime import date
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Body, Query, Response
from pydantic import ValidationError
from sqlalchemy import ColumnElement, and_

from app import audit
from app.approvals import Approvals
from app.bank import Bank
from app.bank_view import (
    account_out,
    charge_brief,
    charge_detail,
    charge_out,
    missing_rates,
    money,
    rate_text,
    rate_used,
)
from app.context import OrgCaller, OwnerDep
from app.domain.amounts import parse_amount
from app.domain.cards import mask_card_numbers
from app.domain.dates import today_in
from app.domain.money import Currency
from app.domain.rates import Rate, check_typed
from app.domain.statement import (
    Mapping,
    ReadStatement,
    UnreadableStatement,
    columns_of,
    read_statement,
    suggest,
    table_of,
)
from app.errors import ApiError, not_found, stale
from app.idempotency import IdempotencyHeader, create_once
from app.models import Account, Charge
from app.repositories.bank import (
    CONFIRMED,
    PROPOSED,
    AccountRepository,
    ImportRepository,
    has_match,
    says,
)
from app.repositories.people import OrganizationRepository
from app.repositories.tenant import database_now
from app.schemas import (
    AccountEdit,
    AccountIn,
    AccountOut,
    CashLookalike,
    ChargeDetail,
    ChargePage,
    ChargeStatus,
    Holder,
    Page,
    RateIn,
    RateOut,
    RatePreview,
    RateSave,
    SplitPart,
    StatementDateChoice,
    StatementImported,
    StatementLine,
    StatementMapping,
    StatementPreview,
)

router = APIRouter(tags=["bank"])

SHOWN_LINES = 200
SHOWN_TOP = 15

Statement = Annotated[bytes, Body(media_type="text/csv", description="The bank's CSV file")]
MappingQuery = Annotated[
    str,
    Query(
        max_length=1000,
        description="A StatementMapping as JSON: answers about the columns. Empty the first time",
    ),
]


def _mapping(text: str) -> StatementMapping | None:
    if not text:
        return None
    try:
        return StatementMapping.model_validate_json(text)
    except ValidationError:
        raise ApiError(422, "invalid", "Choose the columns again.", "mapping") from None


def bank_of(caller: OrgCaller) -> Bank:
    return Bank(caller.session, caller.org_id, caller.user.id, caller.currency, caller.rates)


# Accounts


@router.get("/accounts")
def list_accounts(caller: OwnerDep) -> list[AccountOut]:
    rows = AccountRepository(caller.session, caller.org_id).in_order()
    return [account_out(row) for row in rows]


@router.post("/accounts", status_code=201)
def create_account(
    body: AccountIn, caller: OwnerDep, response: Response, idempotency_key: IdempotencyHeader = None
) -> AccountOut:
    def create() -> tuple[UUID, AccountOut]:
        account = AccountRepository(caller.session, caller.org_id).add(
            Account(
                name=mask_card_numbers(body.name),
                currency=body.currency.value,
                last4=body.last4,
                version=1,
            )
        )
        audit.record(
            caller.session,
            org_id=caller.org_id,
            actor_id=caller.user.id,
            action="account.created",
            entity_id=account.id,
            after=audit.snapshot(account),
        )
        return caller.org_id, account_out(account)

    return create_once(
        caller.session,
        response,
        key=idempotency_key,
        endpoint="POST /v1/accounts",
        user_id=caller.user.id,
        org_id=caller.org_id,
        body=body,
        returns=AccountOut,
        create=create,
    )


@router.get("/accounts/holders")
def list_holders(caller: OwnerDep) -> list[Holder]:
    """The people who can hold a card: everyone in the organization."""
    people = OrganizationRepository(caller.session).people(caller.org_id)
    return [Holder(id=person_id, name=name) for person_id, name in people]


@router.patch("/accounts/{account_id}")
def edit_account(account_id: UUID, body: AccountEdit, caller: OwnerDep) -> AccountOut:
    """Rename an account, or say whose card it is. Its currency and kind never change."""
    account = AccountRepository(caller.session, caller.org_id).get_for_update(account_id)
    if account is None:
        raise not_found("account")
    if account.version != body.version:
        raise stale("account")
    sent = body.model_fields_set
    wanted: dict[str, Any] = {}
    if "name" in sent:
        if body.name is None:
            raise ApiError(422, "name_required", "Give the account a name.", "name")
        wanted["name"] = mask_card_numbers(body.name)
    if "last4" in sent:
        wanted["last4"] = body.last4
    if "holder_user_id" in sent:
        if account.kind == "cash" and body.holder_user_id is not None:
            raise ApiError(422, "cash_account", "Cash has no card holder.", "holder_user_id")
        if body.holder_user_id is not None and (
            OrganizationRepository(caller.session).membership(caller.org_id, body.holder_user_id)
            is None
        ):
            raise ApiError(
                422, "unknown_person", "Choose someone in this organization.", "holder_user_id"
            )
        wanted["holder_user_id"] = body.holder_user_id
    changes = {name: value for name, value in wanted.items() if getattr(account, name) != value}
    if not changes:
        return account_out(account)
    before = audit.snapshot(account)
    for name, value in changes.items():
        setattr(account, name, value)
    account.version += 1
    caller.session.flush()
    audit.record(
        caller.session,
        org_id=caller.org_id,
        actor_id=caller.user.id,
        action="account.updated",
        entity_id=account.id,
        before=before,
        after=audit.snapshot(account),
    )
    return account_out(account)


# Statements


@router.post("/statements/preview")
def preview_statement(
    account_id: UUID, caller: OwnerDep, file: Statement, mapping: MappingQuery = ""
) -> StatementPreview:
    """Read a file and say what an import would do. Nothing is saved, not even the file."""
    account = _account(caller, account_id, for_import=True)
    table, read, remembered = _read(caller, account, file, _mapping(mapping))
    prints = {row.fingerprint for row in read.rows}
    known = bank_of(caller).charges.known(account.id, prints)
    bad = [
        StatementLine(
            line=row.line,
            posted_on=None,
            description=row.text,
            amount=None,
            already_imported=False,
            problem=row.problem,
        )
        for row in read.bad
    ]
    good = [
        StatementLine(
            line=row.line,
            posted_on=row.posted_on,
            description=row.description,
            amount=money(row.amount_minor, account.currency),
            already_imported=row.fingerprint in known,
            problem=None,
        )
        for row in read.rows
    ]
    choice = read.date_choice
    return StatementPreview(
        titles=_masked(table[read.mapping.header_row]),
        top=[_masked(row) for row in table[:SHOWN_TOP]],
        mapping=StatementMapping(**asdict(read.mapping)),
        questions=list(read.questions),
        date_choice=StatementDateChoice(**asdict(choice)) if choice else None,
        dates_disagree=read.dates_disagree,
        remembered=remembered,
        new=len(read.rows) - len(known),
        already_imported=len(known),
        unreadable=len(read.bad),
        lines=(bad + good)[:SHOWN_LINES],
    )


@router.post("/statements/import")
def import_statement(
    account_id: UUID, caller: OwnerDep, file: Statement, mapping: MappingQuery
) -> StatementImported:
    """Read the file again and save what is new. The same file twice adds nothing."""
    bank = bank_of(caller)
    account = _account(caller, account_id, for_import=True)
    table, read, _ = _read(caller, account, file, _mapping(mapping))
    if read.questions:
        raise ApiError(422, "unanswered", "Answer the questions about this file first.", "mapping")
    currency = Currency(account.currency)
    bank.take_turns(also=[(currency, caller.currency, row.posted_on) for row in read.rows])
    titles = _masked(table[read.mapping.header_row])
    saved, already = bank.import_statement(account, read, titles, hashlib.sha256(file).hexdigest())
    lookalikes: list[CashLookalike] = []
    if saved is not None:
        bank.run_matching()
        new = bank.charges.of_import(saved.id)
        lookalikes = [
            _lookalike(caller, document_id, charge, account)
            for document_id, charge in bank.cash_lookalikes(new)
        ]
    waiting = bank.charges.totals([Charge.account_id == account.id]).waiting_for_rate
    return StatementImported(
        new=saved.new_count if saved else 0,
        already_imported=already,
        unreadable=len(read.bad),
        waiting_for_rate=waiting,
        paid_in_cash=lookalikes,
    )


def _lookalike(
    caller: OrgCaller, document_id: UUID, charge: Charge, account: Account
) -> CashLookalike:
    """A bank charge beside the cash receipt it fits."""
    found = bank_of(caller).cash_receipt_of(document_id)
    vendor, total = found if found else (None, None)
    return CashLookalike(
        document_id=document_id,
        vendor_name=vendor,
        total=total if total is not None else money(charge.amount_minor, charge.currency),
        charge=charge_brief(charge, account),
    )


def _account(caller: OrgCaller, account_id: UUID, *, for_import: bool = False) -> Account:
    account = AccountRepository(caller.session, caller.org_id).get(account_id)
    if account is None:
        raise not_found("account")
    if for_import and account.kind == "cash":
        raise ApiError(
            422, "cash_account", "A Cash account has no statements. Choose a bank account."
        )
    return account


def _read(
    caller: OrgCaller, account: Account, file: bytes, given: StatementMapping | None
) -> tuple[list[list[str]], ReadStatement, bool]:
    """The file's rows, what they say, and whether last time's answers were used."""
    try:
        table = table_of(file)
    except UnreadableStatement as problem:
        raise ApiError(422, "unreadable", str(problem), "file") from None
    today = today_in(caller.timezone, database_now(caller.session))
    remembered = False
    if given is None:
        last = ImportRepository(caller.session, caller.org_id).latest(account.id)
        before = _saved_mapping(last.mapping) if last else None
        mapping = suggest(table, before)
        remembered = before is not None and mapping == replace(
            before[0], header_row=mapping.header_row
        )
    else:
        mapping = Mapping(**given.model_dump())
        if mapping.header_row >= len(table):
            raise ApiError(422, "invalid", "That row isn't in the file.", "mapping")
        if mapping == Mapping(mapping.header_row):
            # Only the header row was chosen, so look at its titles again.
            mapping = columns_of(mapping.header_row, table[mapping.header_row])
    return table, read_statement(table, mapping, today), remembered


def _saved_mapping(saved: dict[str, Any]) -> tuple[Mapping, list[str]]:
    values = StatementMapping(**{k: v for k, v in saved.items() if k != "titles"})
    return Mapping(**values.model_dump()), list(saved["titles"])


def _masked(row: list[str]) -> list[str]:
    return [mask_card_numbers(cell)[:80] for cell in row]


# Charges


@router.get("/charges")
def list_charges(
    caller: OwnerDep,
    status: ChargeStatus | None = None,
    q: Annotated[str, Query(max_length=100)] = "",
    month: Annotated[date | None, Query(description="Any day in the month")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: str | None = None,
) -> ChargePage:
    bank = bank_of(caller)
    # Charges still waiting for a rate get one now if the service has it. Asked once an hour.
    bank.fetch_rates_for([])
    where: list[ColumnElement[bool]] = []
    if status is ChargeStatus.MATCHED:
        where.append(has_match(CONFIRMED))
    elif status is ChargeStatus.TO_CONFIRM:
        where.append(and_(has_match(PROPOSED), ~has_match(CONFIRMED)))
    elif status is ChargeStatus.NO_RECEIPT:
        where.append(~has_match(PROPOSED, CONFIRMED))
    if q.strip():
        where.append(says(q.strip(), parse_amount(q)))
    if month is not None:
        first = month.replace(day=1)
        after = date(first.year + first.month // 12, first.month % 12 + 1, 1)
        where.append(and_(Charge.posted_on >= first, Charge.posted_on < after))
    rows, next_cursor = bank.charges.listed(where, limit=limit, cursor=cursor)
    matches = bank.matches.of_charges(row.charge.id for row in rows)
    parts = split_parts(bank, [row.charge.id for row in rows])
    totals = bank.charges.totals(where)
    waiting = bank.charges.without_value() if totals.waiting_for_rate else []
    return ChargePage(
        items=[
            charge_out(
                row, matches.get(row.charge.id, []), caller.currency, parts.get(row.charge.id, [])
            )
            for row in rows
        ],
        next_cursor=next_cursor,
        charges=totals.charges,
        booked=money(totals.base_minor, caller.currency),
        waiting_for_rate=totals.waiting_for_rate,
        months=bank.charges.months(),
        missing_rates=missing_rates(waiting, caller.currency),
    )


@router.get("/charges/{charge_id}")
def get_charge(charge_id: UUID, caller: OwnerDep) -> ChargeDetail:
    bank = bank_of(caller)
    bank.fetch_rates_for([])
    row = bank.charges.opened(charge_id)
    if row is None:
        raise not_found("charge")
    matches = bank.matches.of_charges([charge_id]).get(charge_id, [])
    approvals = Approvals(caller, bank)
    found = bank.cash_lookalikes([row.charge])
    paid_in_cash = None
    if found:
        document_id, charge = found[0]
        paid_in_cash = _lookalike(caller, document_id, charge, row.account)
    return charge_detail(
        row,
        matches,
        caller.currency,
        bank.rates.all(),
        split=split_parts(bank, [charge_id]).get(charge_id, []),
        splitting=approvals.charge_panel(row.charge),
        paid_in_cash=paid_in_cash,
    )


def split_parts(bank: Bank, charge_ids: list[UUID]) -> dict[UUID, list[SplitPart]]:
    projects = bank.splits.projects()
    return {
        charge_id: [
            SplitPart(
                project_id=line.project_id,
                project_name=projects[line.project_id].name,
                color_slot=projects[line.project_id].color_slot,
                share_bp=line.share_bp,
            )
            for line in version.lines
        ]
        for charge_id, version in bank.splits.splits.current_of(charge_ids).items()
    }


# Exchange rates


@router.get("/fx-rates")
def list_rates(
    caller: OwnerDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: str | None = None,
) -> Page[RateOut]:
    rows, next_cursor = bank_of(caller).rates.page(limit=limit, cursor=cursor, newest_first=True)
    return Page(
        items=[
            RateOut(
                id=row.id,
                created_at=row.created_at,
                on=row.on,
                base=Currency(row.base),
                quote=Currency(row.quote),
                rate=rate_text(row.rate),
                source=row.source,
            )
            for row in rows
        ],
        next_cursor=next_cursor,
    )


@router.post("/fx-rates/preview")
def preview_rate(body: RateIn, caller: OwnerDep) -> RatePreview:
    """Say what a rate would fill in or change, before it is added."""
    plan = bank_of(caller).plan_rate(_rate(body, caller))
    return RatePreview(
        fills=len(plan.fills),
        changes=len(plan.changes),
        confirmed_matches=plan.confirmed_count,
        replaces=rate_used(plan.replaces) if plan.replaces else None,
    )


@router.post("/fx-rates", status_code=201)
def add_rate(
    body: RateSave, caller: OwnerDep, response: Response, idempotency_key: IdempotencyHeader = None
) -> RateOut:
    """Add a rate, fill in the charges that were waiting for it, and match again."""

    def create() -> tuple[UUID, RateOut]:
        bank = bank_of(caller)
        rate = _rate(body, caller)  # Checked first: it may ask the rates service.
        bank.take_turns()
        plan = bank.plan_rate(rate)
        if body.confirmed_matches != plan.confirmed_count:
            count = plan.confirmed_count
            raise ApiError(
                409,
                "count_changed",
                f"This rate now touches {count} confirmed match{'' if count == 1 else 'es'}. "
                "Check the number and choose again.",
            )
        row = bank.add_rate(rate, plan, update_confirmed=body.update_confirmed)
        bank.run_matching()
        return caller.org_id, RateOut(
            id=row.id, created_at=row.created_at, **rate_used(rate).model_dump()
        )

    return create_once(
        caller.session,
        response,
        key=idempotency_key,
        endpoint="POST /v1/fx-rates",
        user_id=caller.user.id,
        org_id=caller.org_id,
        body=body,
        returns=RateOut,
        create=create,
    )


def _rate(body: RateIn, caller: OrgCaller) -> Rate:
    now = database_now(caller.session)
    if body.base == body.quote:
        raise ApiError(422, "same_currency", "Choose two different currencies.", "quote")
    if body.on > today_in(caller.timezone, now):
        raise ApiError(422, "future_date", "This date hasn't happened yet.", "on")
    rate = Rate(
        body.on, body.base, body.quote, Decimal(body.rate), mask_card_numbers(body.source), now
    )
    _believable(rate, bank_of(caller).recent_rate(rate.base, rate.quote, rate.on))
    return rate


def _believable(rate: Rate, recent: Rate | None) -> None:
    """Refuse a rate typed the wrong way round, or far from a recent one."""
    verdict = check_typed(rate.rate, recent.rate if recent else None)
    if verdict is None:
        return
    assert recent is not None or verdict == "far"  # noqa: S101 - only far without a reference
    if recent is None:
        raise ApiError(422, "unlikely_rate", "A rate must be more than zero.", "rate")
    # Said the way people say it: how much of the weaker currency one of the stronger buys.
    one, other, value = (
        (recent.base, recent.quote, recent.rate)
        if recent.rate >= 1
        else (recent.quote, recent.base, 1 / recent.rate)
    )
    usual = f"1 {one} is about {rate_text(value.quantize(Decimal('0.01')))} {other}"
    when = f" on {recent.on:%-d %b %Y}"
    if verdict == "backwards":
        raise ApiError(
            422,
            "backwards_rate",
            f"That looks backwards: {usual}{when}. Type how many {other} one {one} buys.",
            "rate",
        )
    raise ApiError(422, "unlikely_rate", f"That is far from recent rates: {usual}{when}.", "rate")
