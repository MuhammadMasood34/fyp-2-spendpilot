"""Money the company may be losing, found with plain rules. No model is asked.

Certain: billable costs that no issued client statement holds yet. The client owes them.
Worth checking: the same charge twice within a week, a monthly charge above its usual amount, and
two tools that do the same job. These are leads for a person, never conclusions.

Each charge counts towards one finding at most, so no money is counted twice: certain findings
claim their charges first, then double charges, price rises and overlapping tools, in that order.
Amounts are in the organization's reporting currency.
"""

import statistics
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from itertools import pairwise
from typing import Literal
from uuid import UUID

# Two charges this close, for the same amount from the same vendor, may be one bill paid twice.
DOUBLE_DAYS = 7
# A monthly charge this much above its usual amount is a price rise worth a look.
RISE_PERCENT = 5
# A tool is in use if it charged within this many days of the latest charge on record.
ACTIVE_DAYS = 45

Kind = Literal["unbilled", "double", "price", "overlap"]

# Kinds of tool where a team rarely needs two. Words are matched against the vendor's name or its
# cleaned bank text. Hosting and AI models are left out: using several is normal.
TOOL_KINDS: dict[str, tuple[str, ...]] = {
    "video call": ("zoom", "vidcall", "meetline", "webex", "gotomeeting", "whereby"),
    "code hosting": ("github", "gitlab", "bitbucket", "codevault"),
    "team chat": ("slack", "discord", "chanty", "rocketchat"),
    "design": ("figma", "sketch", "pixelbench", "framer", "penpot"),
    "project tracking": ("jira", "linear", "asana", "trello", "clickup", "taskdeck"),
    "password manager": ("1password", "bitwarden", "lastpass", "dashlane"),
}


@dataclass(frozen=True)
class ChargeFact:
    id: UUID
    posted_on: date
    description: str
    vendor_name: str | None
    # Who was paid: the vendor's id, or the cleaned bank text when there is no vendor.
    payee: str
    amount_minor: int  # what the bank took, in the account's currency
    currency: str
    base_minor: int  # booked, in the reporting currency
    has_receipt: bool


@dataclass(frozen=True)
class UnbilledLine:
    project_id: UUID
    project_name: str
    charge_id: UUID
    amount_minor: int


@dataclass(frozen=True)
class Finding:
    key: str
    kind: Kind
    amount_minor: int
    charge_ids: tuple[UUID, ...]
    project_id: UUID | None = None
    project_name: str | None = None
    vendor_names: tuple[str, ...] = ()
    tool_kind: str | None = None
    usual_minor: int | None = None
    days_apart: int | None = None

    @property
    def certain(self) -> bool:
        return self.kind == "unbilled"


@dataclass
class _Claims:
    used: set[UUID] = field(default_factory=set)

    def free(self, ids: Iterable[UUID]) -> bool:
        return not any(charge_id in self.used for charge_id in ids)

    def take(self, ids: Iterable[UUID]) -> None:
        self.used.update(ids)


def find(charges: Sequence[ChargeFact], unbilled: Sequence[UnbilledLine]) -> list[Finding]:
    claims = _Claims()
    found = _unbilled(unbilled, claims)
    found += _doubles(charges, claims)
    found += _price_rises(charges, claims)
    found += _overlaps(charges, claims)
    return found


def name_of(charge: ChargeFact) -> str:
    return charge.vendor_name or charge.description


def _unbilled(lines: Sequence[UnbilledLine], claims: _Claims) -> list[Finding]:
    by_project: dict[UUID, list[UnbilledLine]] = defaultdict(list)
    for line in lines:
        by_project[line.project_id].append(line)
    found = []
    for project_id, items in by_project.items():
        total = sum(item.amount_minor for item in items)
        if total <= 0:
            continue
        ids = tuple(dict.fromkeys(item.charge_id for item in items))
        claims.take(ids)
        found.append(
            Finding(
                key=f"unbilled:{project_id}",
                kind="unbilled",
                amount_minor=total,
                charge_ids=ids,
                project_id=project_id,
                project_name=items[0].project_name,
            )
        )
    return sorted(found, key=lambda item: -item.amount_minor)


