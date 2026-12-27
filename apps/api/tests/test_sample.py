"""The sample company: made-up data, kept apart, read from recorded answers, reset on request."""

from typing import Any
from uuid import UUID, uuid4

import pytest

from app import sample
from tests.conftest import MakePerson, Person, Signer, Urls
from tests.desk import SAMPLES, Desk
from tests.test_reading import rows


@pytest.fixture(scope="module")
def visitor(person: MakePerson) -> Person:
    """Someone who opened the sample company. Made once: reading ten receipts takes a moment."""
    made = person()
    opened = made.post("/v1/sample")
    assert opened.status_code == 201, opened.text
    made.org_id = UUID(opened.json()["id"])
    return made


def test_it_is_clearly_a_sample_and_kept_apart(visitor: Person) -> None:
    listed = visitor.get("/v1/me").json()["organizations"]
    assert [(item["name"], item["is_sample"], item["role"]) for item in listed] == [
        ("Northstar Labs (sample)", True, "owner")
    ]
    again = visitor.post("/v1/sample")
    assert again.status_code == 200, "asking again opens the same one"
    assert again.json()["id"] == str(visitor.org_id)


def test_it_is_read_from_recorded_answers_without_the_demo_receipts(visitor: Person) -> None:
    inbox: list[Any] = []
    for done in ("false", "true"):
        inbox += visitor.get(f"/v1/documents?done={done}&limit=100").json()["items"]
    names = sorted(item["file_name"] for item in inbox)
    extra = (*sample.PROOFS, *sample.TO_CHECK, sample.PAYBACK)
    assert names == sorted([*(path.name for path in sample.receipts()), *extra])
    assert "03-clifton-grill.jpg" not in names
    assert "05-zipway-ride-photo.jpg" not in names
    assert "01-cloudharbor-dec.pdf" not in names
    assert len(names) == 11
    # A person saved each receipt, as on the Receipts screen. The two the receipt check asks about
    # wait for a person, and the client's payment proofs are read.
    status = {item["file_name"]: item["status"] for item in inbox}
    assert {status[name] for name in status if name not in extra} == {"approved"}
    assert {status[name] for name in sample.TO_CHECK} == {"needs_check"}
    assert {status[name] for name in sample.PROOFS} == {"ready"}
    assert status[sample.PAYBACK] in ("needs_check", "ready")


def test_it_keeps_its_made_up_rate_and_values_every_charge(visitor: Person) -> None:
    rates = visitor.get("/v1/fx-rates?limit=100").json()["items"]
    assert {(rate["rate"], rate["source"]) for rate in rates} == {("281.5", "Sample data")}
    charges = visitor.get("/v1/charges?limit=100").json()
    assert charges["waiting_for_rate"] == 0
    rows = len((sample.SAMPLES / sample.STATEMENT).read_text().strip().splitlines()) - 1
    cash = 1  # the tea, paid in cash
    assert len(charges["items"]) == rows + cash, "every row of the file but the titles"


def test_its_overview_opens_on_its_latest_month(visitor: Person) -> None:
    seen = visitor.get("/v1/overview").json()
    assert seen["month"] == "2026-12-01"
    assert seen["total"]["amount_minor"] > 0
    assert {project["name"] for project in seen["projects"]} == {
        "Harbor Clinics",
        "Fleetline",
        "Souk Market",
        "Our office",
    }


def test_your_own_company_can_never_be_reset(owner: MakePerson) -> None:
    boss = owner("Real Books Ltd", "USD")
    refused = boss.post("/v1/sample/reset")
    assert refused.status_code == 403
    assert refused.json()["code"] == "not_sample"


def test_a_member_cannot_reset_it(visitor: Person, member_of: Any) -> None:
    member = member_of(visitor)
    refused = member.post("/v1/sample/reset")
    assert refused.status_code == 403
    assert refused.json()["code"] == "no_permission"


def test_a_reset_starts_again_and_keeps_the_old_one_untouched(
    person: MakePerson, urls: Urls
) -> None:
    someone = person()
    first = someone.post("/v1/sample").json()
    someone.org_id = UUID(first["id"])
    reset = someone.post("/v1/sample/reset")
    assert reset.status_code == 201, reset.text
    assert reset.json()["id"] != first["id"]
    listed = someone.get("/v1/me").json()["organizations"]
    assert [item["id"] for item in listed] == [reset.json()["id"]]
    # Nothing was deleted, and the reset is in the old one's history.
    assert rows(urls, "select count(*) from documents where org_id = %s", first["id"]) == [(11,)]
    assert rows(
        urls,
        "select action from audit_events where org_id = %s and action = 'sample.reset'",
        first["id"],
    ) == [("sample.reset",)]
    again = someone.post("/v1/sample/reset")
    assert again.status_code == 409, "the old copy can't be reset twice"


