"""The sample company: made-up data from sample-data, to look around without touching your own.

Everything goes through the same code an owner's clicks do, so the audit trail, the checks and
the matching are real. Receipts are read from answers both models gave once, recorded with
`make eval --save-answers`, and replayed through the OpenAI library: nothing is sent anywhere and
nothing is spent. Receipts uploaded later, by hand, are read by the real models as usual.

It is in rupees. Every cost in it has a receipt that a person saved, through the same Save
code the Receipts screen uses, except three bank payments that are left without one, for the
Bank check to show. The demo path's own receipts are left out, so they can be uploaded live:
Cloudharbor, Clifton Grill and the photo of the ride. Their bank payments are there.
"""

import hashlib
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from uuid import UUID, uuid4

import httpx2
import openai
from fastapi import Response
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, sessionmaker

from app import audit
from app.context import OrgCaller
from app.db import act_as
from app.domain.money import Currency, Money
from app.models import Charge, Document
from app.reading import prompt
from app.reading.job import ReadDocument, Work
from app.reading.openai_reader import make_readers
from app.reading.prepare import inspect
from app.repositories.people import OrganizationRepository, Person
from app.repositories.receipts import DocumentRepository
from app.routers.bank import add_rate, create_account, import_statement, preview_statement
from app.routers.clients import create_client
from app.routers.projects import create_project
from app.sample_people import add_team
from app.schemas import (
    AccountIn,
    ClientIn,
    ProjectIn,
    RateSave,
    Role,
)
from app.storage import Storage

logger = logging.getLogger(__name__)

SAMPLES = Path(__file__).parents[3] / "sample-data"
ANSWERS = Path(__file__).parents[1] / "tests" / "answers"
MODELS = ("gpt-6-luna", "gpt-6.1-terra")

NAME = "Northstar Labs (sample)"
TIMEZONE = "Asia/Karachi"
# Loaded and saved when the company is made. The rest are uploaded live during the demo, or are
# there for tests and evals only.
LOADED = frozenset(
    {
        "02-modelyard-dec.pdf",
        "04-zipway-ride.pdf",
        "06-pixelbench-nov.pdf",
        "07-pixelbench-dec.pdf",
        "09-saddar-print-b.pdf",
        "11-tea-cash.jpg",
    }
)
# Where a person put each loaded receipt, as in the design.
SAVED_TO = {
    "02-modelyard-dec.pdf": "Harbor Clinics",
    "04-zipway-ride.pdf": "Fleetline",
    "06-pixelbench-nov.pdf": "Souk Market",
    "07-pixelbench-dec.pdf": "Souk Market",
    "09-saddar-print-b.pdf": "Souk Market",
    "11-tea-cash.jpg": "Our office",
}
PAID_IN_CASH = frozenset({"11-tea-cash.jpg"})
# Clients' payment proofs, loaded with their project. The first one arrived in the bank; the
# second sends the same transaction ID again.
PROOFS = {
    "21-paynest-souk-paid.png": "Souk Market",
    "22-paynest-souk-reused-id.png": "Souk Market",
}
CHECKS = SAMPLES / "fake-check"
# Receipts left in "To check" for the receipt check: one whose total doesn't add up, and one whose
# total was drawn in later (its AI look is recorded too).
# Bought with a person's own money: a pay-back request waiting for an owner. Not saved here.
PAYBACK = "27-hafeez-hardware-own-money.png"
TO_CHECK = ("23-gulshan-total-wrong.png", "24-printhub-changed-total.png")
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
# November and December from the company card. Only the sample company uses it.
STATEMENT = "sample-company-statement.csv"
# November's bank payments with no receipt, counted by a person with "I don't have it".
# December's three stay without one, for the Bank check.
# Bank payments counted with "I don't have it", for the office: November's, so the payment check
# has a history, and one December payment to the wholesaler.
NO_RECEIPT = (
    (date(2026, 11, 1), date(2026, 12, 1)),
    (
        "OFFICE INTERNET",
        "CODEVAULT TEAM",
        "VIDCALL PRO MONTHLY",
        "GREENLEAF WHOLESALE",
        "CLOUDHARBOR.EXAMPLE SG",
    ),
)
NO_RECEIPT_ALSO = ((date(2026, 12, 2), "GREENLEAF WHOLESALE"),)
OFFICE = "Our office"
# Marks the receipts loaded here. They are read from recorded answers and never queued.
SOURCE = "sample"
AT_ONCE = 4


