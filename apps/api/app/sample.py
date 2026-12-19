"""The sample company: made-up data from sample-data, to look around without touching your own.

Everything goes through the same code an owner's clicks do, so the audit trail, the checks and
the matching are real. Receipts are read from answers both models gave once, recorded with
`make eval --save-answers`, and replayed through the OpenAI library: nothing is sent anywhere and
nothing is spent. Receipts uploaded later, by hand, are read by the real models as usual.

The demo path's own receipts are left out, so they can be uploaded live.
"""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from uuid import UUID, uuid4

import httpx2
import openai
from fastapi import Response
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app import audit
from app.context import OrgCaller
from app.db import act_as
from app.domain.money import Currency, Money
from app.models import Charge, Document
from app.reading.job import ReadDocument, Work
from app.reading.openai_reader import make_readers
from app.reading.prepare import inspect
from app.repositories.people import OrganizationRepository, Person
from app.repositories.receipts import DocumentRepository
from app.routers.bank import add_rate, create_account, import_statement, preview_statement
from app.routers.clients import create_client
from app.routers.projects import create_project
from app.schemas import (
    AccountIn,
    ClientIn,
    ProjectIn,
    RateSave,
    Role,
    SplitIn,
    SplitMethod,
    SplitPartIn,
    SplitSave,
)
from app.storage import Storage

SAMPLES = Path(__file__).parents[3] / "sample-data"
ANSWERS = Path(__file__).parents[1] / "tests" / "answers"
MODELS = ("gpt-6-luna", "gpt-6.1-terra")

NAME = "Northstar Labs (sample)"
TIMEZONE = "Asia/Karachi"
# Uploaded live during the demo: the blurry restaurant photo, and the second copy of the ride.
LEFT_OUT = frozenset({"03-clifton-grill.jpg", "05-zipway-ride-photo.jpg"})
# Made up for this data. A sample company never fetches real rates.
RATE = "281.5"
RATE_SOURCE = "Sample data"
RATE_DATES = (
    date(2026, 11, 1),
    date(2026, 11, 4),
    date(2026, 11, 8),
    date(2026, 11, 15),
    date(2026, 11, 22),
    date(2026, 11, 29),
    date(2026, 12, 1),
    date(2026, 12, 8),
    date(2026, 12, 15),
)
STATEMENT = "bank-statement.csv"
# Only the sample company has these: last month's tools, and December's charges with no receipt,
# so Money Finder and the project pages have something real to show. Not used by tests or evals.
HISTORY = "sample-company-history.csv"
# December's costs already split by a person, by bank text. Fleetline ends up near its budget.
SPLIT = {
    "MAPGRID API ROUTING": "Fleetline",
    "DEVICELAB TESTING": "Fleetline",
    "STOCKFRAME IMAGES": "Souk",
}
# Marks the receipts loaded here. They are read from recorded answers and never queued.
SOURCE = "sample"
AT_ONCE = 4


@dataclass(frozen=True)
class SampleProject:
    name: str
    client: str | None
    budget_minor: int | None
    headcount: int | None
    monthly_fee_minor: int | None = None


PROJECTS = (
    SampleProject("Harbor", "Harbor Clinics", 300_000, 4, 450_000),
    SampleProject("Fleetline", "Fleetline Logistics", 150_000, 3, 280_000),
    SampleProject("Souk", "Souk Market", 120_000, 2, 200_000),
    SampleProject("Internal", None, None, 3),
)


def ready() -> bool:
    """Whether the files are here. They ship with the code; a slim image could leave them out."""
    return (SAMPLES / STATEMENT).is_file() and (SAMPLES / HISTORY).is_file() and ANSWERS.is_dir()


def receipts() -> list[Path]:
    return sorted(
        path
        for path in (SAMPLES / "receipts").iterdir()
        if path.suffix in {".pdf", ".jpg", ".png"} and path.name not in LEFT_OUT
    )


@dataclass(frozen=True)
class Made:
    """A new sample company, and the receipts still to be read once it is saved."""

    org_id: UUID
    unread: list[tuple[UUID, Path]]


def build(session: Session, storage: Storage, person: Person) -> Made:
    """Make a sample company owned by this person, in the caller's own transaction.

    It acts inside the new company until the transaction ends. Read the receipts after it commits.
    """
    organization = OrganizationRepository(session).create(
        name=NAME,
        base_currency=Currency.USD.value,
        timezone=TIMEZONE,
        owner_id=person.id,
        is_sample=True,
    )
    session.refresh(organization)
    act_as(session, user_id=person.id, org_id=organization.id)
    audit.record(
        session,
        org_id=organization.id,
        actor_id=person.id,
        action="organization.created",
        entity_id=organization.id,
        after=audit.snapshot(organization),
    )
    owner = OrgCaller(
        session=session,
        user=person,
        org_id=organization.id,
        role=Role.OWNER,
        currency=Currency.USD,
        timezone=TIMEZONE,
        rates=None,
        is_sample=True,
    )
    projects = _projects(owner)
    _statement(owner)
    _rates(owner)
    _splits(owner, projects)
    return Made(organization.id, [_document(owner, storage, path) for path in receipts()])


