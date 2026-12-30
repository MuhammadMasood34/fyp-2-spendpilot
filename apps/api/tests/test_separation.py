"""Organization A cannot see or change organization B's data through any endpoint."""

import re
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.bank import Bank
from app.db import make_engine, make_sessions
from app.domain.duplicates import Fingerprint
from app.domain.money import Currency
from app.models import Charge
from app.repositories.bank import AccountRepository, CashRepository, ImportRepository
from app.repositories.people import OrganizationRepository
from app.repositories.receipts import (
    DocumentRepository,
    ExtractionRepository,
    ProjectNameRepository,
    ReceiptRepository,
    VendorRepository,
)
from app.repositories.splits import (
    ProjectLineRepository,
    RuleRepository,
    SplitRepository,
    StatementRepository,
    last_event,
)
from app.repositories.work import ClientRepository, InvitationRepository, ProjectRepository
from tests.conftest import MakePerson, Person, Signer, Urls, invite
from tests.desk import Desk
from tests.splitter import issue, shares, split_charge, statement_for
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
    rule: dict[str, Any]
    statement: dict[str, Any]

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
            self.rule["id"],
            self.statement["id"],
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
            rule=self.rule["id"],
            statement=self.statement["id"],
            vendor=self.document["receipt"]["vendor"]["id"],
            account=self.charge["account"]["id"],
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
    charge = charge_called(boss, "CLOUDHARBOR")
    project_id = project.json()["id"]
    assert split_charge(boss, charge["id"], shares((project_id, 10_000))).status_code == 200
    vendor = boss.get(f"/v1/documents/{document['id']}").json()["receipt"]["vendor"]["id"]
    rule = boss.post(
        "/v1/rules", {"vendor_id": vendor, "split": shares((project_id, 10_000))}
    ).json()
    statement = statement_for(boss, project_id, charge["posted_on"])
    statement = issue(boss, statement).json()
    document = boss.get(f"/v1/documents/{document['id']}").json()
    charge = charge_called(boss, "CLOUDHARBOR")
    return Target(boss, project.json(), client, invitation, document, charge, rule, statement)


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
        "/v1/rules",
        "/v1/rules/vendors",
        "/v1/overview",
        "/v1/overview?month=2026-12-01",
        "/v1/money-finder",
        "/v1/home",
        "/v1/home?month=2026-12-01",
        "/v1/receipt-list",
        "/v1/bank-check",
        "/v1/project-costs",
        "/v1/subscriptions",
        "/v1/team",
        "/v1/payments",
        "/v1/export/receipts.csv",
        "/v1/export/bank.csv",
        "/v1/email-address",
    ],
)
def test_lists_hold_only_your_own(a: Person, b: Target, path: str) -> None:
    response = a.get(path)
    assert response.status_code == 200
    shows_nothing(response, b)


@pytest.mark.parametrize(
    "question",
    [
        "Where did most money go?",
        "What can I bill Harbor?",
        "Which receipts are missing?",
        "What renews next?",
        "How much did Secret project cost?",
    ],
)
def test_ask_answers_only_from_your_own(a: Person, b: Target, question: str) -> None:
    response = a.post("/v1/ask", {"question": question})
    assert response.status_code == 200
    assert response.json()["by_ai"] is False, "the four questions never need the model"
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


