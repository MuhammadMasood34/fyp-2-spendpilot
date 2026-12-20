"""The simple screens. Everything starts with a receipt: a bank payment alone never counts."""

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response

from app.context import OrgCallerDep, OwnerDep
from app.domain.statements import csv_text, plain_amount
from app.file_checks import FileChecks
from app.invoices import Invoices
from app.paybacks import Paybacks
from app.payment_flags import PaymentFlags
from app.payments import Payments
from app.simple import Simple
from app.simple_schemas import (
    ApproveBackIn,
    AskIn,
    AskOut,
    BankCheckOut,
    BillOut,
    CancelIn,
    ChooseIn,
    DecideIn,
    DeclineBackIn,
    FileCheckOut,
    HomeOut,
    InvoiceIn,
    InvoiceOut,
    LinkInvoiceIn,
    NoReceiptIn,
    PaidBackIn,
    PaybacksOut,
    PaymentRow,
    PaymentsOut,
    ProjectCostOut,
    ProjectCostsOut,
    ProjectMoneyOut,
    ReceiptList,
    ReceiptView,
    SaveIn,
    SubscriptionsOut,
    TeamOut,
    UseBankIn,
)

router = APIRouter(tags=["simple"])

Month = Annotated[date | None, Query(description="Any day in the month. Empty: the usual one")]
FeePercent = Annotated[int, Query(ge=0, le=100)]


@router.get("/home")
def get_home(caller: OwnerDep, month: Month = None) -> HomeOut:
    """The month's saved costs, what needs a person, and where the money went."""
    return Simple(caller).home(month)


@router.get("/receipt-list")
def list_receipts(caller: OrgCallerDep) -> ReceiptList:
    """Receipts to check, and saved ones. A member sees only their own."""
    return Simple(caller).receipt_list()


@router.get("/documents/{document_id}/plain")
def view_receipt(document_id: UUID, caller: OrgCallerDep) -> ReceiptView:
    """One receipt as the simple screen shows it: what was read, its payment and its projects."""
    view = Simple(caller).view(document_id)
    view.payback = Paybacks(caller).state_of(document_id)
    return view


@router.post("/receipts/{receipt_id}/save")
def save_receipt(receipt_id: UUID, body: SaveIn, caller: OwnerDep) -> ReceiptView:
    """Save the projects, confirm the bank payment if there is one, and approve, in one press."""
    simple = Simple(caller)
    document_id = simple.save(receipt_id, body)
    return Simple(caller).view(document_id)


@router.post("/receipts/{receipt_id}/use-bank")
def use_bank_amount(receipt_id: UUID, body: UseBankIn, caller: OwnerDep) -> ReceiptView:
    """A receipt saved before its statement moves to its bank payment, so it counts once."""
    document_id = Simple(caller).use_bank(receipt_id, body.charge_id)
    return Simple(caller).view(document_id)


@router.post("/charges/{charge_id}/no-receipt")
def count_without_receipt(charge_id: UUID, body: NoReceiptIn, caller: OwnerDep) -> BankCheckOut:
    """ "I don't have it": count a bank payment without its receipt, for one project."""
    Simple(caller).no_receipt(charge_id, body.project_id)
    return Simple(caller).bank_check()


@router.get("/bank-check")
def bank_check(caller: OwnerDep) -> BankCheckOut:
    return Simple(caller).bank_check()


@router.post("/payment-flags/{flag_id}/decide")
def decide_flag(flag_id: UUID, body: DecideIn, caller: OwnerDep) -> BankCheckOut:
    """ "This is fine" clears a payment the check asked about, for good. "Not ours" keeps it
    marked and off client bills. Who decided is saved."""
    PaymentFlags(caller).decide(flag_id, body.decision)
    return Simple(caller).bank_check()


@router.get("/projects/{project_id}/invoices")
def project_invoices(project_id: UUID, caller: OwnerDep) -> ProjectMoneyOut:
    """A project's invoices, newest first, and its money so far: client paid, spent, left."""
    return Invoices(caller).of_project(project_id)


@router.post("/projects/{project_id}/invoices", status_code=201)
def create_invoice(project_id: UUID, body: InvoiceIn, caller: OwnerDep) -> InvoiceOut:
    """The month's client bill as a numbered invoice. Its lines and total never change."""
    simple = Simple(caller)
    first, _ = simple.month(body.month)
    return Invoices(caller).create(project_id, first, body.fee_percent)


@router.post("/invoices/{invoice_id}/cancel")
def cancel_invoice(invoice_id: UUID, body: CancelIn, caller: OwnerDep) -> InvoiceOut:
    """Cancel an invoice. Its costs are free for another one; it stays in the history."""
    return Invoices(caller).cancel(invoice_id, body.version)


@router.get(
    "/invoices/{invoice_id}/pdf",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}},
)
def invoice_pdf(invoice_id: UUID, caller: OwnerDep) -> Response:
    name, content = Invoices(caller).pdf(invoice_id)
    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.post("/payments/{document_id}/invoice")
