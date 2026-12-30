"""The sample company: made-up data from sample-data, to look around without touching your own.

Everything goes through the same code an owner's clicks do, so the audit trail, the checks and
the matching are real. The school documents use prepared answers replayed through the OpenAI
library without network calls or model charges. Files uploaded by hand are read as usual.
"""

import hashlib
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import date
from enum import StrEnum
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
from app.models import Charge, Document, Membership, User
from app.reading import prompt
from app.reading.job import ReadDocument, Work, page_path
from app.reading.openai_reader import make_readers
from app.reading.prepare import PDF, inspect
from app.repositories.people import OrganizationRepository, Person
from app.repositories.receipts import DocumentRepository
from app.repositories.tenant import lock
from app.routers.bank import add_rate, create_account, import_statement, preview_statement
from app.routers.clients import create_client
from app.routers.projects import create_project
from app.sample_people import ALI, HINA, SARA, add_team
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
SCHOOL = SAMPLES / "school"
ANSWERS = Path(__file__).parents[1] / "tests" / "answers"
MODELS = ("gpt-6-luna", "gpt-6.1-terra")

NAME = "The Horizon School (sample)"
TIMEZONE = "Asia/Karachi"
COMPUTER_LAB = "Computer Lab Upgrade"
SCIENCE_LAB = "Science Lab Supplies"
CLASSROOMS = "Classroom Repairs"
OFFICE = "School Office"

SAVED_TO = {
    "desktops.pdf": COMPUTER_LAB,
    "ups.pdf": COMPUTER_LAB,
    "network-installation.pdf": COMPUTER_LAB,
    "science-equipment.pdf": SCIENCE_LAB,
    "simulation-november.pdf": SCIENCE_LAB,
    "simulation-december.pdf": SCIENCE_LAB,
    "classroom-repairs.pdf": CLASSROOMS,
    "exam-printing-cash.pdf": OFFICE,
}
PAID_IN_CASH = frozenset({"exam-printing-cash.pdf"})
# The first contribution arrived in the bank. The second proof repeats its reference.
PROOFS = {
    "science-lab-paid.pdf": SCIENCE_LAB,
    "science-lab-reused.pdf": SCIENCE_LAB,
}
PAYBACK = "lab-adapter-reimbursement.pdf"
EXTRA_SCHOOL_PAYBACKS = {
    "reimbursement-lab-safety.pdf": SARA.email,
    "reimbursement-network-supplies.pdf": ALI.email,
    "reimbursement-exam-packets.pdf": HINA.email,
    "reimbursement-classroom-hardware.pdf": ALI.email,
    "reimbursement-training-materials.pdf": SARA.email,
    "reimbursement-first-aid.pdf": HINA.email,
}
TO_CHECK = ("science-total-mismatch.pdf", "electrical-total-edited.pdf")
SCHOOL_UPLOADS = {
    **dict.fromkeys(
        (*SAVED_TO, *TO_CHECK, PAYBACK, *EXTRA_SCHOOL_PAYBACKS, "projector-service.pdf"),
        "receipt",
    ),
    **dict.fromkeys((*PROOFS, "computer-lab-paid.pdf", "computer-lab-unverified.pdf"), "payment"),
}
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
STATEMENT = "school/bank-statement.csv"
# Historical expenses give Bank check a baseline. The December internet bill counts to the office.
NO_RECEIPT = (
    "SCHOOL INTERNET",
    "SCHOOL PRINT SUPPLY",
    "TECH SQUARE COMPUTERS",
    "CAMPUS COPIER MAINTENANCE",
    "CAMPUS WATER SERVICES",
)
# Marks the receipts loaded here, including existing Northstar sample receipts.
SOURCE = "sample"
AT_ONCE = 4
SCHOOL_STARTING_SPEND_MINOR = 36_730_000


class SampleSetupError(Exception):
    """The school fixture could not be completed inside the setup transaction."""


@dataclass(frozen=True)
class SampleProject:
    name: str
    client: str | None
    budget_minor: int | None
    headcount: int | None


class SampleScenario(StrEnum):
    SCHOOL = "school"
    NORTHSTAR = "northstar"


