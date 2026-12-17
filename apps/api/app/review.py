"""A receipt as the review panel shows it: the values, and how sure we are of each."""

from app.context import OrgCaller
from app.domain.checks import Checked, Doubt
from app.domain.money import Currency, SignedMoney
from app.domain.vendors import similar_vendor
from app.receipts import as_it_stands
from app.repositories.receipts import (
    OPEN,
    OpenDocument,
    ReceiptRepository,
    VendorRepository,
)
from app.schemas import FieldOut, FieldsOut, LineOut, Place, ReceiptOut, VendorName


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