def test_these_bank_payments_have_no_receipt_besides_the_demo_ones(visitor: Person) -> None:
    check = visitor.get("/v1/bank-check").json()
    missing = sorted(row["name"] for row in check["missing"])
    assert missing == [
        "Clifton Grill",
        "Cloudharbor",
        "Codevault Team",
        "Codevault Team",
        "Greenleaf Wholesale",
        "Office Internet",
        "Skyline Imports",
        "Vidcall Pro",
    ]
    assert check["found"] == []


def test_the_payment_check_flags_one_example_of_each_rule_and_no_normal_payment(
    visitor: Person,
) -> None:
    flags = visitor.get("/v1/bank-check").json()["flags"]
    assert sorted(flag["name"] for flag in flags) == [
        "Codevault Team",
        "Greenleaf Wholesale",
        "Skyline Imports",
    ]


def test_it_has_a_paid_and_an_unpaid_invoice(visitor: Person) -> None:
    projects = {item["name"]: item["id"] for item in visitor.get("/v1/projects").json()["items"]}
    souk = visitor.get(f"/v1/projects/{projects['Souk Market']}/invoices").json()
    fleetline = visitor.get(f"/v1/projects/{projects['Fleetline']}/invoices").json()
    assert [(item["label"], item["state"]) for item in souk["invoices"]] == [("INV-0001", "paid")]
    assert souk["invoices"][0]["total"]["amount_minor"] == 2_296_360
    assert souk["client_paid"]["amount_minor"] == 2_296_360
    assert [(item["label"], item["state"]) for item in fleetline["invoices"]] == [
        ("INV-0002", "unpaid")
    ]


def test_the_demo_proofs_one_arrives_and_the_edited_one_is_not_in_the_bank(
    visitor: Person, desk: Desk
) -> None:
    projects = {item["name"]: item["id"] for item in visitor.get("/v1/projects").json()["items"]}
    states = {}
    for name in ("25-paynest-harbor-paid.png", "26-paynest-harbor-edited.png"):
        content = (SAMPLES / "fake-check" / name).read_bytes()
        added = desk.add(
            visitor, name, content, kind="payment", project_id=projects["Harbor Clinics"]
        )
        assert added.status_code == 201, added.text
        document_id = added.json()["document"]["id"]
        desk.read(visitor, document_id, name)
        states[name] = visitor.get(f"/v1/payments/{document_id}").json()["state"]
    assert states == {
        "25-paynest-harbor-paid.png": "arrived",
        "26-paynest-harbor-edited.png": "not_in_bank",
    }


def test_the_office_is_close_to_its_budget_on_home(visitor: Person) -> None:
    budgets = visitor.get("/v1/home").json()["budgets"]
    assert [(item["name"], item["budget_state"]) for item in budgets] == [("Our office", "close")]


def test_it_has_one_pay_back_request_waiting(visitor: Person) -> None:
    paybacks = visitor.get("/v1/paybacks").json()["paybacks"]
    assert [(item["vendor"], item["state"]) for item in paybacks] == [("Hafeez Hardware", "asked")]


def test_it_has_departments_a_made_up_team_and_four_requests(visitor: Person) -> None:
    seen = visitor.get("/v1/departments").json()
    assert {item["name"]: len(item["people"]) for item in seen["departments"]} == {
        "Finance": 1,
        "HR": 1,
        "Logistics": 1,
        "Projects": 1,
    }
    placed = {item["name"]: item["department"] for item in seen["people"]}
    wanted = {"Sara Ahmed": "HR", "Ali Raza": "Logistics", "Hina Malik": "Finance"}
    assert placed.items() >= wanted.items()
    sent = visitor.get("/v1/approvals").json()["sent"]
    assert [(item["title"], item["where"]) for item in sent] == [
        ("Signed contract scan", "Waiting for Hina Malik (Finance)")
    ]
    every = {}
    for title, steps in (
        ("Diesel for delivery van", 1),
        ("New laptop for designer", 3),
        ("Team dinner", 2),
        ("Signed contract scan", 2),
    ):
        team = [item for item in visitor.get("/v1/team").json()["history"] if title in item["what"]]
        assert len(team) == steps, title
        every[title] = team
    assert [item["what"] for item in every["New laptop for designer"]][::-1] == [
        'sent "New laptop for designer" to Logistics',
        'approved "New laptop for designer" and sent it to Finance',
        'approved "New laptop for designer"',
    ]


def sign_in_as(api: Any, signer: Signer, urls: Urls, email: str) -> Person:
    """A sample person, signing in with the login their row has."""
    ((auth_id,),) = rows(urls, "select auth_id from users where email = %s", email)
    return Person(api, email, auth_id, signer.sign(signer.claims(auth_id, email)))