@dataclass(frozen=True)
class SampleData:
    name: str
    projects: tuple[SampleProject, ...]
    office: str
    account: str
    statement: str
    receipt_dir: Path
    check_dir: Path
    saved_to: dict[str, str]
    paid_in_cash: frozenset[str]
    to_check: tuple[str, ...]
    payback: str
    proofs: dict[str, str]
    invoices: tuple[tuple[str, date, str | None], ...]
    invoice_fee: int
    historical_no_receipt: tuple[str, ...]
    additional_no_receipt: tuple[tuple[date, str], ...]


PROJECTS = (
    SampleProject(COMPUTER_LAB, "Horizon Alumni Association", 35_000_000, 4),
    SampleProject(SCIENCE_LAB, "Karachi Learning Foundation", 8_000_000, 3),
    SampleProject(CLASSROOMS, "Gulshan Campus Trust", 6_000_000, 2),
    SampleProject(OFFICE, None, 2_500_000, 3),
)


# The school bills its project sponsors at cost. The November science lab bill has been paid.
INVOICES = (
    (SCIENCE_LAB, date(2026, 11, 1), "science-lab-paid.pdf"),
    (CLASSROOMS, date(2026, 12, 1), None),
)

CATALOG = {
    SampleScenario.SCHOOL: SampleData(
        name=NAME,
        projects=PROJECTS,
        office=OFFICE,
        account="School bank account",
        statement=STATEMENT,
        receipt_dir=SCHOOL,
        check_dir=SCHOOL,
        saved_to=SAVED_TO,
        paid_in_cash=PAID_IN_CASH,
        to_check=TO_CHECK,
        payback=PAYBACK,
        proofs=PROOFS,
        invoices=INVOICES,
        invoice_fee=0,
        historical_no_receipt=NO_RECEIPT,
        additional_no_receipt=((date(2026, 12, 1), "SCHOOL INTERNET"),),
    ),
    SampleScenario.NORTHSTAR: SampleData(
        name="Northstar Labs (sample)",
        projects=(
            SampleProject("Harbor Clinics", "Harbor Health", 22_000_000, 4),
            SampleProject("Fleetline", "Fleetline Logistics", 15_000_000, 3),
            SampleProject("Souk Market", "Souk Traders", 12_000_000, 2),
            SampleProject("Our office", None, 2_500_000, 3),
        ),
        office="Our office",
        account="Company card",
        statement="sample-company-statement.csv",
        receipt_dir=SAMPLES / "receipts",
        check_dir=SAMPLES / "fake-check",
        saved_to={
            "02-modelyard-dec.pdf": "Harbor Clinics",
            "04-zipway-ride.pdf": "Fleetline",
            "06-pixelbench-nov.pdf": "Souk Market",
            "07-pixelbench-dec.pdf": "Souk Market",
            "09-saddar-print-b.pdf": "Souk Market",
            "11-tea-cash.jpg": "Our office",
        },
        paid_in_cash=frozenset({"11-tea-cash.jpg"}),
        to_check=("23-gulshan-total-wrong.png", "24-printhub-changed-total.png"),
        payback="27-hafeez-hardware-own-money.png",
        proofs={
            "21-paynest-souk-paid.png": "Souk Market",
            "22-paynest-souk-reused-id.png": "Souk Market",
        },
        invoices=(
            ("Souk Market", date(2026, 11, 1), "21-paynest-souk-paid.png"),
            ("Fleetline", date(2026, 12, 1), None),
        ),
        invoice_fee=10,
        historical_no_receipt=(
            "OFFICE INTERNET",
            "CODEVAULT TEAM",
            "VIDCALL PRO MONTHLY",
            "GREENLEAF WHOLESALE",
            "CLOUDHARBOR.EXAMPLE SG",
        ),
        additional_no_receipt=((date(2026, 12, 2), "GREENLEAF WHOLESALE"),),
    ),
}


def ready(scenario: SampleScenario) -> bool:
    """Whether the files are here. They ship with the code; a slim image could leave them out."""
    data = CATALOG[scenario]
    return all(
        path.is_file()
        for path in (
            SAMPLES / data.statement,
            *receipts(scenario),
            *(data.check_dir / name for name in (*data.to_check, *data.proofs, data.payback)),
        )
    ) and (
        all((SCHOOL / name).is_file() for name in ("answers.json", *EXTRA_SCHOOL_PAYBACKS))
        if scenario is SampleScenario.SCHOOL
        else ANSWERS.is_dir()
    )


