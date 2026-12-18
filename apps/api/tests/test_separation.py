"""Organization A cannot see or change organization B's data through any endpoint."""

import re
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.bank import Bank
from app.db import make_engine, make_sessions
from app.domain.duplicates import Fingerprint
from app.domain.money import Currency
from app.models import Charge
from app.repositories.bank import AccountRepository, ImportRepository
from app.repositories.people import OrganizationRepository
from app.repositories.receipts import (
    DocumentRepository,
    ExtractionRepository,
    ProjectNameRepository,
    ReceiptRepository,
    VendorRepository,
)
from app.repositories.work import ClientRepository, InvitationRepository, ProjectRepository
from tests.conftest import MakePerson, Person, Signer, Urls, invite
from tests.desk import Desk
from tests.teller import (
    STATEMENT,
    bring_in,
    charge_called,
    open_account,
    send,
    type_sample_rates,
)

SECRET_FILE = "01-cloudharbor-dec.pdf"


@dataclass
class Target:
    """Organization B, with the ids an attacker in A might have got hold of."""

    boss: Person
    project: dict[str, Any]
    client: dict[str, Any]
    invitation: dict[str, Any]
    document: dict[str, Any]
    charge: dict[str, Any]

    @property
    def secrets(self) -> list[str]:
        return [
            str(self.boss.org_id),
            self.project["id"],
            self.client["id"],
            self.invitation["id"],
            "Secret",
            self.invitation["email"],
            self.document["id"],
            self.document["receipt"]["id"],
            self.document["receipt"]["vendor"]["id"],
            "cloudharbor",
            "Cloudharbor",
            "CLOUDHARBOR",
            self.charge["id"],
            self.charge["account"]["id"],
            self.document["bank"]["match"]["id"],
        ]

    def fill(self, path: str) -> str:
        """Put B's ids into a path."""
        return path.format(
            project=self.project["id"],
            client=self.client["id"],
            invitation=self.invitation["id"],
            document=self.document["id"],
            receipt=self.document["receipt"]["id"],
            charge=self.charge["id"],
            match=self.document["bank"]["match"]["id"],
        )


@pytest.fixture(scope="module")
def a(owner: MakePerson) -> Person:
    return owner("Org A")


@pytest.fixture(scope="module")
def b(owner: MakePerson, signer: Signer, app_sessions: sessionmaker[Session]) -> Target:
    boss = owner("Secret Org B")
    client = boss.post("/v1/clients", {"name": "Secret client"}).json()
    project = boss.post("/v1/projects", {"name": "Secret project", "client_id": client["id"]})
    invitation = invite(boss, f"secret-{uuid4().hex}@example.com")
    document = Desk(signer, app_sessions).add_and_read(boss, SECRET_FILE)
    bring_in(boss, open_account(boss, name="Secret account"), STATEMENT)
    type_sample_rates(boss)
    document = boss.get(f"/v1/documents/{document['id']}").json()
    charge = charge_called(boss, "CLOUDHARBOR")
    return Target(boss, project.json(), client, invitation, document, charge)


def shows_nothing(response: Any, b: Target) -> None:
    for secret in b.secrets:
        assert secret not in response.text


@pytest.mark.parametrize(
    "path",
    [
        "/v1/projects",
        "/v1/clients",
        "/v1/invitations",
        "/v1/me",
        "/v1/documents",
        "/v1/documents?done=true",
        "/v1/vendors",
        "/v1/project-names",
        "/v1/accounts",
        "/v1/charges",
        "/v1/charges?q=cloud",
        "/v1/fx-rates",
    ],
)
def test_lists_hold_only_your_own(a: Person, b: Target, path: str) -> None:
    response = a.get(path)
    assert response.status_code == 200
    shows_nothing(response, b)


def test_reading_their_project_by_id_looks_like_it_does_not_exist(a: Person, b: Target) -> None:
    theirs = a.get(f"/v1/projects/{b.project['id']}")
    nothing = a.get(f"/v1/projects/{uuid4()}")
    assert theirs.status_code == nothing.status_code == 404
    assert theirs.json() == nothing.json()