@dataclass(frozen=True)
class SampleProject:
    name: str
    client: str | None
    budget_minor: int | None
    headcount: int | None


# Monthly purchase budgets in paisa: Rs 220,000, Rs 150,000, Rs 120,000 and Rs 25,000. The
# office spends Rs 21,140 in December, 85% of its budget: "Close to budget".
PROJECTS = (
    SampleProject("Harbor Clinics", "Harbor Health", 22_000_000, 4),
    SampleProject("Fleetline", "Fleetline Logistics", 15_000_000, 3),
    SampleProject("Souk Market", "Souk Traders", 12_000_000, 2),
    SampleProject(OFFICE, None, 2_500_000, 3),
)


def ready() -> bool:
    """Whether the files are here. They ship with the code; a slim image could leave them out."""
    return (SAMPLES / STATEMENT).is_file() and ANSWERS.is_dir()


def receipts() -> list[Path]:
    return sorted(path for path in (SAMPLES / "receipts").iterdir() if path.name in LOADED)


@dataclass(frozen=True)
class Made:
    """A new sample company, and the receipts still to be read once it is saved."""

    org_id: UUID
    person: Person
    projects: dict[str, UUID]
    unread: list[tuple[UUID, Path]]


def build(
    session: Session, storage: Storage, person: Person, logins: dict[str, UUID] | None = None
) -> Made:
    """Make a sample company owned by this person, in the caller's own transaction.

    logins are the sample people's sign-in ids, by email, when they can sign in.

    It acts inside the new company until the transaction ends. Read the receipts after it commits.
    """
    organization = OrganizationRepository(session).create(
        name=NAME,
        base_currency=Currency.PKR.value,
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
        currency=Currency.PKR,
        timezone=TIMEZONE,
        rates=None,
        is_sample=True,
    )
    projects = _projects(owner)
    add_team(owner, logins or {})
    _statement(owner)
    _rates(owner)
    _no_receipt(owner, projects[OFFICE])
    unread = [_document(owner, storage, path) for path in receipts()]
    unread += [_document(owner, storage, CHECKS / name) for name in (*TO_CHECK, PAYBACK)]
    unread += [
        _document(owner, storage, CHECKS / name, project_id=projects[project])
        for name, project in PROOFS.items()
    ]
    return Made(organization.id, person, projects, unread)


def read(sessions: sessionmaker[Session], storage: Storage, made: Made) -> None:
    """Read each receipt from the recorded answers, as the worker reads an upload."""
    with ThreadPoolExecutor(AT_ONCE) as pool:
        for document_id, path in made.unread:
            pool.submit(read_one, sessions, storage, made.org_id, document_id, path.name, 1)
    for document_id, path in made.unread:
        if path.name in PROOFS or path.name in TO_CHECK or path.name == PAYBACK:
            continue
        try:
            _save(sessions, made, document_id, path.name)
        except Exception:
            # Left to check by hand, as any receipt would be. The company is still usable.
            logger.warning("A sample receipt was left to check", exc_info=True)
    try:
        _invoices(sessions, made)
    except Exception:
        logger.warning("The sample invoices were not made", exc_info=True)
    try:
        _payback(sessions, made)
    except Exception:
        logger.warning("The sample pay-back request was not made", exc_info=True)


def _payback(sessions: sessionmaker[Session], made: Made) -> None:
    from app.paybacks import Paybacks  # Here, not at the top: it imports what imports this.

    documents = {path.name: document_id for document_id, path in made.unread}
    with sessions() as session, session.begin():
        Paybacks(_owner(session, made)).ask(documents[PAYBACK])


# Invoices made from client bills, at a 10% fee: Souk Market's November one, which Souk Traders
# paid (proof 21, on the bank statement on 5 December), and Fleetline's December one, unpaid.
INVOICES = (
    ("Souk Market", date(2026, 11, 1), "21-paynest-souk-paid.png"),
    ("Fleetline", date(2026, 12, 1), None),
)
INVOICE_FEE_PERCENT = 10


def _invoices(sessions: sessionmaker[Session], made: Made) -> None:
    from app.invoices import Invoices  # Here, not at the top: it imports what imports this.
    from app.payments import Payments

    documents = {path.name: document_id for document_id, path in made.unread}
    with sessions() as session, session.begin():
        owner = _owner(session, made)
        for project, month, proof in INVOICES:
            invoice = Invoices(owner).create(made.projects[project], month, INVOICE_FEE_PERCENT)
            if proof is not None:
                Payments(owner).link_invoice(documents[proof], invoice.id)