def receipts(scenario: SampleScenario = SampleScenario.SCHOOL) -> list[Path]:
    data = CATALOG[scenario]
    return [data.receipt_dir / name for name in sorted(data.saved_to)]


def school_upload(file_name: str, kind: str, sha256: str) -> bytes | None:
    """Recognize bundled files, including copies from older Windows checkouts."""
    if SCHOOL_UPLOADS.get(file_name) != kind:
        return None
    path = SCHOOL / file_name
    if not path.is_file():
        return None
    # Older Git checkouts converted these generated text-only PDFs to CRLF and broke their offsets.
    content = path.read_bytes().replace(b"\r\n", b"\n")
    if sha256 in {
        hashlib.sha256(content).hexdigest(),
        hashlib.sha256(content.replace(b"\n", b"\r\n")).hexdigest(),
    }:
        return content
    return None


@dataclass(frozen=True)
class Made:
    """A new sample company and the receipts to read during setup."""

    org_id: UUID
    person: Person
    projects: dict[str, UUID]
    unread: list[tuple[UUID, Path]]
    data: SampleData


def build(
    session: Session,
    storage: Storage,
    person: Person,
    scenario: SampleScenario,
    logins: dict[str, UUID] | None = None,
    *,
    uploaded_paths: list[str] | None = None,
) -> Made:
    """Make a sample company owned by this person, in the caller's own transaction.

    logins are the sample people's sign-in ids, by email, when they can sign in.

    It acts inside the new company until the transaction ends.
    """
    data = CATALOG[scenario]
    organization = OrganizationRepository(session).create(
        name=data.name,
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
    projects = _projects(owner, data.projects)
    add_team(owner, logins or {}, school=scenario is SampleScenario.SCHOOL)
    _statement(owner, data)
    _rates(owner)
    _no_receipt(owner, projects[data.office], data)
    unread = [
        _document(owner, storage, path, uploaded_paths=uploaded_paths)
        for path in receipts(scenario)
    ]
    unread += [
        _document(owner, storage, data.check_dir / name, uploaded_paths=uploaded_paths)
        for name in (*data.to_check, data.payback)
    ]
    unread += [
        _document(
            owner,
            storage,
            data.check_dir / name,
            project_id=projects[project],
            uploaded_paths=uploaded_paths,
        )
        for name, project in data.proofs.items()
    ]
    return Made(organization.id, person, projects, unread, data)


def complete_school(
    session: Session,
    sessions: sessionmaker[Session],
    storage: Storage,
    made: Made,
    uploaded_paths: list[str],
) -> None:
    """Read and save the school demo before its organization can be shown to anyone."""
    from app.simple import Simple

    owner = _owner(session, made)
    for document_id, path in made.unread:
        _read_school_document(owner, sessions, storage, document_id, path)

    for document_id, path in made.unread:
        if path.name in made.data.saved_to and not _save(owner, made, document_id, path.name):
            raise SampleSetupError(f"Couldn't save {path.name}")
    _invoices(owner, made)
    _payback(owner, made)
    add_school_paybacks(owner, sessions, storage, uploaded_paths)

    december = Simple(owner).counted(date(2026, 12, 1), date(2027, 1, 1))
    if sum(line.amount_minor for line in december) != SCHOOL_STARTING_SPEND_MINOR:
        raise SampleSetupError("The saved school expenses don't add up to the starting total")


def _read_school_document(
    caller: OrgCaller,
    sessions: sessionmaker[Session],
    storage: Storage,
    document_id: UUID,
    path: Path,
) -> None:
    work = recorded_work(sessions, storage, path.name)
    reader = ReadDocument(work, caller.org_id, document_id, 1, setup_session=caller.session)
    reader.run(content=path.read_bytes())
    document = DocumentRepository(caller.session, caller.org_id).get(document_id)
    if document is None or document.status not in ("ready", "needs_check"):
        raise SampleSetupError(f"Couldn't read {path.name}")


def is_school(caller: OrgCaller) -> bool:
    if not caller.is_sample:
        return False
    org = OrganizationRepository(caller.session).current(caller.org_id)
    return org is not None and org.name == NAME


def missing_school_paybacks(caller: OrgCaller) -> tuple[str, ...]:
    existing = set(
        caller.session.scalars(
            select(Document.file_name).where(
                Document.org_id == caller.org_id,
                Document.source == SOURCE,
                Document.file_name.in_(tuple(EXTRA_SCHOOL_PAYBACKS)),
            )
        )
    )
    return tuple(name for name in EXTRA_SCHOOL_PAYBACKS if name not in existing)


def add_school_paybacks(
    owner: OrgCaller, sessions: sessionmaker[Session], storage: Storage, uploaded_paths: list[str]
) -> None:
    """Create the missing claims without resetting the school or approving any costs."""
    from app.paybacks import Paybacks

    session = owner.session
    lock(session, "school-paybacks", owner.org_id)
    missing = missing_school_paybacks(owner)
    if not missing:
        return
    staff = {
        user.email: Person(user.id, user.name, user.email)
        for user in session.scalars(
            select(User)
            .join(Membership, Membership.user_id == User.id)
            .where(
                Membership.org_id == owner.org_id,
                User.email.in_(set(EXTRA_SCHOOL_PAYBACKS.values())),
            )
        )
    }
    try:
        with session.begin_nested():
            for name in missing:
                person = staff.get(EXTRA_SCHOOL_PAYBACKS[name])
                claimant = replace(owner, user=person, role=Role.MEMBER) if person else owner
                act_as(session, user_id=claimant.user.id, org_id=owner.org_id)
                path = SCHOOL / name
                document_id, _ = _document(claimant, storage, path, uploaded_paths=uploaded_paths)
                _read_school_document(claimant, sessions, storage, document_id, path)
                Paybacks(claimant).ask(document_id)
    finally:
        act_as(session, user_id=owner.user.id, org_id=owner.org_id)


def read(sessions: sessionmaker[Session], storage: Storage, made: Made) -> None:
    """Read Northstar's receipts from the recorded answers after setup."""
    with ThreadPoolExecutor(AT_ONCE) as pool:
        for document_id, path in made.unread:
            pool.submit(read_one, sessions, storage, made.org_id, document_id, path.name, 1)
    for document_id, path in made.unread:
        if path.name not in made.data.saved_to:
            continue
        try:
            with sessions.begin() as session:
                _save(_owner(session, made), made, document_id, path.name)
        except Exception:
            # Left to check by hand, as any receipt would be. The company is still usable.
            logger.warning("A sample receipt was left to check", exc_info=True)
    try:
        with sessions.begin() as session:
            _invoices(_owner(session, made), made)
    except Exception:
        logger.warning("The sample invoices were not made", exc_info=True)
    try:
        with sessions.begin() as session:
            _payback(_owner(session, made), made)
    except Exception:
        logger.warning("The sample pay-back request was not made", exc_info=True)


def _payback(owner: OrgCaller, made: Made) -> None:
    from app.paybacks import Paybacks  # Here, not at the top: it imports what imports this.

    documents = {path.name: document_id for document_id, path in made.unread}
    Paybacks(owner).ask(documents[made.data.payback])


def _invoices(owner: OrgCaller, made: Made) -> None:
    from app.invoices import Invoices  # Here, not at the top: it imports what imports this.
    from app.payments import Payments

    documents = {path.name: document_id for document_id, path in made.unread}
    for project, month, proof in made.data.invoices:
        invoice = Invoices(owner).create(made.projects[project], month, made.data.invoice_fee)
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


def _save(owner: OrgCaller, made: Made, document_id: UUID, name: str) -> bool:
    """Save one read receipt as a person would on the Receipts screen: project, payment, done."""
    from app.simple import Simple  # Here, not at the top: simple imports what imports this.
    from app.simple_schemas import SaveIn, ShareIn

    simple = Simple(owner)
    view = simple.view(document_id)
    if view.receipt_id is None or view.version is None or view.state != "check":
        return False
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
        shares=[ShareIn(project_id=made.projects[made.data.saved_to[name]], share_bp=10_000)],
        charge_id=charge_id if name not in made.data.paid_in_cash else None,
        cash=name in made.data.paid_in_cash,
    )
    simple.save(view.receipt_id, body)
    return True


