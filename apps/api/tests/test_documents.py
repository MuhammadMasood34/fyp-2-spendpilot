"""Adding files: what is accepted, what is refused, and the same file twice."""

import io
from typing import Any
from uuid import uuid4

import psycopg
import pytest
from PIL import Image

from app.routers import documents
from tests.conftest import MakePerson, Person, Signer, Urls
from tests.desk import Desk, sample

RIDE = "04-zipway-ride.pdf"


@pytest.fixture
def boss(owner: MakePerson) -> Person:
    return owner("Northstar Labs", "PKR")


def png(width: int, height: int) -> bytes:
    out = io.BytesIO()
    Image.new("1", (width, height)).save(out, "PNG")
    return out.getvalue()


def test_a_new_file_is_saved_with_an_audit_event(boss: Person, desk: Desk, urls: Urls) -> None:
    project = boss.post("/v1/projects", {"name": "Harbor Clinics"}).json()
    added = desk.add(boss, RIDE, project_id=project["id"])
    assert added.status_code == 201
    document = added.json()["document"]
    assert document["status"] == "uploaded"
    detail = boss.get(f"/v1/documents/{document['id']}").json()
    assert detail["project_name"] == "Harbor Clinics"
    assert detail["added_by"] == "Test Person"
    assert detail["receipt"] is None
    with psycopg.connect(urls.admin) as connection:
        events = connection.execute(
            "select action from audit_events where entity_id = %s", [document["id"]]
        ).fetchall()
    assert events == [("document.added",)]


def test_the_exact_same_file_is_already_added(boss: Person, desk: Desk, signer: Signer) -> None:
    first = desk.add(boss, RIDE).json()["document"]
    kept = set(signer.files)
    again = desk.add(boss, "another name.pdf", sample(RIDE))
    assert again.status_code == 200
    assert again.json() == {"result": "already_added", "document": first}
    assert set(signer.files) == kept, "the second copy should be deleted, and only that"
    assert len(boss.get("/v1/documents").json()["items"]) == 1


def test_repeating_the_request_gives_the_same_answer(
    boss: Person, desk: Desk, signer: Signer
) -> None:
    body = {"upload_id": desk.send(boss, sample(RIDE)), "file_name": RIDE}
    first, second = boss.post("/v1/documents", body), boss.post("/v1/documents", body)
    assert first.json() == second.json()
    assert first.status_code == second.status_code == 201
    assert any(path.endswith(body["upload_id"]) for path in signer.files)


def test_a_member_is_not_told_about_someone_elses_copy(
    boss: Person, desk: Desk, member_of: Any
) -> None:
    desk.add(boss, RIDE)
    member = member_of(boss)
    again = desk.add(member, RIDE)
    assert again.json() == {"result": "already_added", "document": None}


def test_a_member_is_told_about_a_duplicate_without_details(
    boss: Person, desk: Desk, member_of: Any
) -> None:
    desk.add_and_read(boss, RIDE)
    member = member_of(boss)
    ride = desk.add_and_read(member, "05-zipway-ride-photo.jpg")
    assert ride["duplicate"] == {"reason": "same_details", "original": None}
    assert RIDE not in str(ride)


def test_a_colleagues_upload_cannot_be_claimed(boss: Person, desk: Desk, member_of: Any) -> None:
    theirs = desk.send(boss, sample(RIDE))
    claimed = member_of(boss).post("/v1/documents", {"upload_id": theirs, "file_name": "x.pdf"})
    assert claimed.json()["code"] == "not_uploaded"


HEIC = b"\x00\x00\x00\x18ftypheic" + b"\x00" * 40


@pytest.mark.parametrize(
    ("content", "code"),
    [
        (HEIC, "heic"),
        (b"<html>hello</html>", "wrong_type"),
        (b"%PDF-1.7 not really", "damaged"),
        (b"\x89PNG\r\n\x1a\n not really", "damaged"),
        (png(20_000, 20_000), "too_many_pixels"),
    ],
)
def test_files_that_cannot_be_read_are_refused_and_deleted(
    boss: Person, desk: Desk, signer: Signer, content: bytes, code: str
) -> None:
    kept = set(signer.files)
    response = desk.add(boss, "receipt.jpg", content)
    assert response.status_code == 422
    assert response.json()["code"] == code
    assert set(signer.files) == kept
    assert boss.get("/v1/documents").json()["items"] == []


