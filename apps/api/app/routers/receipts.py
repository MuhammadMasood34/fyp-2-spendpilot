"""Correcting what was read."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query

from app.context import OrgCaller, OrgCallerDep
from app.domain.checks import ReadLine
from app.domain.draft import FieldName
from app.domain.money import Currency, SignedMoney
from app.errors import ApiError, not_found, stale
from app.models import Document, Receipt
from app.receipts import ReceiptBook, VendorChange
from app.repositories.receipts import (
    OPEN,
    DocumentRepository,
    ProjectNameRepository,
    ReceiptRepository,
    VendorRepository,
)
from app.routers.bank import bank_of
from app.routers.documents import document_out
from app.schemas import (
    DocumentOut,
    Page,
    ProjectName,
    ReceiptEdit,
    Role,
    VendorChoice,
    VendorCorrection,
    VendorName,
    VendorPreview,
)

router = APIRouter(tags=["receipts"])


@router.patch("/receipts/{receipt_id}")
def edit_receipt(receipt_id: UUID, body: ReceiptEdit, caller: OrgCallerDep) -> DocumentOut:
    book, document, receipt = _open(caller, receipt_id)
    _check_version(receipt, body.version)
    changes, touched = _changes(body, receipt)
    if changes:
        bank = bank_of(caller)
        moved = any(
            name in changes and getattr(receipt, name) != changes[name]
            for name in ("total_minor", "currency", "issued_on")
        )
        book.edit(document, receipt, changes, touched)
        if moved:
            bank.release(receipt.id)
        bank.run_matching()
    return document_out(caller, document.id)


@router.post("/receipts/{receipt_id}/vendor/preview")
def preview_vendor(receipt_id: UUID, body: VendorChoice, caller: OrgCallerDep) -> VendorPreview:
    """Say what a correction would change, before anything does."""
    book, _, receipt = _open(caller, receipt_id)
    plan = _plan(caller, book, receipt, body)
    return VendorPreview(
        vendor_name=plan.name,
        renames=plan.target_id is None and receipt.vendor_id is not None,
        # Members change only their own receipt, and may not learn how many others there are.
        other_receipts=plan.others if caller.role is Role.OWNER else 0,
    )


@router.post("/receipts/{receipt_id}/vendor")
def correct_vendor(receipt_id: UUID, body: VendorCorrection, caller: OrgCallerDep) -> DocumentOut:
    book, document, receipt = _open(caller, receipt_id)
    _check_version(receipt, body.version)
    plan = _plan(caller, book, receipt, body)
    if body.apply_to == "this":
        book.correct_vendor_here(document, receipt, plan)
        _match_again(caller)
        return document_out(caller, document.id)
    if caller.role is not Role.OWNER:
        raise ApiError(403, "no_permission", "Only an owner can change other receipts.")
    if body.other_receipts != plan.others:
        many = f"{plan.others} other receipt{'' if plan.others == 1 else 's'}"
        raise ApiError(
            409, "count_changed", f"This changes {many}. Check the number and confirm again."
        )
    book.correct_vendor_everywhere(document, receipt, plan)
    _match_again(caller)
    return document_out(caller, document.id)


@router.get("/vendors")
def list_vendors(
    caller: OrgCallerDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: str | None = None,
) -> Page[VendorName]:
    """Vendors on the receipts you can see."""
    rows, next_cursor = VendorRepository(caller.session, caller.org_id).in_use(
        only=caller.sees_only, limit=limit, cursor=cursor
    )
    return Page(
        items=[VendorName(id=row.id, name=row.name) for row in rows], next_cursor=next_cursor
    )


@router.get("/project-names")
def list_project_names(caller: OrgCallerDep) -> list[ProjectName]:
    """For choosing a project when adding a receipt. Never budgets, fees or spend."""
    names = ProjectNameRepository(caller.session, caller.org_id).active()
    return [ProjectName(id=project_id, name=name) for project_id, name in names]


def _match_again(caller: OrgCaller) -> None:
    """A vendor's name is part of every match."""
    bank = bank_of(caller)
    bank.follow_vendors()
    bank.run_matching()


def _open(caller: OrgCaller, receipt_id: UUID) -> tuple[ReceiptBook, Document, Receipt]:
    """Find a receipt this person may change, and make other changes wait."""
    book = ReceiptBook(caller.session, caller.org_id, caller.user.id)
    book.take_turns()
    only = caller.sees_only
    receipt = ReceiptRepository(caller.session, caller.org_id, only).get_for_update(receipt_id)
    if receipt is None:
        raise not_found("receipt")
    documents = DocumentRepository(caller.session, caller.org_id, only)
    document = documents.get_for_update(receipt.document_id)
    if document is None:
        raise not_found("receipt")
    if document.status not in OPEN:
        raise ApiError(409, "closed", "This receipt is finished, so it can't be changed.")
    return book, document, receipt


def _check_version(receipt: Receipt, version: int) -> None:
    if receipt.version != version:
        raise stale("receipt")


def _plan(
    caller: OrgCaller, book: ReceiptBook, receipt: Receipt, choice: VendorChoice
) -> VendorChange:
    visible = {vendor.id for vendor in book.vendors.known(caller.sees_only)}
    if choice.vendor_id is not None and choice.vendor_id not in visible:
        raise ApiError(422, "unknown_vendor", "Choose a vendor from the list.", "vendor_id")
    return book.plan_vendor(receipt, vendor_id=choice.vendor_id, name=choice.name)


def _changes(body: ReceiptEdit, receipt: Receipt) -> tuple[dict[str, Any], set[FieldName]]:
    """The new values, and which checked fields a person has now settled."""
    sent = body.model_fields_set
    changes: dict[str, Any] = {}
    touched: set[FieldName] = set()
    currency = body.currency or Currency(receipt.currency)

    def minor(money: SignedMoney, field: str) -> int:
        if money.currency != currency:
            raise ApiError(422, "wrong_currency", f"This receipt is in {currency}.", field)
        return money.amount_minor

    def needed[T](value: T | None, field: str) -> T:
        if value is None:
            raise ApiError(422, "invalid", "This is required.", field)
        return value

    if "issued_on" in sent:
        changes["issued_on"] = needed(body.issued_on, "issued_on")
        touched.add("issued_on")
    if "currency" in sent:
        changes["currency"] = needed(body.currency, "currency")
        touched.add("currency")
    if "total" in sent:
        changes["total_minor"] = minor(needed(body.total, "total"), "total")
        touched.add("total")
    if "tax" in sent:
        changes["tax_minor"] = minor(needed(body.tax, "tax"), "tax")
        touched.add("tax")
    if "invoice_number" in sent:
        changes["invoice_number"] = body.invoice_number or None
    if "lines" in sent:
        changes["lines"] = tuple(
            ReadLine(line.text, minor(line.amount, "lines") if line.amount else None)
            for line in needed(body.lines, "lines")
        )
    return changes, touched
