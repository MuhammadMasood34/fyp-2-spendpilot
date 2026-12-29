"""What goes in and out of the API. The TypeScript client is generated from these."""

import re
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal, Self
from uuid import UUID
from zoneinfo import available_timezones

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.domain.checks import Doubt
from app.domain.draft import DraftKind, FieldName
from app.domain.duplicates import DuplicateReason
from app.domain.invitations import InvitationState, normalize_email
from app.domain.matching import AmountFit, VendorFit
from app.domain.money import Currency, Money, SignedMoney
from app.domain.statement import MAX_COLUMNS, DateOrder, MoneyOut, Problem, Question

_EMAIL = re.compile(r"[^@\s]+@[^@\s.]+(\.[^@\s.]+)+")
_TIMEZONES = available_timezones()


def _email(value: str) -> str:
    value = normalize_email(value)
    if len(value) > 254 or not _EMAIL.fullmatch(value):
        raise ValueError("Enter a full email address, such as sana@example.com.")
    return value


def _timezone(value: str) -> str:
    if value not in _TIMEZONES:
        raise ValueError("That time zone isn't known.")
    return value


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Email = Annotated[str, AfterValidator(_email)]
Timezone = Annotated[str, AfterValidator(_timezone)]
MarkupBp = Annotated[int, Field(strict=True, ge=0, le=10_000)]
Headcount = Annotated[int, Field(strict=True, ge=0, le=100_000)]
Version = Annotated[int, Field(strict=True, ge=1)]
Token = Annotated[str, StringConstraints(min_length=20, max_length=200)]


def _rate(value: str) -> str:
    """Up to 8 decimals, as the database keeps them, and more than zero."""
    text = value.strip().replace(",", "")
    if not re.fullmatch(r"\d{1,10}(\.\d{1,8})?", text) or not Decimal(text):
        raise ValueError("Enter a rate such as 281.5, with up to 8 decimals.")
    return text


ColumnNumber = Annotated[int, Field(strict=True, ge=0, lt=MAX_COLUMNS)]


class Role(StrEnum):
    OWNER = "owner"
    FINANCE = "finance"
    PROJECT_LEAD = "project_lead"
    MEMBER = "member"