def test_a_sample_login_can_use_the_sample_company_only(
    person: MakePerson, owner: MakePerson, api: Any, signer: Signer, urls: Urls
) -> None:
    someone = person()
    opened = someone.post("/v1/sample")
    assert opened.status_code == 201, opened.text
    sample_id = opened.json()["id"]
    elsewhere = owner("Real Books Ltd", "USD")

    ali = sign_in_as(api, signer, urls, "ali.logistics@northstar.example")
    me = ali.get("/v1/me").json()
    assert me["sample_login"] is True
    assert [(item["id"], item["role"]) for item in me["organizations"]] == [(sample_id, "member")]
    ali.org_id = UUID(sample_id)
    waiting = ali.get("/v1/approvals").json()["waiting"]
    assert [item["title"] for item in waiting] == ["Diesel for delivery van"]

    refused = [
        ali.post("/v1/organizations", {"name": "Mine", "base_currency": "PKR", "timezone": "UTC"}),
        ali.post("/v1/sample"),
        ali.post("/v1/invitations/accept", {"token": "x" * 40}),
        ali.get("/v1/approvals", headers={"X-Org-Id": str(elsewhere.org_id)}),
        ali.post("/v1/sample/reset"),
    ]
    assert [response.status_code for response in refused] == [403] * 5
    # An older sample company it was added to is not open to it either.
    newer = person().post("/v1/sample")
    assert newer.status_code == 201
    assert ali.get("/v1/approvals").status_code == 403
    assert ali.get("/v1/me").json()["organizations"][0]["id"] == newer.json()["id"]


def test_without_the_password_the_sample_people_have_no_login(visitor: Person, urls: Urls) -> None:
    """No SAMPLE_LOGIN_PASSWORD in tests: nothing is sent to the sign-in service."""
    found = rows(
        urls, "select email from users where email like %s order by 1", "%@northstar.example"
    )
    assert found == [
        ("ali.logistics@northstar.example",),
        ("hina.finance@northstar.example",),
        ("sara.hr@northstar.example",),
    ]


def test_a_sample_login_never_sees_a_real_persons_name_or_email(
    api: Any, signer: Signer, urls: Urls
) -> None:
    def real(name: str) -> Person:
        auth_id = uuid4()
        email = f"{auth_id.hex[:12]}@example.com"
        token = signer.sign(signer.claims(auth_id, email, user_metadata={"name": name}))
        return Person(api, email, auth_id, token)

    presenter = real(f"Presenter {uuid4().hex[:8]}")
    teammate = real(f"Teammate {uuid4().hex[:8]}")
    opened = presenter.post("/v1/sample")
    assert opened.status_code == 201, opened.text
    presenter.org_id = UUID(opened.json()["id"])
    token = presenter.post("/v1/invitations", {"email": teammate.email, "role": "member"})
    assert (
        teammate.post("/v1/invitations/accept", {"token": token.json()["token"]}).status_code == 200
    )
    teammate.org_id = presenter.org_id
    logistics = next(
        item["id"]
        for item in presenter.get("/v1/departments").json()["departments"]
        if item["name"] == "Logistics"
    )
    sent = teammate.post(
        "/v1/approvals", {"title": "Courier", "kind": "other", "to_department_id": logistics}
    )
    assert sent.status_code == 201, sent.text
    secrets = [
        presenter.email,
        teammate.email,
        presenter.email.split("@")[0],
        teammate.email.split("@")[0],
        "Presenter ",
        "Teammate ",
    ]

    ali = sign_in_as(api, signer, urls, "ali.logistics@northstar.example")
    ali.org_id = presenter.org_id
    listed = ali.get("/v1/approvals").json()
    ids = {item["id"] for item in listed["waiting"] + listed["sent"]}
    assert sent.json()["id"] in ids
    paths = [
        "/v1/me",
        "/v1/departments",
        "/v1/approvals",
        "/v1/approval-links",
        "/v1/receipt-list",
        "/v1/documents?limit=100",
        "/v1/paybacks",
        "/v1/project-names",
        "/v1/team",
        *(f"/v1/approvals/{request_id}" for request_id in ids),
    ]
    seen = ""
    for path in paths:
        response = ali.get(path)
        assert response.status_code in (200, 403), (path, response.text)
        seen += response.text
    for secret in secrets:
        assert secret not in seen
    assert "Company owner" in ali.get("/v1/departments").text
    courier = ali.get(f"/v1/approvals/{sent.json()['id']}").json()
    assert courier["sent_by"] == "Company owner"
    assert courier["steps"][0]["words"] == "Company owner sent to Logistics"
    # The owner still sees real names.
    assert (
        presenter.get(f"/v1/approvals/{sent.json()['id']}")
        .json()["sent_by"]
        .startswith("Teammate ")
    )