def test_heic_says_what_to_do(boss: Person, desk: Desk) -> None:
    assert desk.add(boss, "IMG_1.HEIC", HEIC).json()["message"] == (
        "This photo is in HEIC format, which can't be read here. Use a JPEG, PNG, WebP or PDF."
    )


def test_a_file_that_is_too_large(boss: Person, desk: Desk) -> None:
    said = boss.post("/v1/documents/upload-url", {"size_bytes": 10 * 1024 * 1024 + 1})
    assert said.json()["code"] == "too_large"
    link = boss.post("/v1/documents/upload-url", {"size_bytes": 1}).json()
    path = f"{boss.org_id}/{_user(boss)}/{link['upload_id']}"
    desk.signer.files[path] = b"\xff\xd8\xff" + b"\x00" * (10 * 1024 * 1024)
    lied = boss.post("/v1/documents", {"upload_id": link["upload_id"], "file_name": "x.jpg"})
    assert lied.json()["code"] == "too_large"


def _user(person: Person) -> str:
    user_id: str = person.get("/v1/me").json()["id"]
    return user_id


def test_nothing_was_uploaded(boss: Person) -> None:
    response = boss.post("/v1/documents", {"upload_id": str(uuid4()), "file_name": "x.pdf"})
    assert response.status_code == 422
    assert response.json()["code"] == "not_uploaded"


def test_there_is_an_hourly_limit_for_each_person(
    boss: Person, desk: Desk, member_of: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(documents, "UPLOADS_PER_HOUR", 2)
    unused = desk.send(boss, sample("06-pixelbench-nov.pdf"))
    for name in (RIDE, "01-cloudharbor-dec.pdf"):
        assert desk.add(boss, name).status_code == 201
    response = boss.post("/v1/documents/upload-url", {"size_bytes": 10})
    assert response.status_code == 429
    assert response.json()["code"] == "too_many_uploads"
    # A link from before the limit does not get around it.
    late = boss.post("/v1/documents", {"upload_id": unused, "file_name": "x.pdf"})
    assert late.status_code == 429
    assert desk.add(member_of(boss), "07-pixelbench-dec.pdf").status_code == 201


def test_an_archived_project_cannot_be_chosen(boss: Person, desk: Desk) -> None:
    project = boss.post("/v1/projects", {"name": "Old"}).json()
    boss.patch(f"/v1/projects/{project['id']}", {"version": 1, "archived": True})
    assert desk.add(boss, RIDE, project_id=project["id"]).json()["code"] == "unknown_project"
    assert boss.get("/v1/project-names").json() == []


def test_links_to_the_file_and_its_pages(boss: Person, desk: Desk) -> None:
    added = desk.add(boss, RIDE).json()["document"]["id"]
    before = boss.get(f"/v1/documents/{added}/file").json()
    assert before["pages"] == []
    desk.read(boss, added, RIDE)
    after = boss.get(f"/v1/documents/{added}/file").json()
    assert "token=" in after["original"]
    assert len(after["pages"]) == 1
    photo = desk.add(boss, "03-clifton-grill.jpg").json()["document"]["id"]
    links = boss.get(f"/v1/documents/{photo}/file").json()
    assert links["pages"] == [links["original"]]


def test_the_list_is_in_pages_newest_first(boss: Person, desk: Desk) -> None:
    names = [RIDE, "01-cloudharbor-dec.pdf", "02-modelyard-dec.pdf"]
    for name in names:
        desk.add(boss, name)
    first = boss.get("/v1/documents?limit=2").json()
    rest = boss.get(f"/v1/documents?limit=2&cursor={first['next_cursor']}").json()
    seen = [item["file_name"] for item in first["items"] + rest["items"]]
    assert seen == names[::-1]
    assert rest["next_cursor"] is None