# Finance and project lead exist in the data model but have no permissions built yet.
InvitableRole = Literal["owner", "member"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Page[T](BaseModel):
    items: list[T]
    next_cursor: str | None


class OrganizationIn(Input):
    name: Name
    base_currency: Currency
    timezone: Timezone


class OrganizationOut(BaseModel):
    id: UUID
    name: str
    base_currency: Currency
    timezone: str
    role: Role
    is_sample: bool = False
    """Made-up data to look around. It can be reset; your own company never can."""


class Me(BaseModel):
    id: UUID
    name: str
    email: str
    organizations: list[OrganizationOut]
    sample_login: bool = False
    """One of the sample company's made-up people: it may use the sample company only."""


class ClientIn(Input):
    name: Name
    default_markup_bp: MarkupBp = 0


class ClientEdit(Input):
    version: Version
    name: Name | None = None
    default_markup_bp: MarkupBp | None = None


class ClientOut(BaseModel):
    id: UUID
    name: str
    default_markup_bp: int
    version: int


ProjectBilling = Literal["billable", "included"]


class ProjectIn(Input):
    """A project with no client is internal. billing matters only for a client project: whether
    its costs go on the client's statement, or are included in the fee."""

    name: Name
    client_id: UUID | None = None
    budget: Money | None = None
    monthly_fee: Money | None = None
    headcount: Headcount | None = None
    billing: ProjectBilling = "billable"


class ProjectEdit(Input):
    """Only the fields that are sent change. Sending null clears a field."""

    version: Version
    name: Name | None = None
    client_id: UUID | None = None
    budget: Money | None = None
    monthly_fee: Money | None = None
    headcount: Headcount | None = None
    billing: ProjectBilling | None = None
    archived: bool | None = None


class ProjectOut(BaseModel):
    id: UUID
    name: str
    client_id: UUID | None
    client_name: str | None
    budget: Money | None
    monthly_fee: Money | None
    headcount: int | None
    billing: ProjectBilling
    color_slot: int | None
    archived_at: datetime | None
    version: int
    spent_this_month: SignedMoney
    """What its splits come to so far this month, in the organization's currency."""


class InvitationIn(Input):
    email: Email
    role: InvitableRole


class InvitationOut(BaseModel):
    id: UUID
    email: str
    role: Role
    state: InvitationState
    created_at: datetime
    expires_at: datetime


class InvitationCreated(InvitationOut):
    """The token is in the first response only. It is never stored, so it can't be resent."""

    token: str | None

    def without_token(self) -> Self:
        return self.model_copy(update={"token": None})


class InvitationToken(Input):
    token: Token


class InvitationPreview(BaseModel):
    organization_name: str
    role: Role


class ProjectName(BaseModel):
    """All that someone adding a receipt may know about a project."""

    id: UUID
    name: str


# The bank side


class AccountIn(Input):
    name: Name
    currency: Currency
    last4: Annotated[str, StringConstraints(pattern=r"^\d{4}$")] | None = None


class AccountEdit(Input):
    """Only the fields that are sent change. Sending null clears last4 or the holder."""

    version: Version
    name: Name | None = None
    last4: Annotated[str, StringConstraints(pattern=r"^\d{4}$")] | None = None
    holder_user_id: UUID | None = None


class AccountOut(BaseModel):
    id: UUID
    name: str
    kind: Literal["bank", "cash"]
    currency: Currency
    last4: str | None
    holder_user_id: UUID | None = None
    """Whose card it is: one of the organization's people. A cash account has none."""
    version: int = 1


class Holder(BaseModel):
    """Someone in the organization who can hold a card. Only the name, for choosing."""

    id: UUID
    name: str


class StatementMapping(Input):
    """Which column is which, counted from 0. Either debit and credit, or one amount column."""

    header_row: Annotated[int, Field(strict=True, ge=0)]
    date: ColumnNumber | None = None
    description: ColumnNumber | None = None
    debit: ColumnNumber | None = None
    credit: ColumnNumber | None = None
    amount: ColumnNumber | None = None
    money_out: MoneyOut | None = None
    date_order: DateOrder | None = None
    sign: ColumnNumber | None = None
    """Beside one amount column, the column that says DR or CR. Found by itself when it can be."""


class StatementDateChoice(BaseModel):
    """A date in the file that could be read two ways."""

    text: str
    day_first: date
    month_first: date


class StatementLine(BaseModel):
    """One row of the file. problem is empty when it can be read."""

    line: int
    posted_on: date | None
    description: str
    amount: SignedMoney | None
    already_imported: bool
    problem: Problem | None


class StatementPreview(BaseModel):
    """What an import would do. Nothing has been saved."""

    titles: list[str]
    top: list[list[str]]
    """The first rows of the file as they are, for choosing the header."""
    mapping: StatementMapping
    questions: list[Question]
    """What a person has to answer before the import. Empty when it can go ahead."""
    date_choice: StatementDateChoice | None
    dates_disagree: bool
    remembered: bool
    new: int
    already_imported: int
    unreadable: int
    lines: list[StatementLine]
    """Every row that can't be read, then the others, up to a limit."""


class StatementImported(BaseModel):
    new: int
    already_imported: int
    unreadable: int
    waiting_for_rate: int
    paid_in_cash: list["CashLookalike"]
    """New charges that fit a receipt marked paid in cash. Keeping both would count it twice."""


RateValue = Annotated[str, AfterValidator(_rate)]


class RateIn(Input):
    """1 base is worth rate quote. The rate is text, so it never becomes a float."""

    on: date
    base: Currency
    quote: Currency
    rate: RateValue
    source: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class RateSave(RateIn):
    """confirmed_matches is the number a person saw. update_confirmed is their answer."""

    update_confirmed: bool = False
    confirmed_matches: Annotated[int, Field(strict=True, ge=0)] = 0


class RateUsed(BaseModel):
    """A rate, and the day it is from. That can be up to 7 days before the charge."""

    on: date
    base: Currency
    quote: Currency
    rate: str
    source: str


class RateOut(RateUsed):
    id: UUID
    created_at: datetime


class RatePreview(BaseModel):
    """What adding a rate would do. Nothing has changed yet."""

    fills: int
    changes: int
    confirmed_matches: int
    replaces: RateUsed | None


class MissingRate(BaseModel):
    """Charges that no rate covers, and the fewest dates that would."""

    base: Currency
    quote: Currency
    dates: list[date]


class MatchReasons(BaseModel):
    """Why a receipt and a charge belong together, as facts."""

    amount: AmountFit
    vendor: VendorFit
    days: int
    converted: SignedMoney | None
    fee: SignedMoney | None
    fee_bp: int | None
    usual_fee: bool
    confident: bool
    rate: RateUsed | None


class ChargeBrief(BaseModel):
    id: UUID
    posted_on: date
    description: str
    amount: SignedMoney
    account: AccountOut


class MatchState(StrEnum):
    PROPOSED = "proposed"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"


class MatchOut(BaseModel):
    id: UUID
    state: MatchState
    charge: ChargeBrief
    reasons: MatchReasons


class ReceiptMatch(BaseModel):
    """The bank side of one receipt. match is the confirmed or proposed charge."""

    match: MatchOut | None
    splitting: "SplitPanel | None"
    """The split of the matched charge, for an owner. Empty for a member."""
    paid_in_cash: bool
    cash_lookalike: ChargeBrief | None
    """A bank charge that fits this cash receipt. Keeping both would count it twice."""
    waiting: bool
    """An owner still has to look at a proposal. Members are told only this."""
    missing_rate: MissingRate | None
    turned_down: int
    bank_has_charges: bool
    """Whether any statement has been imported. Always false for a member."""


class CandidateOut(BaseModel):
    charge: ChargeBrief
    reasons: MatchReasons


class Candidates(BaseModel):
    """Other charges to choose from, and the ones that were turned down."""

    items: list[CandidateOut]
    turned_down: list[MatchOut]


class MatchIn(Input):
    receipt_id: UUID
    charge_id: UUID
    version: Version


class MatchReject(Input):
    receipt_id: UUID
    charge_ids: Annotated[list[UUID], Field(min_length=1, max_length=50)]
    version: Version


class ChargeStatus(StrEnum):
    MATCHED = "matched"
    TO_CONFIRM = "to_confirm"
    NO_RECEIPT = "no_receipt"


class ChargeReceipt(BaseModel):
    document_id: UUID
    state: MatchState
    vendor_name: str | None
    total: SignedMoney | None


class SplitPart(BaseModel):
    """One project's share of a charge, for showing beside it."""

    project_id: UUID
    project_name: str
    color_slot: int | None
    share_bp: int


class ChargeOut(ChargeBrief):
    """booked is empty while there is no rate. It is never zero instead."""

    vendor_name: str | None
    status: ChargeStatus
    booked: SignedMoney | None
    receipts: list[ChargeReceipt]
    split: list[SplitPart]
    """Empty until someone splits it."""


class CashLookalike(BaseModel):
    """A bank charge that fits a receipt someone marked as paid in cash."""

    document_id: UUID
    vendor_name: str | None
    total: SignedMoney
    charge: ChargeBrief


class ChargeDetail(ChargeOut):
    rate: RateUsed | None
    fee: SignedMoney | None
    imported_at: datetime | None
    """Empty for cash, which comes from no statement."""
    paid_in_cash: CashLookalike | None
    """A receipt marked paid in cash that this charge fits. Nothing is merged by itself."""
    splitting: "SplitPanel"


class ChargePage(Page[ChargeOut]):
    """The totals cover every charge that fits the filters, not only this page."""

    charges: int
    booked: SignedMoney
    waiting_for_rate: int
    months: list[date]
    missing_rates: list[MissingRate]


# Splits


class VendorName(BaseModel):
    id: UUID
    name: str


class SplitMethod(StrEnum):
    PERCENTAGE = "percentage"
    AMOUNT = "amount"
    EQUAL = "equal"
    HEADCOUNT = "headcount"
    BY_LINE = "by_line"


class Billing(StrEnum):
    BILLABLE = "billable"
    INCLUDED = "included"
    INTERNAL = "internal"


ShareBp = Annotated[int, Field(strict=True, ge=0, le=10_000)]
Weight = Annotated[int, Field(strict=True, ge=0, le=10**15)]


class SplitPartIn(Input):
    """What each method needs: percentage a share_bp, amount an amount, by_line a weight (what the
    project's receipt lines come to). Equal and headcount need only the project. billing is the
    project's own setting when it is left out; an internal project is always internal."""

    project_id: UUID
    share_bp: ShareBp | None = None
    amount: SignedMoney | None = None
    weight: Weight | None = None
    billing: Literal["billable", "included"] | None = None


class SplitIn(Input):
    method: SplitMethod
    parts: Annotated[list[SplitPartIn], Field(min_length=1, max_length=50)]


class SplitLineOut(BaseModel):
    """amount is empty while the charge is waiting for a rate."""

    project_id: UUID
    project_name: str
    color_slot: int | None
    share_bp: int
    amount: SignedMoney | None
    billing: Billing
    weight: int | None = None


class StatementRef(BaseModel):
    id: UUID
    project_id: UUID
    project_name: str
    period: date


class SplitOut(BaseModel):
    version: int
    method: SplitMethod
    reason: str
    rule_id: UUID | None
    created_at: datetime
    lines: list[SplitLineOut]
    issued_on: StatementRef | None
    """The issued client statement that holds this split. It can't change until that is voided."""


class SuggestionSource(StrEnum):
    RULE = "rule"
    LINES = "lines"
    LAST_SPLITS = "last_splits"
    UPLOADER = "uploader"
    ONLY_PROJECT = "only_project"
    HEADCOUNT = "headcount"


class SuggestedSplit(BaseModel):
    source: SuggestionSource
    reason: str
    method: SplitMethod
    rule_id: UUID | None
    lines: list[SplitLineOut]


class SplitPanel(BaseModel):
    """How the cost of one charge is shared, or could be."""

    charge_id: UUID
    booked: SignedMoney | None
    """What is split. Empty while the charge is waiting for a rate, and then it can't be split."""
    current: SplitOut | None
    suggestion: SuggestedSplit | None
    """None when the charge is already split, or when nothing says how. Then a person chooses."""


class SplitSave(Input):
    """based_on is the version of the split that was on screen, or null when there was none."""

    based_on: Annotated[int, Field(strict=True, ge=1)] | None
    split: SplitIn
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None = None


class SplitRestore(Input):
    based_on: Annotated[int, Field(strict=True, ge=1)] | None
    version: Annotated[int, Field(strict=True, ge=1)]


class SplitPreviewIn(Input):
    charge_id: UUID
    split: SplitIn


class SplitPreview(BaseModel):
    lines: list[SplitLineOut]


class SplitHistory(BaseModel):
    """Every version, newest first."""

    versions: list[SplitOut]


# Approving and cash


class ApproveIn(Input):
    """Confirm the match if it isn't yet, save the split, and approve, all at once.

    Leave split out to keep the split the charge already has. always makes a rule from it for the
    receipt's vendor."""

    version: Version
    charge_id: UUID
    split: SplitIn | None = None
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None = None
    always: bool = False


class ReceiptVersion(Input):
    version: Version


class Approval(BaseModel):
    """How an approved receipt was booked."""

    charge: ChargeBrief
    booked: SignedMoney
    split: SplitOut | None


# Rules


class RuleSplitIn(Input):
    """percentage keeps the shares. equal and headcount work the shares out for each charge from
    these projects. by_line uses the receipt's lines when they name projects, and these shares
    when they don't."""

    method: Literal["percentage", "equal", "headcount", "by_line"]
    parts: Annotated[list[SplitPartIn], Field(min_length=1, max_length=50)]


class RuleIn(Input):
    vendor_id: UUID
    split: RuleSplitIn


class RuleEdit(Input):
    version: Version
    enabled: bool | None = None
    split: RuleSplitIn | None = None


class RulePart(BaseModel):
    project_id: UUID
    project_name: str
    color_slot: int | None
    share_bp: int
    archived: bool


class RuleOut(BaseModel):
    id: UUID
    vendor: VendorName
    method: Literal["percentage", "equal", "headcount", "by_line"]
    parts: list[RulePart]
    enabled: bool
    usable: bool
    """False when one of its projects is archived. Then it fills in nothing."""
    version: int


class VendorFacts(BaseModel):
    """A vendor as the rules screen shows it."""

    id: UUID
    name: str
    monthly: bool
    """Marked by an owner as a monthly subscription, for the forecast."""
    version: int


class VendorMonthly(Input):
    version: Version
    monthly: bool


class RulePreview(BaseModel):
    """Charges from this vendor with no split yet, which the rule would fill in."""

    charges: list[ChargeBrief]
    lines: list[SplitLineOut]
    """The shares it would suggest, for one charge of 100%."""


# Projects and client statements


class ProjectCharge(BaseModel):
    charge_id: UUID
    posted_on: date
    vendor_name: str | None
    description: str
    share_bp: int
    amount: SignedMoney
    billing: Billing
    status: ChargeStatus
    paid_in_cash: bool


class ForecastSubscription(BaseModel):
    vendor_name: str
    amount: SignedMoney
    charged: bool


class ForecastOut(BaseModel):
    """The working: subscriptions once, then the rest per day times the days left."""

    total: SignedMoney
    subscriptions: list[ForecastSubscription]
    rest_so_far: SignedMoney
    days_passed: int
    days_left: int
    rest_later: SignedMoney


class ProjectSummary(BaseModel):
    project: ProjectOut
    month: date
    spent: SignedMoney
    charges: list[ProjectCharge]
    forecast: ForecastOut | None
    """None in the first five days of the month: not enough data yet."""
    months: list[date]
    profit: SignedMoney | None
    """The monthly fee less this month's costs. Salaries are not included. None without a fee."""
    forecast_profit: SignedMoney | None
    """The monthly fee less the forecast."""
    budget_passes_on: date | None
    """When the forecast passes the budget: the day costs reach it at the forecast's pace."""


class StatementState(StrEnum):
    DRAFT = "draft"
    ISSUED = "issued"
    VOIDED = "voided"


class StatementIn(Input):
    period: Annotated[date, Field(description="Any day in the month")]


class StatementEdit(Input):
    version: Version
    markup_bp: MarkupBp


class StatementBrief(BaseModel):
    id: UUID
    period: date
    state: StatementState
    total: SignedMoney | None
    """Empty while it is a draft, whose lines can still change."""
    version: int
    created_at: datetime


class StatementLineOut(BaseModel):
    split_line_id: UUID
    charge_id: UUID
    posted_on: date
    item: str
    share_bp: int
    amount: SignedMoney


class StatementOut(StatementBrief):
    project_id: UUID
    project_name: str
    client_name: str | None
    organization_name: str
    markup_bp: int
    lines: list[StatementLineOut]
    costs: SignedMoney
    markup: SignedMoney
    to_invoice: SignedMoney


# Documents and receipts


class DocumentStatus(StrEnum):
    UPLOADED = "uploaded"
    READING = "reading"
    CHECKING = "checking"
    MATCHING = "matching"
    READY = "ready"
    NEEDS_CHECK = "needs_check"
    APPROVED = "approved"
    DUPLICATE = "duplicate"
    REJECTED = "rejected"
    FAILED = "failed"


class UploadIn(Input):
    size_bytes: Annotated[int, Field(strict=True, ge=1)]


class UploadLink(BaseModel):
    """Send the file to url with PUT, then create the document with upload_id."""

    upload_id: UUID
    url: str


class DocumentIn(Input):
    upload_id: UUID
    file_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    project_id: UUID | None = None
    kind: Literal["receipt", "payment"] = "receipt"
    """payment: a client's payment proof. Owners only, and it needs its project."""


class DocumentRow(BaseModel):
    """One line in the Inbox list."""

    id: UUID
    file_name: str
    status: DocumentStatus
    created_at: datetime
    vendor_name: str | None
    total: SignedMoney | None
    possible_duplicate: bool
    unsure: list[FieldName]
    match: MatchState | None


class DocumentAdded(BaseModel):
    """already_added means this exact file was here before, and nothing was added.

    document is null when it belongs to someone whose receipts you may not see.
    """

    result: Literal["added", "already_added"]
    document: DocumentRow | None


class DocumentPage(Page[DocumentRow]):
    waiting: int
    """How many are waiting for a person, on every page together."""


class Place(BaseModel):
    """Where something is on a page, in ten-thousandths of the page's width and height."""

    page: int
    x: int
    y: int
    width: int
    height: int


class FieldOut(BaseModel):
    clear: bool
    by_person: bool
    doubts: list[Doubt]
    evidence: str | None
    place: Place | None


class FieldsOut(BaseModel):
    vendor: FieldOut
    issued_on: FieldOut
    currency: FieldOut
    total: FieldOut
    tax: FieldOut


class LineOut(BaseModel):
    text: str
    amount: SignedMoney | None


class ReceiptOut(BaseModel):
    id: UUID
    version: int
    kind: DraftKind
    vendor: VendorName | None
    similar_vendor: VendorName | None
    issued_on: date | None
    currency: Currency
    total: SignedMoney | None
    tax: SignedMoney
    invoice_number: str | None
    lines: list[LineOut]
    fields: FieldsOut
    adds_up: bool | None
    suggested_total: SignedMoney | None


class DuplicateOut(BaseModel):
    """The receipt this one looks like. original is null when you may not see it."""

    reason: DuplicateReason
    original: DocumentRow | None


class EventOut(BaseModel):
    step: str
    message: str
    duration_ms: int
    created_at: datetime


class Progress(BaseModel):
    """What happened to a document in its latest attempt. The Inbox asks for this every second."""

    status: DocumentStatus
    failure_reason: str | None
    events: list[EventOut]
    slow: bool
    """Waiting over 30 seconds to be read, or its job was lost. It can be tried again."""
    reader_running: bool
    """False when no worker has reported in the last minute. Only asked while it waits."""


class DocumentOut(DocumentRow, Progress):
    added_by: str
    project_name: str | None
    duplicate: DuplicateOut | None
    receipt: ReceiptOut | None
    bank: ReceiptMatch | None
    approval: Approval | None
    """Set once the receipt is approved. Members see only that it is."""


class FileOut(BaseModel):
    """Links that work for a few minutes. pages are pictures; original is the file itself."""

    original: str
    pages: list[str]


class ResolveDuplicate(Input):
    action: Literal["remove", "keep"]


class LineIn(Input):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    amount: SignedMoney | None


class ReceiptEdit(Input):
    """Only the fields that are sent change. A field that is sent counts as checked by a person,
    even when its value stays the same."""

    version: Version
    issued_on: date | None = None
    currency: Currency | None = None
    total: SignedMoney | None = None
    tax: SignedMoney | None = None
    invoice_number: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] | (
        None
    ) = None
    lines: Annotated[list[LineIn], Field(max_length=200)] | None = None


