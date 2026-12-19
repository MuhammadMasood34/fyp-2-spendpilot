"""How a charge's cost is shared between projects: working it out, saving it, and suggesting one.

Every split is a new version, and only one version per charge is current. The database checks that
the current one adds up to the charge's booked amount and to 100%. Runs inside the caller's
transaction, so a split and its history are saved together.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app import audit
from app.domain.money import Currency, SignedMoney, show_money
from app.domain.project_lines import lines_by_project
from app.domain.splits import (
    WHOLE,
    Part,
    SplitError,
    by_amounts,
    by_shares,
    by_weights,
    equal,
)
from app.errors import ApiError, stale
from app.models import Charge, Project, Rule, SplitLine, SplitSet
from app.repositories.splits import (
    HeldLine,
    RuleRepository,
    SplitRepository,
    StatementRepository,
    Version,
)
from app.repositories.work import ProjectRepository
from app.schemas import (
    Billing,
    SplitIn,
    SplitLineOut,
    SplitMethod,
    SplitOut,
    SplitPanel,
    SplitPartIn,
    StatementRef,
    SuggestedSplit,
    SuggestionSource,
)

# The last approved splits of a vendor that must agree before they are suggested.
AGREEING = 3
CHOSEN = "Chosen by a person."
METHOD_WORDS = {
    "percentage": "with fixed shares",
    "equal": "in equal shares",
    "headcount": "by headcount",
    "by_line": "by the projects its lines name",
}


@dataclass(frozen=True)
class Worked:
    """A split worked out to exact amounts, ready to save or show."""

    method: SplitMethod
    projects: list[Project]
    parts: list[Part]
    billing: list[Billing]
    weights: list[int | None]


@dataclass(frozen=True)
class ReceiptSide:
    """What a suggestion may use from the receipt behind a charge."""

    vendor_id: UUID | None
    vendor_name: str | None
    lines: Sequence[tuple[str, int | None]]
    project_id: UUID | None  # chosen by whoever added it
    added_by: str | None


def held_message(held: HeldLine) -> str:
    month = held.statement.period.strftime("%B %Y")
    return (
        f"This split is on the issued client statement for {held.project_name}, {month}. "
        "Void that statement to free it."
    )


type Named = tuple[UUID, str]
"""A vendor's id and name."""


