"""The sample company's made-up team, its departments and its approval requests.

Three made-up people join each new sample company: Sara in HR, Ali in Logistics and Hina in
Finance. The owner who opened it is put in Projects. When SAMPLE_LOGIN_PASSWORD is set, the three
can sign in with it, to show approvals moving between people. The password is only ever read from
that setting: it is never written down, logged or sent anywhere but the sign-in service. Without
it, the people are still there, but nobody can sign in as them.

A sample login is kept to the sample company: it cannot make or join a company, open a sample of
its own, or see anything else (see is_sample_login and its callers).
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
from pydantic import SecretStr
from sqlalchemy import select, text

from app import audit
from app.context import OrgCaller
from app.errors import ApiError
from app.models import ApprovalRequest, ApprovalStep, Department, Membership
from app.repositories.approvals import ApprovalRepository, DepartmentRepository
from app.repositories.people import SAMPLE_DOMAIN, OrganizationRepository, is_sample_email
from app.repositories.tenant import database_now

logger = logging.getLogger("spendpilot.sample")

DOMAIN = SAMPLE_DOMAIN
HR, LOGISTICS, FINANCE, PROJECTS = "HR", "Logistics", "Finance", "Projects"
DEPARTMENTS = (HR, LOGISTICS, FINANCE, PROJECTS)


@dataclass(frozen=True)
class SamplePerson:
    key: str
    name: str
    email: str
    department: str


SARA = SamplePerson("sara", "Sara Ahmed", f"sara.hr@{DOMAIN}", HR)
ALI = SamplePerson("ali", "Ali Raza", f"ali.logistics@{DOMAIN}", LOGISTICS)
HINA = SamplePerson("hina", "Hina Malik", f"hina.finance@{DOMAIN}", FINANCE)
PEOPLE = (SARA, ALI, HINA)


def is_sample_login(email: str) -> bool:
    return is_sample_email(email)


def refuse_sample_login(email: str) -> None:
    if is_sample_login(email):
        raise ApiError(403, "sample_login", "A sample login can only use the sample company.")


class SignIns:
    """The sample people's logins, through the sign-in service's admin API."""

    def __init__(
        self,
        supabase_url: str,
        secret_key: str,
        password: SecretStr,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._password = password
        self._client = httpx.Client(
            base_url=f"{supabase_url.rstrip('/')}/auth/v1/admin",
            headers={"apikey": secret_key, "Authorization": f"Bearer {secret_key}"},
            timeout=10,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def ensure(self) -> dict[str, UUID]:
        """Each sample person's login id, made if missing, with the password from the setting.

        Returns nothing when the service doesn't answer: the people are then added without a
        login, and the sample company is still made.
        """
        try:
            known = self._known()
            found: dict[str, UUID] = {}
            for person in PEOPLE:
                body: dict[str, Any] = {
                    "password": self._password.get_secret_value(),
                    "email_confirm": True,
                    "user_metadata": {"name": person.name},
                }
                if person.email in known:
                    response = self._client.put(f"/users/{known[person.email]}", json=body)
                    response.raise_for_status()
                    found[person.email] = known[person.email]
                else:
                    response = self._client.post("/users", json={"email": person.email, **body})
                    response.raise_for_status()
                    found[person.email] = UUID(response.json()["id"])
        except (httpx.HTTPError, KeyError, ValueError) as problem:
            # Only the kind of problem: a response body could repeat what was sent.
            logger.warning("The sample logins were not set up (%s)", type(problem).__name__)
            return {}
        return found

    def _known(self) -> dict[str, UUID]:
        wanted = {person.email for person in PEOPLE}
        found: dict[str, UUID] = {}
        for page in range(1, 51):
            response = self._client.get("/users", params={"page": page, "per_page": 200})
            response.raise_for_status()
            users = response.json().get("users") or []
            for user in users:
                email = str(user.get("email") or "").lower()
                if email in wanted:
                    found[email] = UUID(user["id"])
            if len(users) < 200 or len(found) == len(wanted):
                break
        return found


def sign_ins(supabase_url: str, secret_key: str, password: SecretStr | None) -> SignIns | None:
    if password is None or not password.get_secret_value():
        return None
    return SignIns(supabase_url, secret_key, password)


def add_team(owner: OrgCaller, logins: dict[str, UUID], *, school: bool) -> None:
    """The departments, the three people and four approval requests, in the owner's transaction."""
    session = owner.session
    departments = DepartmentRepository(session, owner.org_id)
    ids = {name: departments.add(Department(name=name, version=1)).id for name in DEPARTMENTS}
    members = OrganizationRepository(session)
    users: dict[str, UUID] = {}
    for person in PEOPLE:
        user_id = session.scalar(
            text("select sample_person(:sign_in, :address, :name)"),
            {"sign_in": logins.get(person.email), "address": person.email, "name": person.name},
        )
        if not isinstance(user_id, UUID):
            raise TypeError("sample_person gave no id")
        users[person.key] = user_id
        membership = members.add_member(owner.org_id, user_id, "member")
        membership.department_id = ids[person.department]
    mine = session.scalar(
        select(Membership).where(
            Membership.org_id == owner.org_id, Membership.user_id == owner.user.id
        )
    )
    if mine is not None:
        mine.department_id = ids[PROJECTS]
    session.flush()
    users["owner"] = owner.user.id
    _requests(owner, users, ids, SCHOOL_REQUESTS if school else NORTHSTAR_REQUESTS)


