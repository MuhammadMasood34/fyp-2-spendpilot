"""Organization A cannot see or change organization B's data through any endpoint."""

from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.db import make_engine, make_sessions
from app.repositories.people import OrganizationRepository
from app.repositories.work import ClientRepository, InvitationRepository, ProjectRepository
from tests.conftest import MakePerson, Person, Urls, invite


@dataclass
class Target:
    """Organization B, with the ids an attacker in A might have got hold of."""

    boss: Person
    project: dict[str, Any]
    client: dict[str, Any]
    invitation: dict[str, Any]

    @property
    def secrets(self) -> list[str]:
        return [
            str(self.boss.org_id),
            self.project["id"],
            self.client["id"],
            self.invitation["id"],
            "Secret",
            self.invitation["email"],
        ]


@pytest.fixture(scope="module")
def a(owner: MakePerson) -> Person:
    return owner("Org A")


@pytest.fixture(scope="module")
def b(owner: MakePerson) -> Target:
    boss = owner("Secret Org B")
    client = boss.post("/v1/clients", {"name": "Secret client"}).json()
    project = boss.post("/v1/projects", {"name": "Secret project", "client_id": client["id"]})
    invitation = invite(boss, f"secret-{uuid4().hex}@example.com")
    return Target(boss, project.json(), client, invitation)


def shows_nothing(response: Any, b: Target) -> None:
    for secret in b.secrets:
        assert secret not in response.text


@pytest.mark.parametrize("path", ["/v1/projects", "/v1/clients", "/v1/invitations", "/v1/me"])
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
]


@pytest.mark.parametrize(("method", "path", "body"), ORG_ENDPOINTS)
def test_naming_their_organization_in_the_header_is_refused(
    a: Person, b: Target, method: str, path: str, body: Any
) -> None:
    path = path.format(
        project=b.project["id"], client=b.client["id"], invitation=b.invitation["id"]
    )
    theirs = a.request(method, path, json=body, headers={"X-Org-Id": str(b.boss.org_id)})
    nothing = a.request(method, path, json=body, headers={"X-Org-Id": str(uuid4())})
    assert theirs.status_code == 403
    assert theirs.json() == nothing.json()
    shows_nothing(theirs, b)


def test_a_member_cannot_do_what_an_owner_can(b: Target, member_of: Any) -> None:
    member = member_of(b.boss)
    for method, path, body in ORG_ENDPOINTS:
        path = path.format(
            project=b.project["id"], client=b.client["id"], invitation=b.invitation["id"]
        )
        response = member.request(method, path, json=body)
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
        (method, path.replace("{project}", "{id}").replace("{client}", "{id}"))
        for method, path, _ in ORG_ENDPOINTS
    }
    covered = {(method, path.replace("{invitation}", "{id}")) for method, path in covered}
    schema = api.get("/openapi.json").json()["paths"]
    real = set()
    for path, methods in schema.items():
        if path in personal or not path.startswith("/v1"):
            continue
        for name in ("project_id", "client_id", "invitation_id"):
            path = path.replace(f"{{{name}}}", "{id}")
        real |= {(method.upper(), path) for method in methods}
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
        assert ClientRepository(session, a.org_id).names({UUID(b.client["id"])}) == {}
        assert OrganizationRepository(session).membership(b.boss.org_id, uuid4()) is None  # type: ignore[arg-type]
    engine.dispose()