def read_one(
    sessions: sessionmaker[Session],
    storage: Storage,
    org_id: UUID,
    document_id: UUID,
    file_name: str,
    attempt: int,
) -> None:
    """Read a sample receipt from its fixtures, including retries in older sample companies."""
    ReadDocument(recorded_work(sessions, storage, file_name), org_id, document_id, attempt).run()


def _projects(owner: OrgCaller, projects: tuple[SampleProject, ...]) -> dict[str, UUID]:
    clients: dict[str, UUID] = {}
    made_projects: dict[str, UUID] = {}
    for project in projects:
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


def _statement(owner: OrgCaller, data: SampleData) -> None:
    account = create_account(
        AccountIn(name=data.account, currency=Currency.PKR, last4="4242"),
        owner,
        Response(),
        None,
    )
    content = (SAMPLES / data.statement).read_bytes()
    mapping = preview_statement(account.id, owner, content).mapping
    import_statement(account.id, owner, content, mapping.model_dump_json())


def _no_receipt(owner: OrgCaller, office: UUID, data: SampleData) -> None:
    """Bank payments with no receipt, counted by a person with "I don't have it"."""
    from app.simple import Simple  # Here, not at the top: simple imports what imports this.

    rows = owner.session.execute(
        select(Charge.id).where(
            Charge.org_id == owner.org_id,
            or_(
                and_(
                    Charge.description.in_(data.historical_no_receipt),
                    Charge.posted_on >= date(2026, 11, 1),
                    Charge.posted_on < date(2026, 12, 1),
                ),
                *(
                    and_(Charge.posted_on == on, Charge.description == name)
                    for on, name in data.additional_no_receipt
                ),
            ),
        )
    )
    for (charge_id,) in rows:
        Simple(owner).no_receipt(charge_id, office)


