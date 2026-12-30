"""What the simple screens send and receive. Money is always minor units and a currency."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints

from app.domain.money import SignedMoney
from app.schemas import Input, LineOut, ShareBp, Version

PaybackState = Literal["asked", "approved", "declined", "paid_back"]
ReceiptState = Literal["reading", "check", "duplicate", "failed", "done"]
Note = Literal["cash", "waiting", "no_receipt"]


class Share(BaseModel):
    project_id: UUID
    name: str
    color_slot: int | None
    share_bp: int
    amount: SignedMoney | None


class ReceiptRow(BaseModel):
    """One receipt in a list. A payment saved without a receipt has no document."""

    document_id: UUID | None
    charge_id: UUID | None
    vendor: str
    on: date | None
    kind: str
    state: ReceiptState
    amount: SignedMoney | None
    """What it costs: the booked amount once saved, otherwise the receipt's own total."""
    original: SignedMoney | None
    """The receipt's own total, when it is in another currency."""
    projects: list[Share]
    note: Note | None
    added_by: str | None
    reading_delayed: bool = False


class ReceiptList(BaseModel):
    to_check: list[ReceiptRow]
    saved: list[ReceiptRow]


class Slice(BaseModel):
    label: str
    project_id: UUID | None
    color_slot: int | None
    amount: SignedMoney


class PriceRise(BaseModel):
    key: str
    vendor: str
    was: SignedMoney
    now: SignedMoney


class FlagOut(BaseModel):
    """A bank payment going out that the payment check asks a person to look at."""

    id: UUID
    charge_id: UUID
    on: date
    name: str
    amount: SignedMoney
    words: str
    state: Literal["open", "not_ours"]
    decided_by: str | None


class DecideIn(BaseModel):
    decision: Literal["fine", "not_ours"]


class HomeOut(BaseModel):
    month: date
    spent: SignedMoney
    saved: int
    to_check: int
    missing: int
    now_on_statement: int
    price_rise: PriceRise | None
    by_project: list[Slice]
    by_type: list[Slice]
    latest: list[ReceiptRow]
    flags: list[FlagOut] = []
    """At most three open payment flags."""
    budgets: "list[ProjectCost]" = []
    """Projects close to or over their purchase budget this month."""


class PaymentChoice(BaseModel):
    charge_id: UUID
    on: date
    description: str
    amount: SignedMoney


class ReadDoubt(BaseModel):
    """Something read that a person has to settle before saving."""

    fields: list[str]
    read: SignedMoney | None
    suggested: SignedMoney | None
    bank: SignedMoney | None
    on: date | None
    currency: str


class DuplicateOf(BaseModel):
    document_id: UUID | None
    vendor: str
    on: date | None
    total: SignedMoney | None
    added_by: str | None


Payment = Literal["bank", "cash", "waiting", "none", "choose", "found"]


class ReceiptView(BaseModel):
    payback: PaybackState | None = None
    """Whether someone said they paid this with their own money, and where that stands."""
    document_id: UUID
    receipt_id: UUID | None
    version: int | None
    state: ReceiptState
    file_name: str
    vendor: str | None
    on: date | None
    kind: str
    total: SignedMoney | None
    booked: SignedMoney | None
    """In the company's currency: the saved cost, or what it would be at that day's rate."""
    lines: list[LineOut]
    added_by: str | None
    doubt: ReadDoubt | None
    payment: Payment
    sentence: str
    charge_id: UUID | None
    """The bank payment that saving will use. Empty means cash or not on a statement yet."""
    choices: list[PaymentChoice]
    shares: list[Share]
    shares_reason: str | None
    equal: bool
    duplicate_of: DuplicateOf | None
    failure: str | None
    can_save: bool
    is_owner: bool
    check: "FileCheckOut | None" = None
    tax: SignedMoney | None = None
    unsure: list[str] = []
    """Every field read that a person should confirm or change: vendor, issued_on, currency,
    total, tax. Saving waits for all of them on the screen; the server waits for the first three."""
    locked: str | None = None
    """Why a saved receipt can't be changed: its cost is on an issued invoice."""
    can_read_again: bool = False
    reading_delayed: bool = False
    can_retry_reading: bool = False


class ShareIn(Input):
    project_id: UUID
    share_bp: ShareBp


class SaveIn(Input):
    """Save the projects, confirm the bank payment if there is one, and approve, all at once."""

    version: Version
    shares: Annotated[list[ShareIn], Field(min_length=1, max_length=20)]
    equal: bool = False
    charge_id: UUID | None = None
    cash: bool = False
    next_time: bool = False


class UseBankIn(Input):
    charge_id: UUID


class NoReceiptIn(Input):
    project_id: UUID


class BankRow(BaseModel):
    charge_id: UUID
    on: date
    name: str
    kind: str
    amount: SignedMoney
    document_id: UUID | None
    receipt_id: UUID | None
    state: Literal["missing", "has", "check", "found"]


class BankCheckOut(BaseModel):
    has_statement: bool
    missing: list[BankRow]
    has: list[BankRow]
    found: list[BankRow]
    """Bank payments of receipts that were saved before the statement arrived."""
    flags: list[FlagOut] = []
    """Needs checking: open flags first, then ones a person said were not ours."""


class ProjectCost(BaseModel):
    project_id: UUID
    name: str
    color_slot: int | None
    client_name: str | None
    spent: SignedMoney
    budget: SignedMoney | None
    budget_state: Literal["fine", "close", "over"] | None = None
    """Close to budget from 80%, over budget above 100%. Never blocks saving."""
    version: int = 1