VERSION = {"version": 1}
EQUAL = {"method": "equal", "parts": [{"project_id": NOBODY}]}
SHEET = {"version": 1, "markup_bp": 0}
# Phase 3: approving, cash, splits, rules and client statements. Owners only.
SPLIT_ENDPOINTS = [
    ("POST", "/v1/receipts/{receipt}/approve", {**VERSION, "charge_id": NOBODY}),
    ("POST", "/v1/receipts/{receipt}/approve/undo", VERSION),
    ("POST", "/v1/receipts/{receipt}/cash", VERSION),
    ("POST", "/v1/receipts/{receipt}/cash/undo", VERSION),
    ("GET", "/v1/charges/{charge}/split", None),
    ("PUT", "/v1/charges/{charge}/split", {"based_on": 1, "split": EQUAL}),
    ("POST", "/v1/charges/{charge}/split/restore", {"based_on": 1, "version": 1}),
    ("GET", "/v1/charges/{charge}/split-history", None),
    ("POST", "/v1/splits/preview", {"charge_id": NOBODY, "split": EQUAL}),
    ("GET", "/v1/rules", None),
    ("POST", "/v1/rules", {"vendor_id": NOBODY, "split": EQUAL}),
    ("PATCH", "/v1/rules/{rule}", {**VERSION, "enabled": False}),
    ("POST", "/v1/rules/{rule}/preview", None),
    ("GET", "/v1/rules/vendors", None),
    ("PATCH", "/v1/vendors/{vendor}/monthly", {**VERSION, "monthly": True}),
    ("GET", "/v1/projects/{project}/summary", None),
    ("GET", "/v1/projects/{project}/statements", None),
    ("POST", "/v1/projects/{project}/statements", {"period": "2026-12-01"}),
    ("GET", "/v1/statements/{statement}", None),
    ("PATCH", "/v1/statements/{statement}", SHEET),
    ("POST", "/v1/statements/{statement}/issue", SHEET),
    ("POST", "/v1/statements/{statement}/void", SHEET),
    ("GET", "/v1/statements/{statement}/csv", None),
    # The simple screens
    (
        "POST",
        "/v1/receipts/{receipt}/save",
        {**VERSION, "shares": [{"project_id": NOBODY, "share_bp": 10_000}]},
    ),
    ("POST", "/v1/receipts/{receipt}/use-bank", {"charge_id": NOBODY}),
    ("POST", "/v1/charges/{charge}/no-receipt", {"project_id": NOBODY}),
    ("GET", "/v1/projects/{project}/costs", None),
    ("GET", "/v1/projects/{project}/bill", None),
    ("GET", "/v1/projects/{project}/bill.csv", None),
]
ONE_OF_THEIRS = [item for item in SPLIT_ENDPOINTS if "{" in item[1]]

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
    ("GET", "/v1/accounts/holders", None),
    ("PATCH", "/v1/accounts/{account}", {"version": 1, "name": "x"}),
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
    ("GET", "/v1/overview", None),
    ("GET", "/v1/money-finder", None),
    ("POST", "/v1/money-finder/dismiss", {"key": "x"}),
    ("POST", "/v1/money-finder/restore", {"key": "x"}),
    ("POST", "/v1/sample/reset", None),
    ("POST", "/v1/sample/reimbursements", None),
    ("GET", "/v1/home", None),
    ("GET", "/v1/bank-check", None),
    ("GET", "/v1/project-costs", None),
    ("GET", "/v1/subscriptions", None),
    ("GET", "/v1/team", None),
    ("POST", "/v1/ask", {"question": "Where did most money go?"}),
    ("GET", "/v1/export/bank.csv", None),
    ("GET", "/v1/payments", None),
    ("GET", "/v1/payments/{document}", None),
    ("POST", "/v1/payments/{document}/choose", {"charge_id": NOBODY}),
    ("POST", "/v1/payments/{document}/remove", None),
    *SPLIT_ENDPOINTS,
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
    ("POST", "/v1/documents/{document}/read-again", None),
    ("POST", "/v1/documents/{document}/resolve-duplicate", {"action": "remove"}),
    ("PATCH", "/v1/receipts/{receipt}", {"version": 1, "invoice_number": "x"}),
    ("POST", "/v1/receipts/{receipt}/vendor/preview", NAME),
    ("POST", "/v1/receipts/{receipt}/vendor", {**NAME, "version": 1, "apply_to": "this"}),
    ("GET", "/v1/receipt-list", None),
    ("GET", "/v1/documents/{document}/plain", None),
    ("GET", "/v1/export/receipts.csv", None),
    ("GET", "/v1/email-address", None),
    ("GET", "/v1/paybacks", None),
    ("POST", "/v1/documents/{document}/payback", None),
]
ORG_ENDPOINTS.append(("POST", "/v1/documents/{document}/checked", None))
ORG_ENDPOINTS.append(("POST", "/v1/payment-flags/{charge}/decide", {"decision": "fine"}))
ORG_ENDPOINTS += [
    ("GET", "/v1/projects/{project}/invoices", None),
    ("POST", "/v1/projects/{project}/invoices", {"fee_percent": 0}),
    ("POST", "/v1/invoices/{statement}/cancel", {"version": 1}),
    ("GET", "/v1/invoices/{statement}/pdf", None),
    ("POST", "/v1/payments/{document}/invoice", {"statement_id": None}),
    ("POST", "/v1/paybacks/{statement}/approve", {"project_id": str(uuid4())}),
    ("POST", "/v1/paybacks/{statement}/decline", {"reason": "x"}),
    ("POST", "/v1/paybacks/{statement}/paid", {}),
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


def everything_of(b: Target) -> list[Any]:
    """What B sees of its own splits, rules and statement."""
    return [
        b.boss.get(f"/v1/documents/{b.document['id']}").json(),
        b.boss.get(f"/v1/charges/{b.charge['id']}").json(),
        b.boss.get(f"/v1/charges/{b.charge['id']}/split-history").json(),
        b.boss.get("/v1/rules").json(),
        b.boss.get("/v1/rules/vendors").json(),
        b.boss.get(f"/v1/statements/{b.statement['id']}").json(),
        b.boss.get(f"/v1/projects/{b.project['id']}/statements").json(),
    ]


@pytest.mark.parametrize(("method", "path", "body"), ONE_OF_THEIRS)
def test_their_splits_rules_and_statements_look_like_they_do_not_exist(
    a: Person, b: Target, method: str, path: str, body: Any
) -> None:
    before = everything_of(b)
    theirs = a.request(method, b.fill(path), json=body)
    nothing = a.request(
        method,
        path.format(
            receipt=uuid4(),
            charge=uuid4(),
            rule=uuid4(),
            vendor=uuid4(),
            project=uuid4(),
            statement=uuid4(),
        ),
        json=body,
    )
    assert theirs.status_code == nothing.status_code == 404, (path, theirs.text)
    assert theirs.json() == nothing.json()
    shows_nothing(theirs, b)
    assert everything_of(b) == before


def test_their_projects_vendors_and_charges_cannot_be_used_in_yours(
    owner: MakePerson, b: Target, desk: Desk
) -> None:
    a = owner("Org C")  # its own, because it imports a statement
    before = everything_of(b)
    mine = a.post("/v1/projects", {"name": "Mine"}).json()
    bring_in(a, open_account(a), STATEMENT)
    type_sample_rates(a)
    own_charge = charge_called(a, "CLOUDHARBOR")["id"]
    theirs = shares((b.project["id"], 10_000))
    for method, path, body, code in (
        ("PUT", f"/v1/charges/{own_charge}/split", {"based_on": None, "split": theirs}, 422),
        ("POST", "/v1/splits/preview", {"charge_id": own_charge, "split": theirs}, 422),
        ("POST", "/v1/splits/preview", {"charge_id": b.charge["id"], "split": EQUAL}, 404),
        (
            "POST",
            "/v1/rules",
            {
                "vendor_id": b.document["receipt"]["vendor"]["id"],
                "split": shares((mine["id"], 10_000)),
            },
            422,
        ),
    ):
        response = a.request(method, path, json=body)
        assert response.status_code == code, (path, response.text)
        shows_nothing(response, b)
    opened = desk.add_and_read(a, "07-pixelbench-dec.pdf")
    stolen = a.post(
        f"/v1/receipts/{opened['receipt']['id']}/approve",
        {
            "version": opened["receipt"]["version"],
            "charge_id": b.charge["id"],
            "split": shares((mine["id"], 10_000)),
        },
    )
    assert stolen.status_code == 404
    shows_nothing(stolen, b)
    assert everything_of(b) == before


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
        "/v1/sample",
    }
    covered = {
        (method, re.sub(r"{\w+}", "{id}", path))
        for method, path, _ in ORG_ENDPOINTS + RECEIPT_ENDPOINTS + APPROVAL_ENDPOINTS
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
        assert bank.charges.daily(*span) == {}
        assert bank.charges.unsplit_total(*span) == 0
        assert bank.charges.valued_in_other_currencies(Currency.USD) == []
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
        projects = ProjectRepository(session, a.org_id).in_order()
        assert {project.org_id for project in projects} <= {a.org_id}
        accounts = AccountRepository(session, a.org_id).in_order()
        assert {account.org_id for account in accounts} <= {a.org_id}
        assert ImportRepository(session, a.org_id).latest(UUID(b.charge["account"]["id"])) is None
        names = ProjectNameRepository(session, a.org_id)
        assert names.name(UUID(b.project["id"])) is None
        assert UUID(b.project["id"]) not in {project_id for project_id, _ in names.active()}
        assert ClientRepository(session, a.org_id).names({UUID(b.client["id"])}) == {}
        assert OrganizationRepository(session).membership(b.boss.org_id, uuid4()) is None  # type: ignore[arg-type]
        splits = SplitRepository(session, a.org_id)
        assert splits.current(charge_id) is None
        assert splits.current_for_update(charge_id) is None
        assert splits.versions(charge_id) == []
        assert splits.version(charge_id, 1) is None
        assert splits.current_of([charge_id]) == {}
        assert splits.next_version(charge_id) == 1
        assert splits.recent_for_vendor(vendor_id, uuid4(), 3) == []
        assert splits.delete_for_charge(charge_id) == []
        assert SplitRepository(session, b.boss.org_id).current(charge_id)  # type: ignore[arg-type]
        lines = ProjectLineRepository(session, a.org_id)
        project_id = UUID(b.project["id"])
        assert lines.of_project(project_id, *span) == []
        assert lines.spent([project_id], *span) == {}
        assert {vendor for vendor, _, _ in lines.charges_by_vendor(*span)} <= set()
        theirs_lines = ProjectLineRepository(session, b.boss.org_id).of_project(project_id, *span)  # type: ignore[arg-type]
        assert theirs_lines
        assert lines.by_ids([item.line.id for item in theirs_lines]) == []
        rules = RuleRepository(session, a.org_id)
        assert rules.get(UUID(b.rule["id"])) is None
        assert rules.in_order() == []
        assert rules.for_vendor(vendor_id, enabled_only=False) == []
        assert rules.vendors() == [] or {v.org_id for v in rules.vendors()} == {a.org_id}
        # Give B an unsplit charge from that vendor, in this transaction only, so a missing
        # filter would show it.
        lone = session.scalar(
            select(Charge)
            .where(Charge.org_id == b.boss.org_id, Charge.vendor_id.is_(None))
            .limit(1)
        )
        assert lone is not None
        lone.vendor_id = vendor_id
        session.flush()
        assert RuleRepository(session, b.boss.org_id).unsplit_charges(vendor_id, 10)  # type: ignore[arg-type]
        assert rules.unsplit_charges(vendor_id, 10) == []
        assert RuleRepository(session, b.boss.org_id).unsplit_without_vendor(500)  # type: ignore[arg-type]
        assert {charge.org_id for charge, _ in rules.unsplit_without_vendor(500)} <= {a.org_id}
        statements = StatementRepository(session, a.org_id)
        statement_id = UUID(b.statement["id"])
        assert statements.get(statement_id) is None
        assert statements.of_project(project_id) == []
        assert statements.draft_for(project_id, date(2026, 12, 1)) is None
        assert statements.line_ids(statement_id) == []
        assert statements.held(item.line.id for item in theirs_lines) == []
        assert statements.forget_voided([item.line.id for item in theirs_lines]) == []
        assert statements.taken_line_ids(uuid4()) == set()
        cash = CashRepository(session, a.org_id)
        assert cash.receipts() == []
        assert cash.status_of(receipt_id) is None
        assert cash.account("PKR") is None or cash.account("PKR").org_id == a.org_id  # type: ignore[union-attr]
        assert last_event(session, a.org_id, document_id, "document.approved") is None
        assert last_event(session, a.org_id, statement_id, "statement.issued") is None
        assert last_event(session, b.boss.org_id, statement_id, "statement.issued")  # type: ignore[arg-type]
    engine.dispose()


# Approvals: anyone in the company may use these, except where an owner is needed.
APPROVAL_ENDPOINTS = [
    ("GET", "/v1/departments", None),
    ("POST", "/v1/departments", {"name": "Planted"}),
    ("PUT", "/v1/departments/{department}/head", {"user_id": "{user}"}),
    ("PUT", "/v1/members/{user}/department", {"department_id": None}),
    ("GET", "/v1/approvals", None),
    ("GET", "/v1/approval-links", None),
    ("POST", "/v1/approvals", {"title": "x", "kind": "other", "to_department_id": "{department}"}),
    ("GET", "/v1/approvals/{request}", None),
    ("GET", "/v1/approvals/{request}/file", None),
    ("GET", "/v1/approvals/{request}/receipt-file", None),
    ("POST", "/v1/approvals/{request}/approve", {"version": 1}),
    (
        "POST",
        "/v1/approvals/{request}/forward",
        {"version": 1, "note": "x", "to_user_id": "{user}"},
    ),
    ("POST", "/v1/approvals/{request}/reject", {"version": 1, "reason": "x"}),
]


@dataclass
class Approvals:
    """Organization B's department, the person in it and a request sent there."""

    boss: Person
    user: str
    department: str
    request: str

    def fill(self, value: Any) -> Any:
        if isinstance(value, str):
            return value.format(user=self.user, department=self.department, request=self.request)
        if isinstance(value, dict):
            return {key: self.fill(item) for key, item in value.items()}
        return value


@pytest.fixture(scope="module")
def b_approvals(owner: MakePerson, member_of: Any) -> Approvals:
    boss = owner("Secret Org B")
    helper = member_of(boss)
    made = boss.post("/v1/departments", {"name": "Secret department"}).json()["departments"][0]
    user = helper.get("/v1/me").json()["id"]
    boss.request("PUT", f"/v1/members/{user}/department", json={"department_id": made["id"]})
    sent = boss.post(
        "/v1/approvals",
        {
            "title": "Secret request",
            "kind": "payment",
            "amount": {"amount_minor": 777_00, "currency": "USD"},
            "to_department_id": made["id"],
        },
    )
    assert sent.status_code == 201, sent.text
    return Approvals(boss, user, made["id"], sent.json()["id"])


@pytest.mark.parametrize(("method", "path", "body"), APPROVAL_ENDPOINTS)
def test_their_departments_and_approvals_look_like_they_do_not_exist(
    a: Person, member_of: Any, b_approvals: Approvals, method: str, path: str, body: Any
) -> None:
    secrets = [b_approvals.user, b_approvals.department, b_approvals.request, "Secret"]
    for person in (a, member_of(a)):
        response = ask(person, method, b_approvals.fill(path), b_approvals.fill(body))
        assert response.status_code in (200, 201, 403, 404, 409, 422), (method, path)
        if response.status_code in (200, 201):
            assert method == "GET" or path in ("/v1/departments", "/v1/approvals"), (
                method,
                path,
            )
        for secret in secrets:
            assert secret not in response.text, (method, path)
    # B's request is untouched.
    still = b_approvals.boss.get(f"/v1/approvals/{b_approvals.request}").json()
    assert still["state"] == "waiting"
    assert still["version"] == 1