@dataclass(frozen=True)
class _Step:
    actor: str
    action: str
    hours_ago: float
    to_person: str | None = None
    to_department: str | None = None
    note: str | None = None


@dataclass(frozen=True)
class _Request:
    title: str
    kind: str
    amount_minor: int | None
    note: str | None
    steps: tuple[_Step, ...]
    reason: str | None = None


DEPARTMENT_OF = {person.key: person.department for person in PEOPLE} | {"owner": PROJECTS}

SCHOOL_REQUESTS = (
    # Waiting for Logistics.
    _Request(
        "Exam paper delivery",
        "payment",
        1_850_000,
        "Courier fee for delivering sealed exam papers to the campus.",
        (
            _Step(
                "sara",
                "sent",
                2,
                to_department=LOGISTICS,
                note="Courier fee for delivering sealed exam papers to the campus.",
            ),
        ),
    ),
    # Approved in two layers: HR to Logistics to Finance.
    _Request(
        "Computers for the school lab",
        "payment",
        18_000_000,
        "Six refurbished desktops for the computer lab upgrade.",
        (
            _Step(
                "sara",
                "sent",
                96,
                to_department=LOGISTICS,
                note="Six refurbished desktops for the computer lab upgrade.",
            ),
            _Step(
                "ali",
                "approved_and_sent",
                72,
                to_department=FINANCE,
                note="Two quotes checked. This one is the cheapest.",
            ),
            _Step("hina", "approved", 50),
        ),
    ),
    # Rejected with a reason.
    _Request(
        "Extra smart classroom display",
        "payment",
        12_500_000,
        "A second display for the science classroom.",
        (
            _Step(
                "ali",
                "sent",
                70,
                to_department=FINANCE,
                note="A second display for the science classroom.",
            ),
            _Step(
                "hina",
                "rejected",
                48,
                note="The classroom equipment budget already covers one display.",
            ),
        ),
        reason="The classroom equipment budget already covers one display.",
    ),
    # Sent to someone else.
    _Request(
        "Signed classroom repairs contract",
        "document",
        None,
        "Please check the signed contract for the classroom repairs.",
        (
            _Step(
                "owner",
                "sent",
                26,
                to_person="sara",
                note="Please check the signed contract for the classroom repairs.",
            ),
            _Step(
                "sara",
                "forwarded",
                20,
                to_person="hina",
                note="Finance keeps the signed contracts. Hina, can you check it?",
            ),
        ),
    ),
)