def _doubles(charges: Sequence[ChargeFact], claims: _Claims) -> list[Finding]:
    groups: dict[tuple[str, int, str], list[ChargeFact]] = defaultdict(list)
    for charge in charges:
        if charge.amount_minor > 0:
            groups[(charge.payee, charge.amount_minor, charge.currency)].append(charge)
    found = []
    for items in groups.values():
        items.sort(key=lambda item: (item.posted_on, str(item.id)))
        for first, second in pairwise(items):
            apart = (second.posted_on - first.posted_on).days
            # Two receipts explain two charges: two real purchases at the same price.
            if apart > DOUBLE_DAYS or (first.has_receipt and second.has_receipt):
                continue
            if not claims.free((first.id, second.id)):
                continue
            claims.take((first.id, second.id))
            found.append(
                Finding(
                    key=f"double:{second.id}",
                    kind="double",
                    amount_minor=second.base_minor,
                    charge_ids=(first.id, second.id),
                    vendor_names=(name_of(second),),
                    days_apart=apart,
                )
            )
    return found


def _monthly(charges: Sequence[ChargeFact]) -> dict[str, dict[date, list[ChargeFact]]]:
    months: dict[str, dict[date, list[ChargeFact]]] = defaultdict(lambda: defaultdict(list))
    for charge in charges:
        if charge.base_minor > 0:
            months[charge.payee][charge.posted_on.replace(day=1)].append(charge)
    return months


def _price_rises(charges: Sequence[ChargeFact], claims: _Claims) -> list[Finding]:
    found = []
    for payee, months in _monthly(charges).items():
        # Monthly means one charge a month, in at least two months.
        if len(months) < 2 or any(len(items) != 1 for items in months.values()):
            continue
        ordered = sorted(months)
        latest = months[ordered[-1]][0]
        earlier = [months[month][0].base_minor for month in ordered[:-1]]
        usual = int(statistics.median_low(earlier))
        rise = latest.base_minor - usual
        if usual <= 0 or rise * 100 <= RISE_PERCENT * usual:
            continue
        ids = (latest.id, *(months[month][0].id for month in ordered[:-1]))
        if not claims.free((latest.id,)):
            continue
        claims.take((latest.id,))
        found.append(
            Finding(
                key=f"price:{payee}:{ordered[-1]:%Y-%m}",
                kind="price",
                amount_minor=rise,
                charge_ids=ids,
                vendor_names=(name_of(latest),),
                usual_minor=usual,
            )
        )
    return found


def tool_kind(text: str) -> str | None:
    words = text.lower()
    for kind, names in TOOL_KINDS.items():
        if any(name in words for name in names):
            return kind
    return None


def _overlaps(charges: Sequence[ChargeFact], claims: _Claims) -> list[Finding]:
    if not charges:
        return []
    newest = max(charge.posted_on for charge in charges)
    latest_by_payee: dict[str, ChargeFact] = {}
    for charge in charges:
        if charge.base_minor <= 0 or (newest - charge.posted_on).days > ACTIVE_DAYS:
            continue
        held = latest_by_payee.get(charge.payee)
        if held is None or charge.posted_on > held.posted_on:
            latest_by_payee[charge.payee] = charge
    by_kind: dict[str, list[ChargeFact]] = defaultdict(list)
    for charge in latest_by_payee.values():
        kind = tool_kind(f"{charge.vendor_name or ''} {charge.description}")
        if kind:
            by_kind[kind].append(charge)
    found = []
    for kind, items in by_kind.items():
        if len(items) < 2:
            continue
        # Keep the dearest; the others may be the ones to drop.
        items.sort(key=lambda item: (-item.base_minor, str(item.id)))
        cheaper = [item for item in items[1:] if claims.free((item.id,))]
        if not cheaper:
            continue
        claims.take(item.id for item in cheaper)
        found.append(
            Finding(
                key="overlap:" + ":".join(sorted(item.payee for item in items)),
                kind="overlap",
                amount_minor=sum(item.base_minor for item in cheaper),
                charge_ids=(items[0].id, *(item.id for item in cheaper)),
                vendor_names=tuple(name_of(item) for item in [items[0], *cheaper]),
                tool_kind=kind,
            )
        )
    return found