@pytest.mark.parametrize("kind", ["project", "client"])
def test_editing_theirs_fails_and_changes_nothing(a: Person, b: Target, kind: str) -> None:
    row = getattr(b, kind)
    response = a.patch(f"/v1/{kind}s/{row['id']}", {"version": 1, "name": "taken"})
    assert response.status_code == 404
    still = b.boss.get(f"/v1/{kind}s").json()["items"]
    assert [item["name"] for item in still] == [f"Secret {kind}"]


def test_revoking_their_invitation_fails(a: Person, b: Target) -> None:
    assert a.post(f"/v1/invitations/{b.invitation['id']}/revoke").status_code == 404
    assert b.boss.get("/v1/invitations").json()["items"][0]["state"] == "pending"


def test_using_their_client_on_your_project_fails(a: Person, b: Target) -> None:
    made = a.post("/v1/projects", {"name": "Mine", "client_id": b.client["id"]})
    assert made.status_code == 422
    assert made.json()["field"] == "client_id"
    shows_nothing(made, b)
    mine = a.post("/v1/projects", {"name": "Mine"}).json()
    edit = a.patch(
        f"/v1/projects/{mine['id']}", {"version": mine["version"], "client_id": b.client["id"]}
    )
    assert edit.status_code == 422


def test_holding_their_link_is_not_enough(a: Person, b: Target) -> None:
    for step in ("preview", "accept"):
        response = a.post(f"/v1/invitations/{step}", {"token": b.invitation["token"]})
        assert response.status_code == 403
        assert response.json()["code"] == "wrong_email"
        shows_nothing(response, b)


NOBODY = str(uuid4())
PAIR = {"receipt_id": NOBODY, "version": 1}
RATE = {"on": "2026-12-01", "base": "USD", "quote": "PKR", "rate": "1", "source": "x"}
# These take a file instead of JSON.
FILES = {"/v1/statements/preview", "/v1/statements/import"}


def ask(person: Person, method: str, path: str, body: Any, **options: Any) -> Any:
    if path in FILES:
        return person.request(
            method,
            path,
            params={"account_id": NOBODY, "mapping": ""},
            content=b"Date,Description,Debit,Credit\n13/12/2026,SHOP,10,\n",
            **{**options, "headers": {"Content-Type": "text/csv", **options.get("headers", {})}},
        )
    return person.request(method, path, json=body, **options)


ORG_ENDPOINTS = [
    ("GET", "/v1/projects", None),
    ("POST", "/v1/projects", {"name": "x"}),
    ("GET", "/v1/projects/{project}", None),
    ("PATCH", "/v1/projects/{project}", {"version": 1, "name": "x"}),
    ("GET", "/v1/clients", None),
    ("POST", "/v1/clients", {"name": "x"}),
    ("PATCH", "/v1/clients/{client}", {"version": 1, "name": "x"}),
    ("GET", "/v1/invitations", None),
    ("POST", "/v1/invitations", {"email": "x@example.com", "role": "owner"}),
    ("POST", "/v1/invitations/{invitation}/revoke", None),
    ("GET", "/v1/accounts", None),
    ("POST", "/v1/accounts", {"name": "x", "currency": "USD"}),
    ("POST", "/v1/statements/preview", None),
    ("POST", "/v1/statements/import", None),
    ("GET", "/v1/charges", None),
    ("GET", "/v1/charges/{charge}", None),
    ("GET", "/v1/fx-rates", None),
    ("POST", "/v1/fx-rates/preview", RATE),
    ("POST", "/v1/fx-rates", RATE),
    ("GET", "/v1/receipts/{receipt}/candidates", None),
    ("POST", "/v1/matches", {**PAIR, "charge_id": NOBODY}),
    ("POST", "/v1/matches/reject", {**PAIR, "charge_ids": [NOBODY]}),
    ("POST", "/v1/matches/{match}/undo", None),
]

