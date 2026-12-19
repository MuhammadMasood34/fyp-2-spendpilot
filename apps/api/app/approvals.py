"""Approving a receipt: its confirmed match, its split and its status, saved together.

A person approves every receipt. A rule only fills in a split. Undo puts back what was there before,
and the history keeps both.
"""

from typing import Any
from uuid import UUID

from app import audit
from app.bank import APPROVED, Bank, history_of, is_cash, is_waiting
from app.bank_view import charge_brief
from app.context import OrgCaller
from app.domain.matching import vendor_of_text
from app.domain.money import SignedMoney
from app.errors import ApiError, not_found
from app.models import Charge, Document, Receipt, Rule
from app.receipts import ReceiptBook
from app.repositories.bank import CONFIRMED, AccountRepository
from app.repositories.receipts import DocumentRepository
from app.repositories.splits import last_event
from app.schemas import (
    Approval,
    ApproveIn,
    ChargeBrief,
    RuleSplitIn,
    SplitIn,
    SplitMethod,
    SplitPanel,
    SplitPartIn,
)
from app.splits import Named, ReceiptSide, SplitBook

APPROVED_ACTION = "document.approved"


class Approvals:
    def __init__(self, caller: OrgCaller, bank: Bank | None = None) -> None:
        self._caller = caller
        self._session = caller.session
        self._org_id = caller.org_id
        self.bank = bank or Bank(
            caller.session, caller.org_id, caller.user.id, caller.currency, caller.rates
        )
        self.splits: SplitBook = self.bank.splits
        self.book = ReceiptBook(caller.session, caller.org_id, caller.user.id)

    # What a receipt brings to a suggestion

    def receipt_side(self, receipt: Receipt, document: Document) -> ReceiptSide:
        vendor = self.book.vendors.get(receipt.vendor_id) if receipt.vendor_id else None
        lines = self.book.receipts.lines(receipt.id)
        opened = DocumentRepository(self._session, self._org_id).opened(document.id)
        who = opened.added_by if opened else None
        return ReceiptSide(
            vendor_id=receipt.vendor_id,
            vendor_name=vendor.name if vendor else None,
            lines=[(line.text, line.amount_minor) for line in lines],
            project_id=document.project_id,
            added_by=who,
        )

    def side_of_charge(self, charge: Charge) -> ReceiptSide | None:
        """The confirmed receipt behind a charge, for suggesting its split."""
        rows = self.bank.matches.of_charges([charge.id]).get(charge.id, [])
        confirmed = [row for row in rows if row.match.state == CONFIRMED]
        if not confirmed:
            return None
        receipt = self.book.receipts.get(confirmed[0].match.receipt_id)
        document = self.book.documents.get(confirmed[0].document_id)
        if receipt is None or document is None:
            return None
        return self.receipt_side(receipt, document)

    def by_text(self, charge: Charge) -> Named | None:
        """With no receipt, the one vendor a person confirmed this charge's bank text for."""
        if charge.vendor_id is not None or is_cash(charge):
            return None
        vendor_id = vendor_of_text(history_of(self.bank.matches.confirmed()), charge.description)
        vendor = self.book.vendors.get(vendor_id) if vendor_id else None
        return (vendor.id, vendor.name) if vendor else None

    def vendor_of_charge(self, charge: Charge) -> UUID | None:
        """From its receipt, otherwise from bank text a person confirmed."""
        if charge.vendor_id is not None:
            return charge.vendor_id
        found = self.by_text(charge)
        return found[0] if found else None

    def charge_panel(self, charge: Charge) -> SplitPanel:
        """The split of a charge, as the drawer shows it."""
        side = self.side_of_charge(charge)
        return self.splits.panel(charge, side, None if side else self.by_text(charge))

    def panel(self, receipt: Receipt, document: Document) -> SplitPanel | None:
        """The split of the receipt's confirmed or proposed charge."""
        rows = self.bank.matches.of_receipt(receipt.id, CONFIRMED)
        rows = rows or self.bank.matches.of_receipt(receipt.id, "proposed")
        if not rows:
            return None
        return self.splits.panel(rows[0][1], self.receipt_side(receipt, document))

    # Approving

    def approve(self, document: Document, receipt: Receipt, body: ApproveIn) -> None:
        if document.status == APPROVED:
            raise ApiError(409, "approved", "This receipt is already approved.")
        checked = self.book.current(receipt)[0]
        confirmed = self.bank.matches.of_receipt(receipt.id, CONFIRMED)
        confirmed_here = False
        if confirmed:
            if confirmed[0][1].id != body.charge_id:
                raise ApiError(
                    409,
                    "already_matched",
                    "This receipt is confirmed to another charge. Undo that first.",
                )
        else:
            self.bank.confirm(receipt, checked, body.charge_id)
            confirmed_here = True
        charge = self.bank.charges.get_for_update(body.charge_id)
        if charge is None:
            raise not_found("charge")
        if charge.base_amount_minor is None:
            raise ApiError(
                409,
                "waiting_for_rate",
                f"Add the {charge.currency} rate for {charge.posted_on} first. "
                "Until then this charge has no value to split.",
            )
        current = self.splits.splits.current(charge.id)
        before_version = current.split.version if current else None
        if body.split is not None:
            worked = self.splits.work_out(charge.base_amount_minor, body.split)
            rule_id = self.rule_behind(body.split, receipt.vendor_id)
            self.splits.save(
                charge,
                worked,
                based_on=before_version,
                reason=body.reason or self._reason_for(receipt, document, rule_id),
                rule_id=rule_id,
            )
        elif current is None:
            raise ApiError(422, "no_split", "Choose how to split this charge.", "split")
        if body.always:
            split = body.split or self._as_choice(charge)
            self.always(receipt, split)
        after_split = self.splits.splits.current(charge.id)
        assert after_split is not None  # noqa: S101 - saved or kept above
        before = audit.snapshot(document)
        document.status = APPROVED
        self._session.flush()
        self.book.record(
            APPROVED_ACTION,
            document.id,
            before,
            {
                **audit.snapshot(document),
                "receipt_id": str(receipt.id),
                "charge_id": str(charge.id),
                "split_version": after_split.split.version,
                "split_before": before_version,
                "confirmed_here": confirmed_here,
            },
        )

    def _reason_for(self, receipt: Receipt, document: Document, rule_id: UUID | None) -> str:
        """The suggestion's own words when a person kept it, otherwise that a person chose."""
        if rule_id is not None:
            return "From your rule, approved by a person."
        return "Chosen by a person when approving."

    def rule_behind(self, split: SplitIn, vendor_id: UUID | None) -> UUID | None:
        """The vendor's rule that suggested exactly this split, if a person kept it."""
        if vendor_id is None:
            return None
        for rule in self.splits.rules.for_vendor(vendor_id):
            ids = [part["project_id"] for part in rule.split["parts"]]
            if ids == [str(part.project_id) for part in split.parts]:
                return rule.id
        return None

    def _as_choice(self, charge: Charge) -> SplitIn:
        current = self.splits.splits.current(charge.id)
        assert current is not None  # noqa: S101
        return SplitIn(
            method=SplitMethod.PERCENTAGE,
            parts=[
                SplitPartIn(project_id=line.project_id, share_bp=line.share_bp)
                for line in current.lines
            ],
        )

    def always(self, receipt: Receipt, split: SplitIn) -> Rule:
        """ "Always split this vendor this way": the vendor's rule, made or changed."""
        if receipt.vendor_id is None:
            raise ApiError(
                422,
                "no_vendor",
                "Set the receipt's vendor first, so the rule knows whom it is for.",
            )
        stored = self.rule_split(split)
        existing = self.splits.rules.for_vendor(receipt.vendor_id, enabled_only=False)
        if existing:
            rule = existing[0]
            before = audit.snapshot(rule)
            rule.split, rule.enabled = stored, True
            rule.version += 1
            self._session.flush()
            self.book.record("rule.updated", rule.id, before, audit.snapshot(rule))
            return rule
        rule = self.splits.rules.add(
            Rule(
                conditions={"vendor_id": str(receipt.vendor_id)},
                split=stored,
                enabled=True,
                priority=0,
                version=1,
            )
        )
        self.book.record("rule.created", rule.id, after=audit.snapshot(rule))
        return rule

    def rule_split(self, split: SplitIn | RuleSplitIn) -> dict[str, Any]:
        """What a rule keeps: projects and shares. An amount split keeps its shares, because the
        next charge has another amount. Equal and headcount keep only the projects, and work the
        shares out again for each charge."""
        method = SplitMethod(split.method)
        choice = SplitIn(method=method, parts=split.parts)
        worked = self.splits.work_out(_total_for(choice), choice)
        billing = {part.project_id: part.billing for part in split.parts}
        keeps_shares = method in (SplitMethod.PERCENTAGE, SplitMethod.AMOUNT, SplitMethod.BY_LINE)
        parts: list[dict[str, Any]] = []
        for project, part in zip(worked.projects, worked.parts, strict=True):
            stored: dict[str, Any] = {
                "project_id": str(project.id),
                "share_bp": part.share_bp if keeps_shares else None,
            }
            if billing.get(project.id):
                stored["billing"] = billing[project.id]
            parts.append(stored)
        kept = {
            SplitMethod.AMOUNT: "percentage",
            SplitMethod.PERCENTAGE: "percentage",
        }.get(method, method.value)
        return {"method": kept, "parts": parts}

    # Moving to the bank payment

    def move_to_bank(self, document: Document, receipt: Receipt, charge_id: UUID) -> Charge:
        """A receipt saved before its statement arrived moves to its real bank payment.

        The bank payment becomes the booked cost, with the same projects and shares, so the cost
        is counted once. The waiting booking, its match and its split go, and the history keeps
        them. Everything happens in the caller's transaction.
        """
        if document.status != APPROVED:
            raise ApiError(409, "not_approved", "Save this receipt first.")
        rows = self.bank.matches.of_receipt(receipt.id, CONFIRMED)
        waiting = [row for row in rows if is_waiting(row[1])]
        if not waiting:
            raise ApiError(409, "not_waiting", "This receipt already has its bank payment.")
        old_charge = waiting[0][1]
        current = self.splits.splits.current(old_charge.id)
        if current is None:
            raise ApiError(409, "no_split", "This receipt has no projects yet.")
        self.splits.refuse_if_held(current)
        shares = [(line.project_id, line.share_bp) for line in current.lines]
        method = current.split.method
        self.bank.undo_cash(receipt.id, moving=True)
        checked = self.book.current(receipt)[0]
        self.bank.confirm(receipt, checked, charge_id, moving=True)
        charge = self.bank.charges.get_for_update(charge_id)
        if charge is None:
            raise not_found("charge")
        if charge.base_amount_minor is None:
            raise ApiError(409, "waiting_for_rate", "This bank payment has no value yet.")
        before_split = self.splits.splits.current(charge.id)
        choice = SplitIn(
            method=SplitMethod.EQUAL if method == SplitMethod.EQUAL else SplitMethod.PERCENTAGE,
            parts=[SplitPartIn(project_id=project, share_bp=share) for project, share in shares],
        )
        self.splits.save(
            charge,
            self.splits.work_out(charge.base_amount_minor, choice),
            based_on=before_split.split.version if before_split else None,
            reason="Moved from the saved receipt to its bank payment.",
            rule_id=None,
        )
        after_split = self.splits.splits.current(charge.id)
        assert after_split is not None  # noqa: S101 - saved above
        self.book.record(
            APPROVED_ACTION,
            document.id,
            audit.snapshot(document),
            {
                **audit.snapshot(document),
                "receipt_id": str(receipt.id),
                "charge_id": str(charge.id),
                "split_version": after_split.split.version,
                "split_before": before_split.split.version if before_split else None,
                "confirmed_here": True,
                "moved_from": str(old_charge.id),
            },
        )
        return charge

    # Undoing

    def undo(self, document: Document, receipt: Receipt) -> None:
        if document.status != APPROVED:
            raise ApiError(409, "not_approved", "This receipt isn't approved.")
        event = last_event(self._session, self._org_id, document.id, APPROVED_ACTION)
        if event is None or event.after is None:
            raise ApiError(409, "not_approved", "This receipt's approval can't be found.")
        approved = event.after
        charge = self.bank.charges.get_for_update(UUID(approved["charge_id"]))
        if charge is None:
            raise not_found("charge")
        current = self.splits.splits.current(charge.id)
        if current is not None and current.split.version == approved["split_version"]:
            if approved["split_before"] != approved["split_version"]:
                self.splits.retire_current(charge)
                earlier = approved["split_before"]
                if earlier is not None:
                    found = self.splits.splits.version(charge.id, earlier)
                    if found is not None:
                        self.splits.bring_back(found.split)
        else:
            self.splits.refuse_if_held(current)
        before = audit.snapshot(document)
        self.book.settle(document, receipt, self.book.current(receipt)[0])
        self.book.record("document.approval_undone", document.id, before, audit.snapshot(document))
        if approved["confirmed_here"] and not is_cash(charge):
            matches = self.bank.matches.of_receipt(receipt.id, CONFIRMED)
            for match, _, _ in matches:
                if match.charge_id == charge.id:
                    self.bank.undo(match)

    # Showing

    def approval_out(self, document: Document, receipt: Receipt) -> Approval | None:
        if document.status != APPROVED:
            return None
        rows = self.bank.matches.of_receipt(receipt.id, CONFIRMED)
        if not rows:
            return None
        _, charge, account = rows[0]
        if self._caller.sees_only is not None:
            # A member sees that it was approved, and the charge, but not the split.
            return Approval(
                charge=charge_brief(charge, account),
                booked=_booked(charge, self._caller),
                split=None,
            )
        current = self.splits.splits.current(charge.id)
        return Approval(
            charge=charge_brief(charge, account),
            booked=_booked(charge, self._caller),
            split=self.splits.out(current) if current else None,
        )

    def lookalike(self, receipt_id: UUID) -> ChargeBrief | None:
        found = self.bank.lookalike_for_cash(receipt_id)
        if found is None:
            return None
        account = AccountRepository(self._session, self._org_id).get(found.account_id)
        assert account is not None  # noqa: S101
        return charge_brief(found, account)


def _booked(charge: Charge, caller: OrgCaller) -> SignedMoney:
    return SignedMoney(amount_minor=charge.base_amount_minor or 0, currency=caller.currency)


def _total_for(choice: SplitIn) -> int:
    """Any total works for finding shares, as long as amounts are given for an amount split."""
    if choice.method is SplitMethod.AMOUNT:
        return sum(part.amount.amount_minor for part in choice.parts if part.amount)
    return 10_000_000
