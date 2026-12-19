"""Approving receipts, paying in cash, and splitting charges between projects. Owners only."""

from uuid import UUID

from fastapi import APIRouter

from app.approvals import Approvals
from app.bank import Bank
from app.context import OrgCaller, OwnerDep
from app.errors import ApiError, not_found, stale
from app.models import Charge, Document, Receipt
from app.repositories.receipts import OPEN, DocumentRepository, ReceiptRepository
from app.routers.bank import bank_of
from app.routers.documents import document_out
from app.schemas import (
    ApproveIn,
    DocumentOut,
    ReceiptVersion,
    SplitHistory,
    SplitPanel,
    SplitPreview,
    SplitPreviewIn,
    SplitRestore,
    SplitSave,
)

router = APIRouter(tags=["splits"])


# Approving


@router.post("/receipts/{receipt_id}/approve")
def approve_receipt(receipt_id: UUID, body: ApproveIn, caller: OwnerDep) -> DocumentOut:
    """Confirm the match, save the split and approve, in one go. A person always presses it."""
    approvals, document, receipt = _open(caller, receipt_id, body.version)
    if document.status not in OPEN:
        raise ApiError(409, "closed", "This receipt is finished, so it can't be approved.")
    checked = approvals.book.current(receipt)[0]
    if checked.unsure or approvals.book.suspected_duplicate(document):
        raise ApiError(
            409, "not_ready", "Check the highlighted fields and any possible duplicate first."
        )
    approvals.approve(document, receipt, body)
    _bump(receipt)
    approvals.bank.run_matching()
    return document_out(caller, document.id)


@router.post("/receipts/{receipt_id}/approve/undo")
def undo_approval(receipt_id: UUID, body: ReceiptVersion, caller: OwnerDep) -> DocumentOut:
    """Back to waiting for review, with the split and match as they were before approving."""
    approvals, document, receipt = _open(caller, receipt_id, body.version)
    approvals.undo(document, receipt)
    _bump(receipt)
    approvals.bank.run_matching()
    return document_out(caller, document.id)


# Cash


@router.post("/receipts/{receipt_id}/cash")
def mark_paid_in_cash(receipt_id: UUID, body: ReceiptVersion, caller: OwnerDep) -> DocumentOut:
    """Book the receipt from its own total, on the Cash account. Pressing it twice changes
    nothing more."""
    approvals, document, receipt = _open(caller, receipt_id, body.version, allow_stale=True)
    if document.status not in OPEN:
        raise ApiError(409, "closed", "This receipt is finished, so it can't be changed.")
    charge_before = approvals.bank.matches.of_receipt(receipt.id, "confirmed")
    if receipt.version != body.version and not charge_before:
        raise stale("receipt")
    approvals.bank.mark_cash(receipt, approvals.book.current(receipt)[0])
    if not charge_before:
        _bump(receipt)
    approvals.bank.run_matching()
    return document_out(caller, document.id)


@router.post("/receipts/{receipt_id}/cash/undo")
def undo_paid_in_cash(receipt_id: UUID, body: ReceiptVersion, caller: OwnerDep) -> DocumentOut:
    """Remove the cash charge and its split. The history keeps them."""
    approvals, document, receipt = _open(caller, receipt_id, body.version)
    approvals.bank.undo_cash(receipt.id)
    _bump(receipt)
    approvals.bank.run_matching()
    return document_out(caller, document.id)


# Splits


@router.get("/charges/{charge_id}/split")
def get_split(charge_id: UUID, caller: OwnerDep) -> SplitPanel:
    bank = bank_of(caller)
    charge = _charge(bank, charge_id)
    return _panel(caller, bank, charge)


@router.put("/charges/{charge_id}/split")
def save_split(charge_id: UUID, body: SplitSave, caller: OwnerDep) -> SplitPanel:
    """A new version of the split. Every earlier one is kept."""
    bank = bank_of(caller)
    bank.take_turns()
    charge = _charge(bank, charge_id, for_update=True)
    if charge.base_amount_minor is None:
        raise ApiError(
            409, "waiting_for_rate", "This charge is waiting for a rate, so it can't be split."
        )
    worked = bank.splits.work_out(charge.base_amount_minor, body.split)
    approvals = Approvals(caller, bank)
    rule_id = approvals.rule_behind(body.split, approvals.vendor_of_charge(charge))
    kept = "From your rule, saved by a person." if rule_id else "Chosen by a person."
    bank.splits.save(
        charge, worked, based_on=body.based_on, reason=body.reason or kept, rule_id=rule_id
    )
    return approvals.charge_panel(charge)


@router.post("/charges/{charge_id}/split/restore")
def restore_split(charge_id: UUID, body: SplitRestore, caller: OwnerDep) -> SplitPanel:
    """Make an earlier version current again, as a new version."""
    bank = bank_of(caller)
    bank.take_turns()
    charge = _charge(bank, charge_id, for_update=True)
    bank.splits.restore(charge, body.version, based_on=body.based_on)
    return _panel(caller, bank, charge)


@router.get("/charges/{charge_id}/split-history")
def split_history(charge_id: UUID, caller: OwnerDep) -> SplitHistory:
    bank = bank_of(caller)
    charge = _charge(bank, charge_id)
    return SplitHistory(
        versions=[bank.splits.out(version) for version in bank.splits.splits.versions(charge.id)]
    )


@router.post("/splits/preview")
def preview_split(body: SplitPreviewIn, caller: OwnerDep) -> SplitPreview:
    """The exact amounts a choice gives, before it is saved. Nothing is saved."""
    bank = bank_of(caller)
    charge = _charge(bank, body.charge_id)
    total = charge.base_amount_minor
    worked = bank.splits.work_out(10_000 if total is None else total, body.split)
    return SplitPreview(lines=bank.splits.lines_out(worked, total))


def _panel(caller: OrgCaller, bank: Bank, charge: Charge) -> SplitPanel:
    return Approvals(caller, bank).charge_panel(charge)


def _charge(bank: Bank, charge_id: UUID, *, for_update: bool = False) -> Charge:
    charge = bank.charges.get_for_update(charge_id) if for_update else bank.charges.get(charge_id)
    if charge is None:
        raise not_found("charge")
    return charge


def _open(
    caller: OrgCaller, receipt_id: UUID, version: int, *, allow_stale: bool = False
) -> tuple[Approvals, Document, Receipt]:
    approvals = Approvals(caller)
    bank = approvals.bank
    bank.take_turns(also=bank.valuing(bank.candidates_facts(receipt_id)))
    receipt = ReceiptRepository(caller.session, caller.org_id).get_for_update(receipt_id)
    if receipt is None:
        raise not_found("receipt")
    document = DocumentRepository(caller.session, caller.org_id).get_for_update(receipt.document_id)
    if document is None:
        raise not_found("receipt")
    if receipt.version != version and not allow_stale:
        raise stale("receipt")
    return approvals, document, receipt


def _bump(receipt: Receipt) -> None:
    """Whatever was on screen is now out of date."""
    receipt.version += 1