class SplitBook:
    """One organization's splits. actor_id is None when the app acts by itself."""

    def __init__(
        self, session: Session, org_id: UUID, actor_id: UUID | None, base: Currency
    ) -> None:
        self._session = session
        self._org_id = org_id
        self._actor_id = actor_id
        self._base = base
        self.splits = SplitRepository(session, org_id)
        self.statements = StatementRepository(session, org_id)
        self.rules = RuleRepository(session, org_id)
        self._projects: dict[UUID, Project] | None = None

    # Projects

    def projects(self) -> dict[UUID, Project]:
        """Every project, archived too, in the order they were made."""
        if self._projects is None:
            rows = ProjectRepository(self._session, self._org_id).in_order()
            self._projects = {project.id: project for project in rows}
        return self._projects

    def active(self) -> list[Project]:
        return [project for project in self.projects().values() if project.archived_at is None]

    def _default_billing(self, project: Project) -> Billing:
        if project.client_id is None:
            return Billing.INTERNAL
        return Billing(project.billing)

    # Working a split out

    def work_out(self, total: int, choice: SplitIn) -> Worked:
        """Exact amounts for a person's choice. Refuses anything that doesn't add up."""
        known = self.projects()
        seen: set[UUID] = set()
        for part in choice.parts:
            project = known.get(part.project_id)
            if project is None:
                raise ApiError(422, "unknown_project", "Choose one of your projects.", "split")
            if project.archived_at is not None:
                raise ApiError(
                    422, "archived_project", f"{project.name} is archived. Choose another.", "split"
                )
            if part.project_id in seen:
                raise ApiError(422, "invalid_split", "Each project can be chosen once.", "split")
            seen.add(part.project_id)
        order = list(known)
        given = sorted(choice.parts, key=lambda part: order.index(part.project_id))
        projects = [known[part.project_id] for part in given]
        weights: list[int | None] = [None] * len(given)
        try:
            match choice.method:
                case SplitMethod.PERCENTAGE:
                    parts = by_shares(total, [_needed(part.share_bp, "share") for part in given])
                case SplitMethod.AMOUNT:
                    parts = by_amounts(total, [self._amount(part) for part in given])
                case SplitMethod.EQUAL:
                    parts = equal(total, len(given))
                case SplitMethod.HEADCOUNT:
                    counts = [project.headcount or 0 for project in projects]
                    if not any(counts):
                        raise SplitError("Set the headcount of these projects first.")
                    parts = by_weights(total, counts)
                    weights = list(counts)
                case SplitMethod.BY_LINE:
                    weights = [_needed(part.weight, "weight") for part in given]
                    parts = by_weights(total, [weight or 0 for weight in weights])
        except SplitError as problem:
            raise ApiError(422, "invalid_split", str(problem), "split") from None
        billing = [
            self._billing(project, part) for project, part in zip(projects, given, strict=True)
        ]
        kept = [place for place, part in enumerate(parts) if part.share_bp or part.amount_minor]
        return Worked(
            choice.method,
            [projects[place] for place in kept],
            [parts[place] for place in kept],
            [billing[place] for place in kept],
            [weights[place] for place in kept],
        )

    def _amount(self, part: SplitPartIn) -> int:
        if part.amount is None:
            raise SplitError("Give every project an amount.")
        if part.amount.currency != self._base:
            raise SplitError(f"Use {self._base}, your organization's currency.")
        return part.amount.amount_minor

    def _billing(self, project: Project, part: SplitPartIn) -> Billing:
        """An internal project is always internal. Otherwise the project's setting, unless the
        person chose for this line."""
        if project.client_id is None:
            return Billing.INTERNAL
        return Billing(part.billing) if part.billing else self._default_billing(project)

    # Saving

    def save(
        self,
        charge: Charge,
        worked: Worked,
        *,
        based_on: int | None,
        reason: str,
        rule_id: UUID | None = None,
        action: str = "split.saved",
    ) -> SplitSet:
        current = self.splits.current_for_update(charge.id)
        if (current.version if current else None) != based_on:
            raise stale("split")
        before = self.refuse_if_held(current)
        if charge.base_amount_minor is None:
            raise ApiError(
                409, "waiting_for_rate", "This charge is waiting for a rate, so it can't be split."
            )
        if current is not None:
            self.splits.retire(current)
            self._session.flush()
        made = SplitSet(
            org_id=self._org_id,
            charge_id=charge.id,
            version=self.splits.next_version(charge.id),
            method=worked.method.value,
            rule_id=rule_id,
            reason=reason[:200],
            is_current=True,
        )
        self._session.add(made)
        self._session.flush()
        lines = [
            SplitLine(
                split_set_id=made.id,
                project_id=project.id,
                share_bp=part.share_bp,
                amount_minor=part.amount_minor,
                billing=billing.value,
            )
            for project, part, billing in zip(
                worked.projects, worked.parts, worked.billing, strict=True
            )
        ]
        self.splits.add_lines(lines)
        self._record(action, made.id, before, _snapshot(made, lines))
        return made

    def restore(self, charge: Charge, number: int, *, based_on: int | None) -> SplitSet:
        """Make an earlier version current again, as a new version, so the history only grows."""
        earlier = self.splits.version(charge.id, number)
        if earlier is None:
            raise ApiError(404, "not_found", "That version of the split doesn't exist.")
        if charge.base_amount_minor is None:
            raise ApiError(
                409, "waiting_for_rate", "This charge is waiting for a rate, so it can't be split."
            )
        worked = self._again(earlier, charge.base_amount_minor)
        return self.save(
            charge,
            worked,
            based_on=based_on,
            reason=earlier.split.reason,
            rule_id=earlier.split.rule_id,
            action="split.restored",
        )

    def follow(self, charge: Charge) -> None:
        """The charge's booked amount changed. Keep the same shares of the new amount."""
        current = self.splits.current(charge.id)
        if current is None:
            return
        if sum(line.amount_minor for line in current.lines) == charge.base_amount_minor:
            return
        if charge.base_amount_minor is None:
            raise ApiError(409, "waiting_for_rate", "This charge would be left without a value.")
        self.save(
            charge,
            self._again(current, charge.base_amount_minor),
            based_on=current.split.version,
            reason=current.split.reason,
            rule_id=current.split.rule_id,
            action="split.followed",
        )

    def _again(self, version: Version, total: int) -> Worked:
        """The same projects, shares and billing, worked out for another amount."""
        known = self.projects()
        if sum(line.amount_minor for line in version.lines) == total:
            # The same amount: keep the exact parts, which may be finer than the shares.
            parts = [Part(line.share_bp, line.amount_minor) for line in version.lines]
        else:
            parts = by_shares(total, [line.share_bp for line in version.lines])
        return Worked(
            SplitMethod(version.split.method),
            [known[line.project_id] for line in version.lines],
            parts,
            [Billing(line.billing) for line in version.lines],
            [None] * len(parts),
        )

    def refuse_if_held(self, current: SplitSet | Version | None) -> dict[str, Any] | None:
        """A split on an issued statement can't change. Returns the current split as history."""
        if current is None:
            return None
        found = current if isinstance(current, Version) else self.splits.current(current.charge_id)
        if found is None:
            return None
        held = self.statements.held(line.id for line in found.lines)
        if held:
            raise ApiError(409, "on_statement", held_message(held[0]))
        return _snapshot(found.split, found.lines)

    def retire_current(self, charge: Charge) -> SplitSet | None:
        """Leave the charge with no split, or with the version before, keeping every version."""
        current = self.splits.current_for_update(charge.id)
        if current is None:
            return None
        before = self.refuse_if_held(current)
        self.splits.retire(current)
        self._session.flush()
        self._record("split.retired", current.id, before, {**(before or {}), "is_current": False})
        return current

    def bring_back(self, split: SplitSet) -> None:
        self.splits.make_current(split)
        self._session.flush()
        found = self.splits.current(split.charge_id)
        assert found is not None  # noqa: S101 - it was just made current
        self._record("split.brought_back", split.id, None, _snapshot(found.split, found.lines))

    def remove_all(self, charge: Charge) -> None:
        """Only for a cash charge that is going away. The audit trail keeps every version."""
        versions = self.splits.versions(charge.id)
        lines = [line.id for version in versions for line in version.lines]
        held = self.statements.held(lines)
        if held:
            raise ApiError(409, "on_statement", held_message(held[0]))
        for statement_id, line_id in self.statements.forget_voided(lines):
            self._record(
                "statement.line_removed",
                statement_id,
                {"split_line_id": str(line_id)},
                None,
            )
        for version in versions:
            self._record("split.removed", version.split.id, _snapshot(version.split, version.lines))
        self.splits.delete_for_charge(charge.id)

    # Showing

    def out(self, version: Version) -> SplitOut:
        held = self.statements.held(line.id for line in version.lines)
        return SplitOut(
            version=version.split.version,
            method=SplitMethod(version.split.method),
            reason=version.split.reason,
            rule_id=version.split.rule_id,
            created_at=version.split.created_at,
            lines=[self._line_out(line) for line in version.lines],
            issued_on=(
                StatementRef(
                    id=held[0].statement.id,
                    project_id=held[0].statement.project_id,
                    project_name=held[0].project_name,
                    period=held[0].statement.period,
                )
                if held
                else None
            ),
        )

    def _line_out(self, line: SplitLine) -> SplitLineOut:
        project = self.projects()[line.project_id]
        return SplitLineOut(
            project_id=project.id,
            project_name=project.name,
            color_slot=project.color_slot,
            share_bp=line.share_bp,
            amount=self._money(line.amount_minor),
            billing=Billing(line.billing),
        )

    def lines_out(self, worked: Worked, total: int | None) -> list[SplitLineOut]:
        return [
            SplitLineOut(
                project_id=project.id,
                project_name=project.name,
                color_slot=project.color_slot,
                share_bp=part.share_bp,
                amount=self._money(part.amount_minor) if total is not None else None,
                billing=billing,
                weight=weight,
            )
            for project, part, billing, weight in zip(
                worked.projects, worked.parts, worked.billing, worked.weights, strict=True
            )
        ]

    def _money(self, amount: int) -> SignedMoney:
        return SignedMoney(amount_minor=amount, currency=self._base)

    def panel(
        self, charge: Charge, receipt: ReceiptSide | None, by_text: Named | None = None
    ) -> SplitPanel:
        """by_text: with no receipt, the vendor a person confirmed this bank text for."""
        current = self.splits.current(charge.id)
        booked = charge.base_amount_minor
        return SplitPanel(
            charge_id=charge.id,
            booked=self._money(booked) if booked is not None else None,
            current=self.out(current) if current else None,
            suggestion=None if current else self.suggest(charge, receipt, by_text),
        )

    # Suggesting

    def suggest(
        self, charge: Charge, receipt: ReceiptSide | None, by_text: Named | None = None
    ) -> SuggestedSplit | None:
        """Where a split could come from, in the order the owner chose. None means ask."""
        total = charge.base_amount_minor
        vendor_id = (receipt.vendor_id if receipt else None) or charge.vendor_id
        vendor = (receipt.vendor_name if receipt else None) or "this vendor"
        if vendor_id is None and by_text is not None:
            vendor_id, vendor = by_text
        lines = list(receipt.lines) if receipt else []
        for found in (
            self._from_rule(vendor_id, vendor, lines),
            self._from_only_project(),
            self._from_lines(lines),
            self._from_last_splits(vendor_id, vendor, charge.id),
            self._from_uploader(receipt),
            self._from_headcount(),
        ):
            if found is None:
                continue
            source, reason, method, rule_id, choice = found
            worked = self.work_out(WHOLE if total is None else total, choice)
            return SuggestedSplit(
                source=source,
                reason=reason,
                method=method,
                rule_id=rule_id,
                lines=self.lines_out(worked, total),
            )
        return None

    type _Found = tuple[SuggestionSource, str, SplitMethod, UUID | None, SplitIn] | None

    def suggest_for_receipt(
        self, receipt: ReceiptSide, besides: UUID
    ) -> tuple[SuggestionSource, SplitIn] | None:
        """Projects for a receipt before it has a bank payment: a rule, its lines, the last
        payment to the vendor, or the only project. Never headcount: then a person chooses."""
        vendor_id, vendor = receipt.vendor_id, receipt.vendor_name or "this vendor"
        lines = list(receipt.lines)
        for found in (
            self._from_rule(vendor_id, vendor, lines),
            self._from_only_project(),
            self._from_lines(lines),
            self._from_last_splits(vendor_id, vendor, besides),
            self._from_uploader(receipt),
        ):
            if found is not None:
                return found[0], found[4]
        return None

    def _from_rule(
        self, vendor_id: UUID | None, vendor: str, lines: list[tuple[str, int | None]]
    ) -> _Found:
        if vendor_id is None:
            return None
        for rule in self.rules.for_vendor(vendor_id):
            choice = self.rule_choice(rule, lines)
            if choice is not None:
                words = METHOD_WORDS[rule.split["method"]]
                reason = f"Your rule for {vendor} splits it {words}."
                return (SuggestionSource.RULE, reason, choice.method, rule.id, choice)
        return None

    def rule_choice(self, rule: Rule, lines: list[tuple[str, int | None]]) -> SplitIn | None:
        """What a rule says for this receipt, or None when it can't be used."""
        known = self.projects()
        stored = rule.split["parts"]
        ids = [UUID(part["project_id"]) for part in stored]
        if any(
            known.get(project_id) is None or known[project_id].archived_at for project_id in ids
        ):
            return None
        method = rule.split["method"]
        if method == "by_line":
            from_lines = self._from_lines(lines)
            if from_lines is not None:
                return from_lines[4]
            method = "percentage"
        if method == "headcount" and not any(known[project_id].headcount for project_id in ids):
            return None
        return SplitIn(
            method=SplitMethod(method),
            parts=[
                SplitPartIn(
                    project_id=UUID(part["project_id"]),
                    share_bp=part["share_bp"] if method == "percentage" else None,
                    billing=part.get("billing"),
                )
                for part in stored
            ],
        )

    def _from_lines(self, lines: list[tuple[str, int | None]]) -> _Found:
        active = self.active()
        internal = [project for project in active if project.client_id is None]
        found = lines_by_project(
            lines,
            [(project.id, project.name) for project in active],
            internal=internal[0].id if len(internal) == 1 else None,
        )
        if not found:
            return None
        reason = "Each line on the receipt names its project."
        named = {project for project, _ in found}
        if internal and internal[0].id in named and len(internal) == 1:
            names = lines_by_project(
                lines, [(project.id, project.name) for project in active], internal=None
            )
            if names is None:
                reason += f" Lines that name none go to {internal[0].name}."
        choice = SplitIn(
            method=SplitMethod.BY_LINE,
            parts=[SplitPartIn(project_id=project, weight=weight) for project, weight in found],
        )
        return (SuggestionSource.LINES, reason, SplitMethod.BY_LINE, None, choice)

    def _from_last_splits(self, vendor_id: UUID | None, vendor: str, besides: UUID) -> _Found:
        if vendor_id is None:
            return None
        recent = self.splits.recent_for_vendor(vendor_id, besides, AGREEING)
        if len(recent) < AGREEING:
            return None
        shapes = {
            tuple((line.project_id, line.share_bp, line.billing) for line in version.lines)
            for version in recent
        }
        if len(shapes) != 1:
            return None
        (shape,) = shapes
        known = self.projects()
        if any(known[project_id].archived_at for project_id, _, _ in shape):
            return None
        choice = SplitIn(
            method=SplitMethod.PERCENTAGE,
            parts=[
                SplitPartIn(
                    project_id=project_id,
                    share_bp=share,
                    billing=billing if billing != Billing.INTERNAL else None,
                )
                for project_id, share, billing in shape
            ],
        )
        reason = f"The last {AGREEING} {vendor} charges were split this way."
        return (SuggestionSource.LAST_SPLITS, reason, SplitMethod.PERCENTAGE, None, choice)

    def _from_uploader(self, receipt: ReceiptSide | None) -> _Found:
        if receipt is None or receipt.project_id is None:
            return None
        project = self.projects().get(receipt.project_id)
        if project is None or project.archived_at is not None:
            return None
        who = receipt.added_by or "Whoever added it"
        reason = f"{who} chose {project.name} when adding the receipt."
        choice = SplitIn(
            method=SplitMethod.PERCENTAGE,
            parts=[SplitPartIn(project_id=project.id, share_bp=WHOLE)],
        )
        return (SuggestionSource.UPLOADER, reason, SplitMethod.PERCENTAGE, None, choice)

    def _from_only_project(self) -> _Found:
        """With one project there is nothing to choose, and nothing to say about headcount."""
        active = self.active()
        if len(active) != 1:
            return None
        (project,) = active
        choice = SplitIn(
            method=SplitMethod.PERCENTAGE,
            parts=[SplitPartIn(project_id=project.id, share_bp=WHOLE)],
        )
        reason = f"All of this goes to {project.name}."
        return (SuggestionSource.ONLY_PROJECT, reason, SplitMethod.PERCENTAGE, None, choice)

    def _from_headcount(self) -> _Found:
        counted = [project for project in self.active() if project.headcount]
        if not counted:
            return None
        people = ", ".join(f"{project.name} {project.headcount}" for project in counted)
        reason = f"Nothing else says how, so it is shared by headcount: {people}."
        choice = SplitIn(
            method=SplitMethod.HEADCOUNT,
            parts=[SplitPartIn(project_id=project.id) for project in counted],
        )
        return (SuggestionSource.HEADCOUNT, reason, SplitMethod.HEADCOUNT, None, choice)

    # History

    def _record(
        self,
        action: str,
        entity_id: UUID,
        before: dict[str, Any] | None = None,
        after: dict[str, Any] | None = None,
    ) -> None:
        audit.record_many(
            self._session,
            org_id=self._org_id,
            actor_id=self._actor_id,
            action=action,
            changes=[(entity_id, before, after)],
        )


def _needed(value: int | None, what: str) -> int:
    if value is None:
        raise SplitError(f"Give every project a {what}.")
    return value


def _snapshot(split: SplitSet, lines: Sequence[SplitLine]) -> dict[str, Any]:
    return {
        **audit.snapshot(split),
        "lines": [
            {
                "project_id": str(line.project_id),
                "share_bp": line.share_bp,
                "amount_minor": line.amount_minor,
                "billing": line.billing,
            }
            for line in lines
        ],
    }


def describe(amount_minor: int, currency: Currency) -> str:
    return show_money(amount_minor, currency)