NAME = {"name": "x"}
# Everyone in the organization may use these, but a member only for receipts they added.
RECEIPT_ENDPOINTS = [
    ("GET", "/v1/documents", None),
    ("POST", "/v1/documents/upload-url", {"size_bytes": 10}),
    ("POST", "/v1/documents", {"upload_id": str(uuid4()), "file_name": "x"}),
    ("GET", "/v1/vendors", None),
    ("GET", "/v1/project-names", None),
    ("GET", "/v1/documents/{document}", None),
    ("GET", "/v1/documents/{document}/events", None),
    ("GET", "/v1/documents/{document}/file", None),
    ("POST", "/v1/documents/{document}/retry", None),
    ("POST", "/v1/documents/{document}/reject", None),
    ("POST", "/v1/documents/{document}/resolve-duplicate", {"action": "remove"}),
    ("PATCH", "/v1/receipts/{receipt}", {"version": 1, "invoice_number": "x"}),
    ("POST", "/v1/receipts/{receipt}/vendor/preview", NAME),
    ("POST", "/v1/receipts/{receipt}/vendor", {**NAME, "version": 1, "apply_to": "this"}),
]
ONE_RECEIPT = [item for item in RECEIPT_ENDPOINTS if "{" in item[1]]


@pytest.mark.parametrize(("method", "path", "body"), ONE_RECEIPT)
def test_their_receipt_looks_like_it_does_not_exist(
    a: Person, b: Target, method: str, path: str, body: Any
) -> None:
    theirs = a.request(method, b.fill(path), json=body)
    nothing = a.request(method, path.format(document=uuid4(), receipt=uuid4()), json=body)
    assert theirs.status_code == nothing.status_code == 404
    assert theirs.json() == nothing.json()
    shows_nothing(theirs, b)
    assert b.boss.get(f"/v1/documents/{b.document['id']}").json() == b.document


@pytest.mark.parametrize(("method", "path", "body"), ONE_RECEIPT)
def test_a_member_cannot_see_a_colleagues_receipt(
    b: Target, member_of: Any, method: str, path: str, body: Any
) -> None:
    member = member_of(b.boss)
    response = member.request(method, b.fill(path), json=body)
    assert response.status_code == 404
    assert b.boss.get(f"/v1/documents/{b.document['id']}").json() == b.document


def test_a_members_lists_hold_only_their_own(b: Target, member_of: Any) -> None:
    member = member_of(b.boss)
    for path in ("/v1/documents", "/v1/documents?done=true", "/v1/vendors"):
        body = member.get(path).json()
        assert body["items"] == []
        assert body.get("waiting", 0) == 0
    assert member.get("/v1/project-names").json() == [
        {"id": b.project["id"], "name": "Secret project"}
    ]


def test_their_upload_vendor_and_project_cannot_be_used(a: Person, b: Target, desk: Desk) -> None:
    content = b"\x89PNG not finished"
    theirs = desk.send(b.boss, content)
    stolen = a.post("/v1/documents", {"upload_id": theirs, "file_name": "x"})
    assert stolen.json()["code"] == "not_uploaded"

    mine = desk.add_and_read(a, "02-modelyard-dec.pdf")
    receipt = f"/v1/receipts/{mine['receipt']['id']}/vendor"
    vendor = {"vendor_id": b.document["receipt"]["vendor"]["id"]}
    for path, body in (
        (f"{receipt}/preview", vendor),
        (receipt, {**vendor, "version": 1, "apply_to": "this"}),
    ):
        response = a.post(path, body)
        assert response.status_code == 422
        assert response.json()["code"] == "unknown_vendor"
    upload = desk.add(a, "06-pixelbench-nov.pdf", project_id=b.project["id"])
    assert upload.json()["code"] == "unknown_project"