class VendorChoice(Input):
    """Either a vendor from the list, or a name."""

    vendor_id: UUID | None = None
    name: Name | None = None

    @model_validator(mode="after")
    def _one_of_them(self) -> Self:
        if (self.vendor_id is None) == (self.name is None):
            raise ValueError("Choose a vendor or enter a name.")
        return self


class VendorPreview(BaseModel):
    """What a correction would do. Nothing has changed yet."""

    vendor_name: str
    renames: bool
    other_receipts: int


class VendorCorrection(VendorChoice):
    """Changing every receipt needs the number of other receipts the person agreed to."""

    version: Version
    apply_to: Literal["this", "all"]
    other_receipts: Annotated[int, Field(strict=True, ge=0)] | None = None


class Health(BaseModel):
    status: Literal["ok", "unavailable"]
    database: Literal["ok", "unavailable"]


ChargeDetail.model_rebuild()
ReceiptMatch.model_rebuild()
StatementImported.model_rebuild()


class OverviewNeed(BaseModel):
    """Something a person should look at before the month can close."""

    kind: Literal["receipt", "charge"]
    id: UUID
    title: str
    detail: str
    amount: SignedMoney | None


class OverviewProject(BaseModel):
    id: UUID
    name: str
    color_slot: int | None
    spent: SignedMoney
    budget: Money | None