NORTHSTAR_REQUESTS = (
    # Waiting for Logistics.
    _Request(
        "Diesel for delivery van",
        "payment",
        1_850_000,
        "Two trips to the port this week.",
        (
            _Step(
                "sara", "sent", 2, to_department=LOGISTICS, note="Two trips to the port this week."
            ),
        ),
    ),
    # Approved in two layers: HR to Logistics to Finance.
    _Request(
        "New laptop for designer",
        "payment",
        28_500_000,
        "The designer joining on Monday needs a laptop that runs the design tools.",
        (
            _Step(
                "sara",
                "sent",
                96,
                to_department=LOGISTICS,
                note="The designer joining on Monday needs a laptop that runs the design tools.",
            ),
            _Step(
                "ali",
                "approved_and_sent",
                72,
                to_department=FINANCE,
                note="Two quotes checked. This one is the cheapest.",
            ),
            _Step("hina", "approved", 50),
        ),
    ),
    # Rejected with a reason.
    _Request(
        "Team dinner",
        "payment",
        4_200_000,
        "Dinner for the delivery team after the year-end rush.",
        (
            _Step(
                "ali",
                "sent",
                70,
                to_department=FINANCE,
                note="Dinner for the delivery team after the year-end rush.",
            ),
            _Step(
                "hina",
                "rejected",
                48,
                note="Over the monthly limit for team events. Please split it across two months.",
            ),
        ),
        reason="Over the monthly limit for team events. Please split it across two months.",
    ),
    # Sent to someone else.
    _Request(
        "Signed contract scan",
        "document",
        None,
        "Please check the signed contract for the Fleetline project.",
        (
            _Step(
                "owner",
                "sent",
                26,
                to_person="sara",
                note="Please check the signed contract for the Fleetline project.",
            ),
            _Step(
                "sara",
                "forwarded",
                20,
                to_person="hina",
                note="Finance keeps the signed contracts. Hina, can you check it?",
            ),
        ),
    ),
)


def _requests(
    owner: OrgCaller,
    users: dict[str, UUID],
    departments: dict[str, UUID],
    requests: tuple[_Request, ...],
) -> None:
    session = owner.session
    repo = ApprovalRepository(session, owner.org_id)
    now = database_now(session)

    def at(hours: float) -> datetime:
        return now - timedelta(hours=hours)

    for item in requests:
        first, last = item.steps[0], item.steps[-1]
        finished = last.action in ("approved", "rejected")
        request = repo.add(
            ApprovalRequest(
                created_at=at(first.hours_ago),
                title=item.title,
                kind=item.kind,
                amount_minor=item.amount_minor,
                currency="PKR" if item.amount_minor is not None else None,
                note=item.note,
                sent_by=users[first.actor],
                state=("approved" if last.action == "approved" else "rejected")
                if finished
                else "waiting",
                to_user_id=None if finished or not last.to_person else users[last.to_person],
                to_department_id=None
                if finished or not last.to_department
                else departments[last.to_department],
                decided_by=users[last.actor] if finished else None,
                decided_at=at(last.hours_ago) if finished else None,
                reason=item.reason,
                version=len(item.steps),
            )
        )
        for step in item.steps:
            repo.add_step(
                ApprovalStep(
                    created_at=at(step.hours_ago),
                    request_id=request.id,
                    actor_id=users[step.actor],
                    actor_department_id=departments[DEPARTMENT_OF[step.actor]],
                    action=step.action,
                    to_user_id=users[step.to_person] if step.to_person else None,
                    to_department_id=departments[step.to_department]
                    if step.to_department
                    else None,
                    note=step.note,
                )
            )
            target = step.to_department or _name_of(step.to_person, owner)
            words = {
                "sent": f'sent "{item.title}" to {target}',
                "forwarded": f'sent "{item.title}" to {target} instead',
                "approved": f'approved "{item.title}"',
                "approved_and_sent": f'approved "{item.title}" and sent it to {target}',
                "rejected": f'rejected "{item.title}"',
            }[step.action]
            verb = {"approved_and_sent": "approved"}.get(step.action, step.action)
            audit.record(
                session,
                org_id=owner.org_id,
                actor_id=users[step.actor],
                action=f"approval.{verb}",
                entity_id=request.id,
                after={**audit.snapshot(request), "words": words},
                at=at(step.hours_ago),
            )


def _name_of(key: str | None, owner: OrgCaller) -> str:
    person = next((item for item in PEOPLE if item.key == key), None)
    if person is not None:
        return f"{person.name} ({person.department})"
    return owner.user.name