def read(sessions: sessionmaker[Session], storage: Storage, made: Made) -> None:
    """Read each receipt from the recorded answers, as the worker reads an upload."""
    with ThreadPoolExecutor(AT_ONCE) as pool:
        for document_id, path in made.unread:
            pool.submit(read_one, sessions, storage, made.org_id, document_id, path.name, 1)


def read_one(
    sessions: sessionmaker[Session],
    storage: Storage,
    org_id: UUID,
    document_id: UUID,
    file_name: str,
    attempt: int,
) -> None:
    """Read one loaded receipt again from its recorded answers, as when it is tried again."""
    (path,) = [path for path in receipts() if path.name == file_name]
    ReadDocument(_replay(sessions, storage, path), org_id, document_id, attempt).run()


def _projects(owner: OrgCaller) -> dict[str, UUID]:
    clients: dict[str, UUID] = {}
    made_projects: dict[str, UUID] = {}
    for project in PROJECTS:
        client_id = None
        if project.client is not None:
            if project.client not in clients:
                made = create_client(ClientIn(name=project.client), owner, Response(), None)
                clients[project.client] = made.id
            client_id = clients[project.client]
        budget = (
            Money(amount_minor=project.budget_minor, currency=Currency.USD)
            if project.budget_minor
            else None
        )
        fee = (
            Money(amount_minor=project.monthly_fee_minor, currency=Currency.USD)
            if project.monthly_fee_minor
            else None
        )
        made_project = create_project(
            ProjectIn(
                name=project.name,
                client_id=client_id,
                budget=budget,
                monthly_fee=fee,
                headcount=project.headcount,
            ),
            owner,
            Response(),
            None,
        )
        made_projects[project.name] = made_project.id
    return made_projects


def _statement(owner: OrgCaller) -> None:
    account = create_account(
        AccountIn(name="Company card", currency=Currency.PKR, last4="4242"), owner, Response(), None
    )
    for name in (STATEMENT, HISTORY):
        content = (SAMPLES / name).read_bytes()
        mapping = preview_statement(account.id, owner, content).mapping
        import_statement(account.id, owner, content, mapping.model_dump_json())


def _splits(owner: OrgCaller, projects: dict[str, UUID]) -> None:
    """Split December's receipt-less costs as an owner would, each to its one client project."""
    # Here, not at the top: splits imports documents, which imports this module.
    from app.routers.splits import save_split

    rows = owner.session.execute(
        select(Charge.id, Charge.description).where(
            Charge.org_id == owner.org_id, Charge.description.in_(SPLIT)
        )
    )
    for charge_id, description in rows.all():
        part = SplitPartIn(project_id=projects[SPLIT[description]], share_bp=10_000)
        save_split(
            charge_id,
            SplitSave(based_on=None, split=SplitIn(method=SplitMethod.PERCENTAGE, parts=[part])),
            owner,
        )


def _rates(owner: OrgCaller) -> None:
    for on in RATE_DATES:
        rate = RateSave(on=on, base=Currency.USD, quote=Currency.PKR, rate=RATE, source=RATE_SOURCE)
        add_rate(rate, owner, Response(), None)


def _document(owner: OrgCaller, storage: Storage, path: Path) -> tuple[UUID, Path]:
    """Put the file where an upload goes, and add it as an upload would, but start no job."""
    content = path.read_bytes()
    facts = inspect(content)
    storage_path = f"{owner.org_id}/{owner.user.id}/{uuid4()}"
    storage.save(storage_path, content, facts.content_type)

    document = DocumentRepository(owner.session, owner.org_id).add(
        Document(
            storage_path=storage_path,
            sha256=hashlib.sha256(content).hexdigest(),
            source=SOURCE,
            uploaded_by=owner.user.id,
            status="uploaded",
            file_name=path.name,
            content_type=facts.content_type,
            size_bytes=len(content),
            page_count=facts.page_count,
            project_id=None,
        )
    )
    audit.record(
        owner.session,
        org_id=owner.org_id,
        actor_id=owner.user.id,
        action="document.added",
        entity_id=document.id,
        after=audit.snapshot(document),
    )
    return document.id, path


def _replay(sessions: sessionmaker[Session], storage: Storage, path: Path) -> Work:
    """Readers for one file that answer what each model said about it, recorded once."""

    def answer(request: httpx2.Request) -> httpx2.Response:
        model = json.loads(request.content)["model"]
        recorded = ANSWERS / f"{path.stem}.{model}.json"
        return httpx2.Response(200, json=json.loads(recorded.read_text()))

    client = openai.OpenAI(
        api_key="recorded",
        max_retries=0,
        http_client=httpx2.Client(transport=httpx2.MockTransport(answer)),
    )
    reader, strong_reader = make_readers("recorded", MODELS, client=client)
    return Work(
        sessions=sessions,
        storage=storage,
        reader=reader,
        strong_reader=strong_reader,
        monthly_limit_micros=5_000_000,
    )