class OverviewOut(BaseModel):
    """One month of spending. Running totals are in minor units, one per day from the 1st."""

    month: date
    months: list[date]
    """Months that have charges, newest first. The month shown is always among them."""
    total: SignedMoney
    waiting_for_rate: int
    running: list[int]
    """This month's total so far, up to today or the month's last day."""
    last_month: list[int]
    """Last month's total so far, for every day of that month."""
    needs: list[OverviewNeed]
    needs_count: int
    projects: list[OverviewProject]
    unassigned: SignedMoney
    """Charges of this month that no project has yet."""


# Money Finder


class FindingKind(StrEnum):
    UNBILLED = "unbilled"
    DOUBLE = "double"
    PRICE = "price"
    OVERLAP = "overlap"


class FindingCharge(BaseModel):
    id: UUID
    posted_on: date
    description: str
    vendor_name: str | None
    amount: SignedMoney
    """What the bank took, in the account's currency."""
    booked: SignedMoney
    """In the organization's reporting currency."""


class FindingOut(BaseModel):
    """The web app writes the sentence from these, as it does for a match's reasons."""

    key: str
    kind: FindingKind
    certain: bool
    amount: SignedMoney
    charges: list[FindingCharge]
    project_id: UUID | None
    project_name: str | None
    vendor_names: list[str]
    tool_kind: str | None
    usual: SignedMoney | None
    """A price rise: the monthly amount it used to be."""
    days_apart: int | None
    dismissed: bool


class MoneyFinderOut(BaseModel):
    certain_total: SignedMoney
    """Billable costs not yet on an issued statement. Dismissed findings are left out."""
    checking_total: SignedMoney
    """Leads worth a look. Never includes a charge already counted above."""
    findings: list[FindingOut]


class FindingKey(Input):
    key: Annotated[str, Field(min_length=1, max_length=400)]