def test_their_bank_side_looks_like_it_does_not_exist(a: Person, b: Target, desk: Desk) -> None:
    receipt, match = b.document["receipt"], b.document["bank"]["match"]
    mine = desk.add_and_read(a, "07-pixelbench-dec.pdf")["receipt"]
    own = {"receipt_id": mine["id"], "version": 1}
    for method, path, body in (
        ("GET", f"/v1/charges/{b.charge['id']}", None),
        ("GET", f"/v1/receipts/{receipt['id']}/candidates", None),
        ("POST", f"/v1/matches/{match['id']}/undo", None),
        ("POST", "/v1/matches", {**PAIR, "receipt_id": receipt["id"], "charge_id": NOBODY}),
        ("POST", "/v1/matches", {**own, "charge_id": b.charge["id"]}),
        ("POST", "/v1/matches/reject", {**own, "charge_ids": [b.charge["id"]]}),
    ):
        response = a.request(method, path, json=body)
        assert response.status_code == 404, (path, response.text)
        shows_nothing(response, b)
    file = "Date,Description,Debit,Credit\n13/12/2026,PLANTED,10,\n"
    for step in ("preview", "import"):
        response = send(a, step, b.charge["account"]["id"], file)
        assert response.status_code == 404
        shows_nothing(response, b)
    assert b.boss.get(f"/v1/documents/{b.document['id']}").json() == b.document
    assert b.boss.get("/v1/charges?q=planted").json()["charges"] == 0


def test_a_rate_in_one_organization_changes_nothing_in_another(a: Person, b: Target) -> None:
    a.post("/v1/fx-rates", {**RATE, "on": "2026-12-08", "rate": "1"})
    assert b.boss.get(f"/v1/charges/{b.charge['id']}").json()["rate"]["rate"] == "281.5"
    assert [item["rate"] for item in a.get("/v1/fx-rates").json()["items"]] == ["1"]


def test_the_same_file_in_two_organizations_is_two_receipts(a: Person, desk: Desk) -> None:
    """Saying "Already added" here would tell A what B has."""
    assert desk.add(a, SECRET_FILE).json()["result"] == "added"


@pytest.mark.parametrize(("method", "path", "body"), ORG_ENDPOINTS + RECEIPT_ENDPOINTS)
def test_naming_their_organization_in_the_header_is_refused(
    a: Person, b: Target, method: str, path: str, body: Any
) -> None:
    path = b.fill(path)
    theirs = ask(a, method, path, body, headers={"X-Org-Id": str(b.boss.org_id)})
    nothing = ask(a, method, path, body, headers={"X-Org-Id": str(uuid4())})
    assert theirs.status_code == 403
    assert theirs.json() == nothing.json()
    shows_nothing(theirs, b)


def test_a_member_cannot_do_what_an_owner_can(b: Target, member_of: Any) -> None:
    member = member_of(b.boss)
    for method, path, body in ORG_ENDPOINTS:
        response = ask(member, method, b.fill(path), body)
        assert response.status_code == 403, (method, path)
        assert response.json()["code"] == "no_permission"


def test_every_organization_endpoint_is_in_the_list_above(api: TestClient) -> None:
    """A new endpoint fails here until it gets a separation test."""
    personal = {
        "/v1/me",
        "/v1/organizations",
        "/v1/invitations/preview",
        "/v1/invitations/accept",
    }
    covered = {
        (method, re.sub(r"{\w+}", "{id}", path))
        for method, path, _ in ORG_ENDPOINTS + RECEIPT_ENDPOINTS
    }
    schema = api.get("/openapi.json").json()["paths"]
    real = set()
    for path, methods in schema.items():
        if path in personal or not path.startswith("/v1"):
            continue
        real |= {(method.upper(), re.sub(r"{\w+}", "{id}", path)) for method in methods}
    assert real == covered