def _rates(owner: OrgCaller) -> None:
    for on in RATE_DATES:
        rate = RateSave(on=on, base=Currency.USD, quote=Currency.PKR, rate=RATE, source=RATE_SOURCE)
        add_rate(rate, owner, Response(), None)


def _document(
    owner: OrgCaller,
    storage: Storage,
    path: Path,
    project_id: UUID | None = None,
    *,
    uploaded_paths: list[str] | None = None,
) -> tuple[UUID, Path]:
    """Put the file where an upload goes, and add it as an upload would, but start no job."""
    content = path.read_bytes()
    facts = inspect(content)
    storage_path = f"{owner.org_id}/{owner.user.id}/{uuid4()}"
    if uploaded_paths is not None:
        uploaded_paths.append(storage_path)
        if facts.content_type == PDF:
            uploaded_paths.extend(
                page_path(storage_path, number) for number in range(1, facts.page_count + 1)
            )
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


def recorded_work(sessions: sessionmaker[Session], storage: Storage, file_name: str) -> Work:
    """Replay the school fixtures or the recorded answers for an older sample company."""
    fixtures = SCHOOL / "answers.json"
    school = json.loads(fixtures.read_text(encoding="utf-8")) if fixtures.is_file() else {}
    entry = school.get(file_name)
    stem = Path(file_name).stem

    def answer(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        model = body["model"]
        looking = body.get("instructions") == prompt.LOOK_INSTRUCTIONS
        if entry is None:
            recorded = ANSWERS / f"{stem}.{model}{'.look' if looking else ''}.json"
            return httpx2.Response(200, json=json.loads(recorded.read_text(encoding="utf-8")))
        fields = entry["look" if looking else "reading"]
        return httpx2.Response(
            200,
            json={
                "id": "resp_sample",
                "object": "response",
                "created_at": 0,
                "model": model,
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "id": "msg_sample",
                        "role": "assistant",
                        "status": "completed",
                        "content": [
                            {"type": "output_text", "text": json.dumps(fields), "annotations": []}
                        ],
                    }
                ],
                "parallel_tool_calls": False,
                "tool_choice": "none",
                "tools": [],
            },
        )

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
        look="look" in entry
        if entry is not None
        else (ANSWERS / f"{stem}.{MODELS[0]}.look.json").is_file(),
    )
