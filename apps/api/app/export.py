"""Your data as spreadsheets. Only reads: nothing here changes a receipt or a payment."""

from collections import defaultdict
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from uuid import UUID

from app.domain.money import SignedMoney
from app.domain.statements import csv_cell, plain_amount
from app.models import Charge
from app.repositories.bank import CONFIRMED
from app.repositories.flags import PaymentFlagRepository
from app.repositories.paybacks import PaybackRepository
from app.repositories.payments import PaymentRepository
from app.repositories.simple import APPROVED, ChargeLink
from app.simple import Simple
from app.simple_schemas import ReceiptRow

# Excel reads a file as UTF-8 only when it starts with this.
UTF8_MARK = "\ufeff"
# Far more than a small company has. The screens show fewer.
MOST_RECEIPTS = 10_000

RECEIPT_COLUMNS = (
    "Date",
    "Paid to",
    "Type",
    "Status",
    "Project",
    "Share %",
    "Cost",
    "Currency",
    "Original amount",
    "Original currency",
    "Paid by",
    "Added by",
)
STATUS = {
    "done": "Saved",
    "check": "To check",
    "duplicate": "Possible duplicate",
    "reading": "Being read",
    "failed": "Couldn't be read",
}
PAID_BY = {
    "cash": "Cash",
    "waiting": "Not on the bank statement yet",
    "no_receipt": "Bank, no receipt",
}


class Number(str):
    """A number we wrote ourselves. A minus sign in front of it is safe in a spreadsheet."""


def sheet(rows: Iterable[Sequence[str]]) -> str:
    """Text cells can never run as a formula."""
    return UTF8_MARK + "".join(
        ",".join(cell if isinstance(cell, Number) else csv_cell(cell) for cell in row) + "\r\n"
        for row in rows
    )


def amount(money: SignedMoney | None) -> str:
    return "" if money is None else Number(plain_amount(money.amount_minor))


def currency(money: SignedMoney | None) -> str:
    return "" if money is None else money.currency.value


def receipt_lines(row: ReceiptRow) -> list[list[str]]:
    """One line for each project, so adding up the Cost column never counts anything twice.

    Cost is empty until a receipt is saved, because only a saved receipt counts. The original
    amount is what the receipt says, when that is in another currency or not saved yet.
    """
    saved = row.state == "done"
    original = row.original if saved else row.amount
    paid_by = PAID_BY.get(row.note or "", "Bank") if saved else ""
    start = [row.on.isoformat() if row.on else "", row.vendor, row.kind, STATUS[row.state]]
    end = [amount(original), currency(original), paid_by, row.added_by or ""]
    if not saved:
        return [[*start, "", "", "", "", *end]]
    if not row.projects:
        return [[*start, "", "", amount(row.amount), currency(row.amount), *end]]
    return [
        [
            *start,
            share.name,
            Number(plain_amount(share.share_bp)),
            amount(share.amount),
            currency(share.amount),
            *end,
        ]
        for share in row.projects
    ]


def receipts_sheet(simple: Simple) -> str:
    """Every receipt this person may see: all of them for an owner, their own for a member."""
    to_check, saved = simple.receipt_rows(MOST_RECEIPTS)
    lines = [line for row in (*to_check, *saved) for line in receipt_lines(row)]
    return sheet([RECEIPT_COLUMNS, *lines])


@dataclass(frozen=True)
class Known:
    """What people and the app already decided about bank payments."""

    counted: Collection[UUID]
    paid_back: Collection[UUID]
    not_ours: Collection[UUID]
    from_clients: Collection[UUID]


def bank_sheet(simple: Simple) -> str:
    """Every payment from the bank statements, and what it is."""
    charges = simple.repo.bank_charges()
    ids = [charge.id for charge in charges]
    proofs = PaymentRepository(simple.session, simple.org_id).listed()
    known = Known(
        counted=simple.repo.split_charges(ids),
        paid_back=PaybackRepository(simple.session, simple.org_id).transfers(),
        not_ours=PaymentFlagRepository(simple.session, simple.org_id).not_ours(),
        from_clients={found.proof.charge_id for found in proofs if found.proof.charge_id},
    )
    links: dict[UUID, list[ChargeLink]] = defaultdict(list)
    for link in simple.repo.links(ids):
        links[link.charge_id].append(link)
    columns = (
        "Date",
        "Bank text",
        "Amount",
        "Currency",
        f"Amount in {simple.base.value}",
        "Status",
        "Receipt from",
    )
    return sheet([columns, *(_payment(charge, links[charge.id], known) for charge in charges)])


def _payment(charge: Charge, links: Sequence[ChargeLink], known: Known) -> list[str]:
    status, link = _status(charge, links, known)
    base = charge.base_amount_minor
    return [
        charge.posted_on.isoformat(),
        charge.description,
        Number(plain_amount(charge.amount_minor)),
        charge.currency,
        "" if base is None else Number(plain_amount(base)),
        status,
        (link.vendor_name or "") if link else "",
    ]


def _status(
    charge: Charge, links: Sequence[ChargeLink], known: Known
) -> tuple[str, ChargeLink | None]:
    confirmed = next((link for link in links if link.state == CONFIRMED), None)
    if charge.id in known.not_ours:
        return "Not ours", confirmed
    if charge.id in known.paid_back:
        return "Paid someone back", None
    if charge.id in known.from_clients:
        return "Client payment", None
    if confirmed is not None:
        saved = confirmed.document_status == APPROVED
        return "Has a receipt" if saved else "Receipt to check", confirmed
    if charge.id in known.counted:
        return "Counted without a receipt", None
    if links:
        return "Possible receipt found", links[0]
    return "No receipt" if charge.amount_minor > 0 else "Money in", None