def test_the_first_lock_holds_without_the_second(urls: Urls, a: Person, b: Target) -> None:
    """As a superuser, row-level security does nothing. The repositories must still filter."""
    assert a.org_id
    engine = make_engine(urls.admin, variable="TEST", pool_size=1)
    with make_sessions(engine)() as session:
        theirs = [
            ProjectRepository(session, a.org_id).get(UUID(b.project["id"])),
            ProjectRepository(session, a.org_id).get_for_update(UUID(b.project["id"])),
            ClientRepository(session, a.org_id).get(UUID(b.client["id"])),
            InvitationRepository(session, a.org_id).get(UUID(b.invitation["id"])),
        ]
        assert theirs == [None] * 4
        for repository in (ProjectRepository, ClientRepository, InvitationRepository):
            rows, _ = repository(session, a.org_id).page(limit=100, cursor=None)
            assert {row.org_id for row in rows} <= {a.org_id}
        document_id = UUID(b.document["id"])
        receipt_id = UUID(b.document["receipt"]["id"])
        vendor_id = UUID(b.document["receipt"]["vendor"]["id"])
        documents = DocumentRepository(session, a.org_id)
        receipts = ReceiptRepository(session, a.org_id)
        assert documents.row(document_id) is None
        assert documents.progress(document_id) is None
        assert documents.opened(document_id) is None
        theirs_file = DocumentRepository(session, b.boss.org_id).get(document_id)  # type: ignore[arg-type]
        assert theirs_file
        same_picture = Fingerprint(uuid4(), theirs_file.image_hash, None, None, None, None)
        mine = documents.by_sha256(theirs_file.sha256)
        assert mine is None or mine.org_id == a.org_id
        assert document_id not in {
            found.document_id for found in documents.might_be_duplicates(same_picture)
        }
        assert documents.copies_of(document_id) == []
        assert documents.get_for_update(document_id) is None
        for done in (False, True):
            listed, _ = documents.inbox(done=done, limit=100, cursor=None)
            assert {row.document.org_id for row in listed} <= {a.org_id}
        assert receipts.get_for_update(receipt_id) is None
        assert receipts.of_document(document_id) is None
        assert receipts.lines(receipt_id) == []
        assert receipts.count_of_vendor(vendor_id, besides=uuid4()) == 0
        assert receipts.of_vendor_for_update(vendor_id, besides=uuid4()) == []
        receipts.replace_lines(receipt_id, [])
        assert ReceiptRepository(session, b.boss.org_id).lines(receipt_id)  # type: ignore[arg-type]
        assert ExtractionRepository(session, a.org_id).newest(document_id) is None
        vendors = VendorRepository(session, a.org_id)
        assert vendors.get(vendor_id) is None
        assert vendor_id not in {vendor.id for vendor in vendors.known()}
        assert vendor_id not in vendors.currencies_used()
        assert vendor_id not in {vendor.id for vendor in vendors.all_for_update()}
        charge_id, match = UUID(b.charge["id"]), b.document["bank"]["match"]
        bank = Bank(session, a.org_id, None, Currency.USD)
        assert bank.charges.get(charge_id) is None
        assert bank.charges.opened(charge_id) is None
        listed_charges, _ = bank.charges.listed([], limit=100, cursor=None)
        assert {row.charge.org_id for row in listed_charges} <= {a.org_id}
        span = (date(2026, 1, 1), date(2026, 12, 31))
        assert {row.org_id for row in bank.charges.between(*span)} <= {a.org_id}
        pair = {Currency.USD, Currency.PKR}
        assert bank.charges.needing_rate(Currency.USD, pair, *span) == []
        assert bank.charges.totals([Charge.id == charge_id]).charges == 0
        assert bank.charges.months() == []
        assert bank.charges.any() is False
        assert bank.matches.get(UUID(match["id"])) is None
        assert bank.matches.pair(receipt_id, charge_id) is None
        assert bank.matches.of_receipt(receipt_id, "proposed") == []
        assert bank.matches.of_charges([charge_id]) == {}
        assert bank.matches.confirmed_amounts(charge_id) == []
        assert bank.matches.confirmed() == []
        assert bank.matches.undecided_and_rejected() == []
        assert all(rate.rate == 1 for rate in bank.rates.all())
        assert bank.candidates(receipt_id) == []
        accounts = AccountRepository(session, a.org_id).in_order()
        assert {account.org_id for account in accounts} <= {a.org_id}
        assert ImportRepository(session, a.org_id).latest(UUID(b.charge["account"]["id"])) is None
        names = ProjectNameRepository(session, a.org_id)
        assert names.name(UUID(b.project["id"])) is None
        assert UUID(b.project["id"]) not in {project_id for project_id, _ in names.active()}
        assert ClientRepository(session, a.org_id).names({UUID(b.client["id"])}) == {}
        assert OrganizationRepository(session).membership(b.boss.org_id, uuid4()) is None  # type: ignore[arg-type]
    engine.dispose()
