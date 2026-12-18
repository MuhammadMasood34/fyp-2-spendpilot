"""Deciding which bank charge belongs to a receipt. A person decides every one."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from app.bank import Bank
from app.bank_view import candidate_reasons, charge_brief, match_out
from app.context import OrgCaller, OwnerDep
from app.domain.amounts import parse_amount
from app.domain.matching import Candidate
from app.errors import not_found, stale
from app.models import Charge, Document, Receipt
from app.receipts import ReceiptBook
from app.repositories.bank import CONFIRMED, REJECTED, ChargeRow, has_match, says
from app.repositories.receipts import DocumentRepository, ReceiptRepository
from app.routers.bank import bank_of
from app.routers.documents import document_out
from app.schemas import CandidateOut, Candidates, DocumentOut, MatchIn, MatchReject

router = APIRouter(tags=["matches"])

SHOWN = 8


@router.get("/receipts/{receipt_id}/candidates")
def list_candidates(
    receipt_id: UUID,
    caller: OwnerDep,
    q: Annotated[str, Query(max_length=100, description="Search every unmatched charge")] = "",
) -> Candidates:
    """Charges to choose from: the likeliest near the receipt's date, or what was searched for."""
    receipt = ReceiptRepository(caller.session, caller.org_id).get(receipt_id)
    if receipt is None:
        raise not_found("receipt")
    bank = bank_of(caller)
    rejected = bank.matches.of_receipt(receipt_id, REJECTED)
    hidden = {charge.id for _, charge, _ in rejected}
    if q.strip():
        where = [
            says(q.strip(), parse_amount(q)),
            ~has_match(CONFIRMED),
            Charge.import_id.is_not(None),  # never a cash charge
        ]
        rows, _ = bank.charges.listed(where, limit=SHOWN, cursor=None)
        found = bank.compare(receipt_id, [row.charge for row in rows])
        by_id = {row.charge.id: row for row in rows}
    else:
        found = [item for item in bank.candidates(receipt_id) if item.charge_id not in hidden]
        found = found[:SHOWN]
        by_id = _rows(bank, found)
    return Candidates(
        items=[
            CandidateOut(
                charge=charge_brief(by_id[item.charge_id].charge, by_id[item.charge_id].account),
                reasons=candidate_reasons(item, receipt.currency, by_id[item.charge_id].charge),
            )
            for item in found
            if item.charge_id in by_id
        ],
        turned_down=[match_out(*row) for row in rejected],
    )


@router.post("/matches")
def confirm_match(body: MatchIn, caller: OwnerDep) -> DocumentOut:
    """A person says that this charge paid for this receipt."""
    bank, document, receipt = _open(caller, body.receipt_id, body.version)
    book = ReceiptBook(caller.session, caller.org_id, caller.user.id)
    bank.confirm(receipt, book.current(receipt)[0], body.charge_id)
    bank.run_matching()
    return document_out(caller, document.id)


@router.post("/matches/reject")
def reject_matches(body: MatchReject, caller: OwnerDep) -> DocumentOut:
    """A person says that these charges don't belong to this receipt."""
    bank, document, receipt = _open(caller, body.receipt_id, body.version)
    bank.reject(receipt, body.charge_ids)
    bank.run_matching()
    return document_out(caller, document.id)


@router.post("/matches/{match_id}/undo")
def undo_match(match_id: UUID, caller: OwnerDep) -> DocumentOut:
    """Take back a confirmed or turned down match. Both are kept in the history."""
    bank = bank_of(caller)
    bank.take_turns()
    match = bank.matches.get_for_update(match_id)
    if match is None:
        raise not_found("match")
    receipt = ReceiptRepository(caller.session, caller.org_id).get(match.receipt_id)
    if receipt is None:
        raise not_found("receipt")
    bank.undo(match)
    bank.run_matching()
    return document_out(caller, receipt.document_id)


def _rows(bank: Bank, found: list[Candidate]) -> dict[UUID, ChargeRow]:
    if not found:
        return {}
    ids = [item.charge_id for item in found]
    rows, _ = bank.charges.listed([Charge.id.in_(ids)], limit=len(ids), cursor=None)
    return {row.charge.id: row for row in rows}


def _open(caller: OrgCaller, receipt_id: UUID, version: int) -> tuple[Bank, Document, Receipt]:
    bank = bank_of(caller)
    bank.take_turns()
    receipt = ReceiptRepository(caller.session, caller.org_id).get_for_update(receipt_id)
    if receipt is None:
        raise not_found("receipt")
    document = DocumentRepository(caller.session, caller.org_id).get_for_update(receipt.document_id)
    if document is None:
        raise not_found("receipt")
    if receipt.version != version:
        raise stale("receipt")
    return bank, document, receipt
