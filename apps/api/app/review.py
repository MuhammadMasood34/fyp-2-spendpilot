"""A receipt as the review panel shows it: the values, and how sure we are of each."""

from app.approvals import Approvals
from app.bank import Bank, is_cash
from app.bank_view import match_out
from app.context import OrgCaller
from app.domain.checks import Checked, Doubt
from app.domain.matching import AmountFit, Candidate, VendorFit
from app.domain.money import Currency, SignedMoney
from app.domain.vendors import similar_vendor
from app.models import Document, Receipt
from app.receipts import as_it_stands
from app.repositories.bank import CONFIRMED, PROPOSED, REJECTED
from app.repositories.receipts import (
    OPEN,
    OpenDocument,
    ReceiptRepository,
    VendorRepository,
)
from app.schemas import (
    FieldOut,
    FieldsOut,
    LineOut,
    MissingRate,
    Place,
    ReceiptMatch,
    ReceiptOut,
    VendorName,
)


def receipt_out(caller: OrgCaller, found: OpenDocument) -> ReceiptOut | None:
    receipt, reading = found.receipt, found.reading
    if receipt is None or reading is None:
        return None
    lines = ReceiptRepository(caller.session, caller.org_id, caller.sees_only).lines(receipt.id)
    checked = as_it_stands(receipt, found.vendor_name, lines, reading)
    values = checked.values
    currency = Currency(receipt.currency)

    def money(amount: int) -> SignedMoney:
        return SignedMoney(amount_minor=amount, currency=currency)

    vendor = (
        VendorName(id=receipt.vendor_id, name=values.vendor)
        if receipt.vendor_id and values.vendor
        else None
    )
    similar = None
    if vendor and found.document.status in OPEN and not checked.fields["vendor"].by_person:
        similar = _similar(caller, vendor)
    suggested = checked.sums.suggested_total_minor
    return ReceiptOut(
        id=receipt.id,
        version=receipt.version,
        kind=values.kind,
        vendor=vendor,
        similar_vendor=similar,
        issued_on=values.issued_on,
        currency=currency,
        total=money(values.total_minor) if values.total_minor is not None else None,
        tax=money(values.tax_minor),
        invoice_number=values.invoice_number,
        lines=[
            LineOut(
                text=line.text,
                amount=money(line.amount_minor) if line.amount_minor is not None else None,
            )
            for line in values.lines
        ],
        fields=_fields(checked, reading.confidence.get("boxes", {})),
        adds_up=checked.sums.adds_up,
        suggested_total=money(suggested) if suggested is not None else None,
    )


def receipt_match(caller: OrgCaller, receipt: Receipt, document: Document) -> ReceiptMatch:
    """The bank side of a receipt. A member sees a charge only once it is confirmed, because a
    proposal could still turn out to be somebody else's."""
    bank = Bank(caller.session, caller.org_id, caller.user.id, caller.currency, caller.rates)
    rows = bank.matches.of_receipt(receipt.id, CONFIRMED, PROPOSED, REJECTED)
    by_state = {match.state: (match, charge, account) for match, charge, account in rows}
    shown = by_state.get(CONFIRMED)
    waiting = shown is None and PROPOSED in by_state
    cash = shown is not None and is_cash(shown[1])
    if caller.sees_only is not None:
        return ReceiptMatch(
            match=match_out(*shown) if shown else None,
            waiting=waiting,
            missing_rate=None,
            turned_down=0,
            bank_has_charges=False,
            splitting=None,
            paid_in_cash=cash,
            cash_lookalike=None,
        )
    shown = shown or by_state.get(PROPOSED)
    facts = None if shown else bank.candidates_facts(receipt.id)
    # A receipt waiting for a rate gets one now if the service has it. Asked once an hour.
    if facts is not None and bank.fetch_rates_for([facts]):
        bank.run_matching()
        rows = bank.matches.of_receipt(receipt.id, CONFIRMED, PROPOSED, REJECTED)
        shown = next((row for row in rows if row[0].state == PROPOSED), None)
    near = [] if shown else bank.candidates(receipt.id)
    approvals = Approvals(caller, bank)
    return ReceiptMatch(
        match=match_out(*shown) if shown else None,
        waiting=waiting,
        missing_rate=_missing_rate(bank, receipt, near),
        turned_down=sum(match.state == REJECTED for match, _, _ in rows),
        bank_has_charges=bool(shown or near) or bank.charges.any(),
        splitting=approvals.panel(receipt, document),
        paid_in_cash=cash,
        cash_lookalike=approvals.lookalike(receipt.id) if cash else None,
    )


def _missing_rate(bank: Bank, receipt: Receipt, near: list[Candidate]) -> MissingRate | None:
    """The rate that keeps this receipt from being compared. Likely vendors come first."""
    blind = [item for item in near if item.reasons.amount is AmountFit.NO_RATE]
    likely = [item for item in blind if item.reasons.vendor is not VendorFit.DIFFERENT] or blind
    charge = bank.charges.get(likely[0].charge_id) if likely else None
    if charge is None:
        return None
    return MissingRate(
        base=Currency(receipt.currency), quote=Currency(charge.currency), dates=[charge.posted_on]
    )


def _fields(checked: Checked, boxes: dict[str, dict[str, int]]) -> FieldsOut:
    return FieldsOut(
        **{
            name: FieldOut(
                clear=field.clear,
                by_person=field.by_person,
                doubts=[] if field.clear else [Doubt(doubt) for doubt in field.doubts],
                evidence=field.evidence,
                place=Place(**boxes[name]) if name in boxes else None,
            )
            for name, field in checked.fields.items()
        }
    )


def _similar(caller: OrgCaller, vendor: VendorName) -> VendorName | None:
    """Probably the same vendor, spelled differently. A person decides."""
    vendors = VendorRepository(caller.session, caller.org_id).known(caller.sees_only)
    others = [known for known in vendors if known.id != vendor.id]
    found = similar_vendor(vendor.name, others)
    return VendorName(id=found.id, name=found.name) if found else None