def _owner(session: Session, made: Made) -> OrgCaller:
    act_as(session, user_id=made.person.id, org_id=made.org_id)
    return OrgCaller(
        session=session,
        user=made.person,
        org_id=made.org_id,
        role=Role.OWNER,
        currency=Currency.PKR,
        timezone=TIMEZONE,
        rates=None,
        is_sample=True,
    )


def _save(sessions: sessionmaker[Session], made: Made, document_id: UUID, name: str) -> None:
    """Save one read receipt as a person would on the Receipts screen: project, payment, done."""
    from app.simple import Simple  # Here, not at the top: simple imports what imports this.
    from app.simple_schemas import SaveIn, ShareIn

    with sessions() as session, session.begin():
        view = Simple(_owner(session, made)).view(document_id)
        if view.receipt_id is None or view.version is None or view.state != "check":
            return
        charge_id = view.charge_id
        if view.payment == "choose" and view.choices:
            charge_id = min(
                view.choices,
                key=lambda choice: abs(
                    choice.amount.amount_minor - (view.booked.amount_minor if view.booked else 0)
                ),
            ).charge_id
        body = SaveIn(
            version=view.version,
            shares=[ShareIn(project_id=made.projects[SAVED_TO[name]], share_bp=10_000)],
            charge_id=charge_id if name not in PAID_IN_CASH else None,
            cash=name in PAID_IN_CASH,
        )
        Simple(_owner(session, made)).save(view.receipt_id, body)


def read_one(
    sessions: sessionmaker[Session],
    storage: Storage,
    org_id: UUID,
    document_id: UUID,
    file_name: str,
    attempt: int,
) -> None:
    """Read one loaded receipt again from its recorded answers, as when it is tried again."""
    files = [*receipts(), *(CHECKS / name for name in (*TO_CHECK, *PROOFS, PAYBACK))]
    (path,) = [path for path in files if path.name == file_name]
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
            Money(amount_minor=project.budget_minor, currency=Currency.PKR)
            if project.budget_minor
            else None
        )
        made_project = create_project(
            ProjectIn(
                name=project.name,
                client_id=client_id,
                budget=budget,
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
    content = (SAMPLES / STATEMENT).read_bytes()
    mapping = preview_statement(account.id, owner, content).mapping
    import_statement(account.id, owner, content, mapping.model_dump_json())


def _no_receipt(owner: OrgCaller, office: UUID) -> None:
    """Bank payments with no receipt, counted by a person with "I don't have it"."""
    from app.simple import Simple  # Here, not at the top: simple imports what imports this.

    (first, last), names = NO_RECEIPT
    rows = owner.session.execute(
        select(Charge.id).where(
            Charge.org_id == owner.org_id,
            Charge.description.in_(names),
            Charge.posted_on >= first,
            Charge.posted_on < last,
        )
    )
    also = owner.session.execute(
        select(Charge.id).where(
            Charge.org_id == owner.org_id,
            or_(
                *(
                    and_(Charge.posted_on == on, Charge.description == name)
                    for on, name in NO_RECEIPT_ALSO
                )
            ),
        )
    )
    for (charge_id,) in [*rows.all(), *also.all()]:
        Simple(owner).no_receipt(charge_id, office)


def _rates(owner: OrgCaller) -> None:
    for on in RATE_DATES:
        rate = RateSave(on=on, base=Currency.USD, quote=Currency.PKR, rate=RATE, source=RATE_SOURCE)
        add_rate(rate, owner, Response(), None)


def _document(
    owner: OrgCaller, storage: Storage, path: Path, project_id: UUID | None = None
) -> tuple[UUID, Path]:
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
            project_id=project_id,
            kind="payment" if project_id else "receipt",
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
    if project_id is not None:
        from app.payments import add_proof  # Here, not at the top, like Simple.

        add_proof(owner, document, project_id)
    return document.id, path


def _replay(sessions: sessionmaker[Session], storage: Storage, path: Path) -> Work:
    """Readers for one file that answer what each model said about it, recorded once."""

    def answer(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        model = body["model"]
        looking = body.get("instructions") == prompt.LOOK_INSTRUCTIONS
        recorded = ANSWERS / f"{path.stem}.{model}{'.look' if looking else ''}.json"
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
        # Only where a look was recorded, so nothing is ever asked for that wasn't.
        look=(ANSWERS / f"{path.stem}.{MODELS[0]}.look.json").is_file(),
    )