class ProjectCostsOut(BaseModel):
    month: date
    projects: list[ProjectCost]


class CostLine(BaseModel):
    document_id: UUID | None
    vendor: str
    on: date
    kind: str
    amount: SignedMoney
    note: Note | None


class ProjectCostOut(BaseModel):
    month: date
    project: ProjectCost
    lines: list[CostLine]


class BillOut(BaseModel):
    month: date
    project: str
    client_name: str | None
    lines: list[CostLine]
    subtotal: SignedMoney
    fee_percent: int
    fee: SignedMoney
    total: SignedMoney
    on_invoice: int = 0
    """Costs of the month left out because an invoice already holds them."""


InvoiceState = Literal["unpaid", "part_paid", "paid", "cancelled"]


class InvoiceProof(BaseModel):
    """A client's payment proof linked to an invoice. Only arrived ones count."""

    document_id: UUID
    amount: SignedMoney | None
    arrived: bool


class InvoiceOut(BaseModel):
    id: UUID
    number: int
    label: str
    project_id: UUID
    project: str
    client_name: str | None
    month: date
    issued_on: date
    state: InvoiceState
    lines: list[CostLine]
    costs: SignedMoney
    fee_percent: int
    fee: SignedMoney
    total: SignedMoney
    paid: SignedMoney
    """Only money that arrived in the bank."""
    left: SignedMoney
    proofs: list[InvoiceProof]
    version: Version


class ProjectMoneyOut(BaseModel):
    """A project's invoices, and its money so far. Never called profit."""

    invoices: list[InvoiceOut]
    client_paid: SignedMoney
    """Client payments that arrived in the bank, for this project."""
    spent: SignedMoney
    left_after_purchases: SignedMoney


class InvoiceIn(Input):
    month: date | None = None
    fee_percent: int = Field(default=10, ge=0, le=100)


class CancelIn(Input):
    version: Version


class InvoiceChoice(BaseModel):
    id: UUID
    label: str
    left: SignedMoney
    suggested: bool
    """The proof's amount is exactly what is left on it."""


class LinkInvoiceIn(Input):
    statement_id: UUID | None


class SubscriptionOut(BaseModel):
    name: str
    kind: str
    next_on: date
    amount: SignedMoney
    previous: SignedMoney
    rose: bool
    key: str
    seen: bool


class SubscriptionsOut(BaseModel):
    items: list[SubscriptionOut]
    monthly: SignedMoney


class HistoryItem(BaseModel):
    who: str
    what: str
    when: datetime


class Member(BaseModel):
    name: str
    email: str
    role: str
    can_do: str


class TeamOut(BaseModel):
    people: list[Member]
    history: list[HistoryItem]


class EmailAddressOut(BaseModel):
    address: str | None


class AskIn(Input):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


class AskOut(BaseModel):
    answer: str
    receipts: list[ReceiptRow] = []
    project_id: UUID | None = None
    """When the answer is about one project, the receipts show that project's part."""
    by_ai: bool = False


# Client payments

PaymentState = Literal[
    "reading", "failed", "unread", "arrived", "waiting", "not_in_bank", "already_used", "choose"
]


class BankLine(BaseModel):
    """A money-in row of the bank statement."""

    charge_id: UUID
    on: date
    description: str
    amount: SignedMoney
    expected: SignedMoney | None = None
    """For a proof in another currency: what it comes to at that day's rate."""


class PaymentRow(BaseModel):
    document_id: UUID
    project_id: UUID
    project: str
    file_name: str
    state: PaymentState
    used: Literal["file", "reference", "bank_row"] | None = None
    amount: SignedMoney | None
    paid_on: date | None
    reference: str | None
    sender: str | None
    receiver: str | None
    bank: BankLine | None = None
    choices: list[BankLine] = []
    failure: str | None = None
    check: "FileCheckOut | None" = None
    invoice_id: UUID | None = None
    invoice_label: str | None = None
    invoices: list[InvoiceChoice] = []
    """On one payment's page: the project's open invoices it could be for."""


class PaymentsOut(BaseModel):
    has_statement: bool
    rows: list[PaymentRow]


class ChooseIn(Input):
    charge_id: UUID


# The receipt check


class CheckReason(BaseModel):
    strong: bool
    words: str


class FileCheckOut(BaseModel):
    """ "No problems found" (fine) or "Check this" (check), with reasons. Never blocks saving."""

    state: Literal["fine", "check"]
    reasons: list[CheckReason]
    checked_by: str | None = None
    checked_at: datetime | None = None


ReceiptView.model_rebuild()
PaymentRow.model_rebuild()


# Pay back the team


class PaybackOut(BaseModel):
    id: UUID
    document_id: UUID
    person: str
    mine: bool
    vendor: str | None
    on: date | None
    amount: SignedMoney | None
    state: PaybackState
    reason: str | None
    decided_by: str | None
    transfer: str | None
    """The bank transfer that paid the person back, if one was linked."""


class PaybacksOut(BaseModel):
    paybacks: list[PaybackOut]
    can_decide: bool
    can_add_sample_claims: bool = False
    transfers: list[BankRow] = []
    """For an owner: bank payments with nothing on them, that could be the transfer."""


class ApproveBackIn(Input):
    project_id: UUID


class DeclineBackIn(Input):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


class PaidBackIn(Input):
    charge_id: UUID | None = None


HomeOut.model_rebuild()