def link_payment_invoice(document_id: UUID, body: LinkInvoiceIn, caller: OwnerDep) -> PaymentRow:
    """Say which invoice a client's payment is for, or none."""
    return Payments(caller).link_invoice(document_id, body.statement_id)


@router.get("/paybacks")
def list_paybacks(caller: OrgCallerDep) -> PaybacksOut:
    """Receipts people paid with their own money. A member sees only their own."""
    return Paybacks(caller).list()


@router.post("/documents/{document_id}/payback", status_code=201)
def ask_payback(document_id: UUID, caller: OrgCallerDep) -> PaybacksOut:
    """ "I paid with my own money." It counts only when an owner approves it."""
    return Paybacks(caller).ask(document_id)


@router.post("/paybacks/{payback_id}/approve")
def approve_payback(payback_id: UUID, body: ApproveBackIn, caller: OwnerDep) -> PaybacksOut:
    """Save the receipt as a cash cost for one project. It counts once, from now."""
    return Paybacks(caller).approve(payback_id, body.project_id)


@router.post("/paybacks/{payback_id}/decline")
def decline_payback(payback_id: UUID, body: DeclineBackIn, caller: OwnerDep) -> PaybacksOut:
    return Paybacks(caller).decline(payback_id, body.reason)


@router.post("/paybacks/{payback_id}/paid")
def paid_back(payback_id: UUID, body: PaidBackIn, caller: OwnerDep) -> PaybacksOut:
    """Mark as paid back, with the bank transfer if there is one. That transfer is never a cost."""
    return Paybacks(caller).paid(payback_id, body.charge_id)


@router.get("/project-costs")
def project_costs(caller: OwnerDep, month: Month = None) -> ProjectCostsOut:
    return Simple(caller).project_costs(month)


@router.get("/projects/{project_id}/costs")
def project_cost(project_id: UUID, caller: OwnerDep, month: Month = None) -> ProjectCostOut:
    return Simple(caller).project_cost(project_id, month)


@router.get("/projects/{project_id}/bill")
def project_bill(
    project_id: UUID, caller: OwnerDep, month: Month = None, fee_percent: FeePercent = 10
) -> BillOut:
    """The month's costs for the client, with your fee added."""
    return Simple(caller).bill(project_id, month, fee_percent)


@router.get(
    "/projects/{project_id}/bill.csv",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}}},
)
def project_bill_csv(
    project_id: UUID, caller: OwnerDep, month: Month = None, fee_percent: FeePercent = 10
) -> Response:
    """The bill as a spreadsheet. A cell can never run as a formula."""
    bill = Simple(caller).bill(project_id, month, fee_percent)
    currency = bill.total.currency
    rows = [["Item", "Date", "Amount", "Currency"]]
    rows += [
        [line.vendor, line.on.isoformat(), plain_amount(line.amount.amount_minor), currency]
        for line in bill.lines
    ]
    rows.append(["Costs", "", plain_amount(bill.subtotal.amount_minor), currency])
    rows.append([f"Fee {bill.fee_percent}%", "", plain_amount(bill.fee.amount_minor), currency])
    rows.append(["Total", "", plain_amount(bill.total.amount_minor), currency])
    name = f"Bill {bill.project} {bill.month:%Y-%m}.csv".replace('"', "")
    return Response(
        content=csv_text(rows),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.get("/subscriptions")
def list_subscriptions(caller: OwnerDep) -> SubscriptionsOut:
    """Payments that repeat every month, found from the bank statement."""
    return Simple(caller).subscriptions()


@router.get("/team")
def team(caller: OwnerDep) -> TeamOut:
    """Who is in the company, and what each person did, in plain words."""
    return Simple(caller).team()


@router.post("/ask")
def ask_question(body: AskIn, caller: OwnerDep) -> AskOut:
    """A question about spending, answered only from this company's own figures."""
    from app.ask import ask  # Here: ask loads the model settings only when it is used.

    return ask(Simple(caller), body.question)


# Client payments


@router.get("/payments")
def list_payments(caller: OwnerDep) -> PaymentsOut:
    """Clients' payment proofs, each compared with the bank's money-in rows."""
    return Payments(caller).list()


@router.get("/payments/{document_id}")
def view_payment(document_id: UUID, caller: OwnerDep) -> PaymentRow:
    return Payments(caller).view(document_id)


@router.post("/payments/{document_id}/choose")
def choose_payment(document_id: UUID, body: ChooseIn, caller: OwnerDep) -> PaymentRow:
    """A person picks the bank row, from the ones offered."""
    return Payments(caller).choose(document_id, body.charge_id)


@router.post("/payments/{document_id}/remove")
def remove_payment(document_id: UUID, caller: OwnerDep) -> PaymentsOut:
    """Set a proof aside. Its bank row is freed; the history keeps everything."""
    Payments(caller).remove(document_id)
    return Payments(caller).list()


# The receipt check


@router.post("/documents/{document_id}/checked")
def mark_checked(document_id: UUID, caller: OwnerDep) -> FileCheckOut:
    """ "I checked it": a person looked at the reasons. Saved in the history, nothing else."""
    checks = FileChecks(caller)
    checks.mark_checked(document_id)
    return checks.out(document_id, [])
