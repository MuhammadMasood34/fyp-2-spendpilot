"""Rules that fill in a split for the next charge from a vendor. A person still approves. Owners
only."""

from uuid import UUID

from fastapi import APIRouter, Response

from app import audit
from app.approvals import Approvals
from app.bank import history_of
from app.bank_view import charge_brief
from app.context import OrgCaller, OwnerDep
from app.domain.matching import vendor_of_text
from app.domain.splits import WHOLE
from app.errors import ApiError, not_found, stale
from app.models import Rule, Vendor
from app.repositories.receipts import VendorRepository
from app.schemas import (
    RuleEdit,
    RuleIn,
    RuleOut,
    RulePart,
    RulePreview,
    SplitIn,
    SplitMethod,
    SplitPartIn,
    VendorFacts,
    VendorMonthly,
    VendorName,
)

router = APIRouter(tags=["rules"])

PREVIEWED = 20
SCANNED = 500  # charges with no receipt whose bank text is read for the preview


@router.get("/rules")
def list_rules(caller: OwnerDep) -> list[RuleOut]:
    approvals = Approvals(caller)
    rules = approvals.splits.rules.in_order()
    vendors = _vendors(caller)
    return [_out(approvals, rule, vendors) for rule in rules]


@router.post("/rules", status_code=201)
def create_rule(body: RuleIn, caller: OwnerDep, response: Response) -> RuleOut:
    approvals = Approvals(caller)
    approvals.bank.take_turns()
    vendors = _vendors(caller)
    if body.vendor_id not in vendors:
        raise ApiError(422, "unknown_vendor", "Choose one of your vendors.", "vendor_id")
    if approvals.splits.rules.for_vendor(body.vendor_id, enabled_only=False):
        raise ApiError(
            409,
            "rule_exists",
            f"There is already a rule for {vendors[body.vendor_id].name}. Change that one.",
        )
    rule = approvals.splits.rules.add(
        Rule(
            conditions={"vendor_id": str(body.vendor_id)},
            split=approvals.rule_split(body.split),
            enabled=True,
            priority=0,
            version=1,
        )
    )
    approvals.book.record("rule.created", rule.id, after=audit.snapshot(rule))
    response.status_code = 201
    return _out(approvals, rule, vendors)


@router.patch("/rules/{rule_id}")
def edit_rule(rule_id: UUID, body: RuleEdit, caller: OwnerDep) -> RuleOut:
    approvals = Approvals(caller)
    approvals.bank.take_turns()
    rule = approvals.splits.rules.get_for_update(rule_id)
    if rule is None:
        raise not_found("rule")
    if rule.version != body.version:
        raise stale("rule")
    before = audit.snapshot(rule)
    if body.enabled is not None:
        rule.enabled = body.enabled
    if body.split is not None:
        rule.split = approvals.rule_split(body.split)
    if audit.snapshot(rule) != before:
        rule.version += 1
        caller.session.flush()
        action = "rule.updated"
        if body.split is None and body.enabled is not None:
            action = "rule.turned_on" if body.enabled else "rule.turned_off"
        approvals.book.record(action, rule.id, before, audit.snapshot(rule))
    return _out(approvals, rule, _vendors(caller))


@router.post("/rules/{rule_id}/preview")
def preview_rule(rule_id: UUID, caller: OwnerDep) -> RulePreview:
    """The charges from this vendor that have no split yet, which the rule would fill in."""
    approvals = Approvals(caller)
    rule = approvals.splits.rules.get(rule_id)
    if rule is None:
        raise not_found("rule")
    vendor_id = UUID(rule.conditions["vendor_id"])
    rows = approvals.splits.rules.unsplit_charges(vendor_id, PREVIEWED)
    history = history_of(approvals.bank.matches.confirmed())
    rows += [
        (charge, account)
        for charge, account in approvals.splits.rules.unsplit_without_vendor(SCANNED)
        if vendor_of_text(history, charge.description) == vendor_id
    ]
    rows = sorted(rows, key=lambda row: (row[0].posted_on, str(row[0].id)), reverse=True)
    rows = rows[:PREVIEWED]
    choice = approvals.splits.rule_choice(rule, [])
    lines = []
    if choice is not None:
        worked = approvals.splits.work_out(WHOLE, choice)
        lines = approvals.splits.lines_out(worked, None)
    return RulePreview(
        charges=[charge_brief(charge, account) for charge, account in rows], lines=lines
    )


# Vendors the forecast counts as monthly


@router.get("/rules/vendors")
def list_rule_vendors(caller: OwnerDep) -> list[VendorFacts]:
    """Every vendor, to choose in a rule or to mark as monthly."""
    return [_vendor(vendor) for vendor in _vendors(caller).values()]


@router.patch("/vendors/{vendor_id}/monthly")
def mark_monthly(vendor_id: UUID, body: VendorMonthly, caller: OwnerDep) -> VendorFacts:
    vendors = VendorRepository(caller.session, caller.org_id)
    vendor = vendors.get_for_update(vendor_id)
    if vendor is None:
        raise not_found("vendor")
    if vendor.version != body.version:
        raise stale("vendor")
    if vendor.monthly != body.monthly:
        before = audit.snapshot(vendor)
        vendor.monthly = body.monthly
        vendor.version += 1
        caller.session.flush()
        audit.record(
            caller.session,
            org_id=caller.org_id,
            actor_id=caller.user.id,
            action="vendor.monthly_changed",
            entity_id=vendor.id,
            before=before,
            after=audit.snapshot(vendor),
        )
    return _vendor(vendor)


def _vendor(vendor: Vendor) -> VendorFacts:
    return VendorFacts(
        id=vendor.id, name=vendor.name, monthly=vendor.monthly, version=vendor.version
    )


def _vendors(caller: OrgCaller) -> dict[UUID, Vendor]:
    vendors = Approvals(caller).splits.rules.vendors()
    return {vendor.id: vendor for vendor in vendors}


def _out(approvals: Approvals, rule: Rule, vendors: dict[UUID, Vendor]) -> RuleOut:
    projects = approvals.splits.projects()
    vendor = vendors.get(UUID(rule.conditions["vendor_id"]))
    method = rule.split["method"]
    shares: list[int] = [part.get("share_bp") or 0 for part in rule.split["parts"]]
    if method in ("equal", "headcount"):
        choice = SplitIn(
            method=SplitMethod(method),
            parts=[
                SplitPartIn(project_id=UUID(part["project_id"])) for part in rule.split["parts"]
            ],
        )
        try:
            worked = approvals.splits.work_out(WHOLE, choice)
            by_project = {
                project.id: part.share_bp
                for project, part in zip(worked.projects, worked.parts, strict=True)
            }
            shares = [by_project.get(UUID(part["project_id"]), 0) for part in rule.split["parts"]]
        except ApiError:
            shares = [0 for _ in rule.split["parts"]]
    parts = []
    for part, share in zip(rule.split["parts"], shares, strict=True):
        project = projects.get(UUID(part["project_id"]))
        parts.append(
            RulePart(
                project_id=UUID(part["project_id"]),
                project_name=project.name if project else "A removed project",
                color_slot=project.color_slot if project else None,
                share_bp=share,
                archived=project is None or project.archived_at is not None,
            )
        )
    return RuleOut(
        id=rule.id,
        vendor=VendorName(id=vendor.id, name=vendor.name)
        if vendor
        else VendorName(id=UUID(rule.conditions["vendor_id"]), name="Unknown vendor"),
        method=method,
        parts=parts,
        enabled=rule.enabled,
        usable=not any(part.archived for part in parts),
        version=rule.version,
    )
