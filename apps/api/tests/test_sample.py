"""The sample company: made-up data, kept apart, read from recorded answers, reset on request."""

from typing import Any
from uuid import UUID, uuid4

import httpx2
import pytest

from app import sample
from app.context import OrgCaller
from app.reading.job import ReadDocument
from tests.conftest import MakePerson, Person, Signer, Urls
from tests.desk import Desk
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
        ("The Horizon School (sample)", True, "owner")
    ]
    again = visitor.post("/v1/sample")
    assert again.status_code == 200, "asking again opens the same one"
    assert again.json()["id"] == str(visitor.org_id)


def test_each_scenario_can_be_opened_and_reset_independently(person: MakePerson) -> None:
    presenter = person()
    old_northstar = presenter.post("/v1/sample?scenario=northstar")
    assert old_northstar.status_code == 201, old_northstar.text
    northstar = UUID(old_northstar.json()["id"])
    presenter.org_id = northstar
    assert presenter.get("/v1/home").json()["spent"]["amount_minor"] == 14_660_500
    projects = presenter.get("/v1/project-costs").json()["projects"]
    assert {item["name"] for item in projects} == {
        "Harbor Clinics",
        "Fleetline",
        "Souk Market",
        "Our office",
    }
    assert presenter.get("/v1/paybacks").json()["paybacks"][0]["vendor"] == "Hafeez Hardware"
    assert presenter.get("/v1/approvals").json()["sent"][0]["title"] == "Signed contract scan"

    opened_school = presenter.post("/v1/sample?scenario=school")
    assert opened_school.status_code == 201, opened_school.text
    school = UUID(opened_school.json()["id"])
    available = presenter.get("/v1/me").json()["organizations"]
    assert {item["name"]: item["id"] for item in available} == {
        "The Horizon School (sample)": str(school),
        "Northstar Labs (sample)": str(northstar),
    }
    again = presenter.post("/v1/sample?scenario=northstar")
    assert again.status_code == 200
    assert UUID(again.json()["id"]) == northstar

    reset_northstar = presenter.post("/v1/sample/reset")
    assert reset_northstar.status_code == 201, reset_northstar.text
    assert reset_northstar.json()["name"] == "Northstar Labs (sample)"
    assert UUID(reset_northstar.json()["id"]) != northstar
    assert presenter.post("/v1/sample/reset").status_code == 409
    assert presenter.post("/v1/sample?scenario=school").json()["id"] == str(school)

    presenter.org_id = school
    reset_school = presenter.post("/v1/sample/reset")
    assert reset_school.status_code == 201, reset_school.text
    assert reset_school.json()["name"] == "The Horizon School (sample)"
    assert UUID(reset_school.json()["id"]) != school
    listed = presenter.get("/v1/me").json()["organizations"]
    assert {item["id"] for item in listed} == {
        reset_northstar.json()["id"],
        reset_school.json()["id"],
    }


def test_it_is_read_from_fixture_answers_without_the_live_demo_uploads(visitor: Person) -> None:
    inbox: list[Any] = []
    for done in ("false", "true"):
        inbox += visitor.get(f"/v1/documents?done={done}&limit=100").json()["items"]
    names = sorted(item["file_name"] for item in inbox)
    extra = (*sample.PROOFS, *sample.TO_CHECK, sample.PAYBACK, *sample.EXTRA_SCHOOL_PAYBACKS)
    assert names == sorted([*(path.name for path in sample.receipts()), *extra])
    assert not {
        "projector-service.pdf",
        "computer-lab-paid.pdf",
        "computer-lab-unverified.pdf",
    }.intersection(names)
    assert len(names) == 19
    # A person saved each receipt, as on the Receipts screen. The two the receipt check asks about
    # wait for a person, and the client's payment proofs are read.
    status = {item["file_name"]: item["status"] for item in inbox}
    assert {status[name] for name in status if name not in extra} == {"approved"}
    assert {status[name] for name in sample.TO_CHECK} == {"needs_check"}
    assert {status[name] for name in sample.PROOFS} == {"ready"}
    for name in (sample.PAYBACK, *sample.EXTRA_SCHOOL_PAYBACKS):
        assert status[name] in ("needs_check", "ready")


def test_it_keeps_its_made_up_rate_and_values_every_charge(visitor: Person) -> None:
    rates = visitor.get("/v1/fx-rates?limit=100").json()["items"]
    assert {(rate["rate"], rate["source"]) for rate in rates} == {("281.5", "Sample data")}
    charges = visitor.get("/v1/charges?limit=100").json()
    assert charges["waiting_for_rate"] == 0
    rows = len((sample.SAMPLES / sample.STATEMENT).read_text().strip().splitlines()) - 1
    cash = 1  # exam paper printing
    assert len(charges["items"]) == rows + cash, "every row of the file but the titles"


def test_school_budgets_and_spending_open_on_the_latest_month(visitor: Person) -> None:
    home = visitor.get("/v1/home").json()
    assert home["month"] == "2026-12-01"
    assert home["spent"]["amount_minor"] == 36_730_000
    assert home["price_rise"]["vendor"] == "Lab Simulations"
    projects = visitor.get("/v1/project-costs").json()["projects"]
    assert {
        item["name"]: (item["spent"]["amount_minor"], item["budget"]["amount_minor"])
        for item in projects
    } == {
        "Computer Lab Upgrade": (26_000_000, 35_000_000),
        "Science Lab Supplies": (4_800_000, 8_000_000),
        "Classroom Repairs": (3_750_000, 6_000_000),
        "School Office": (2_180_000, 2_500_000),
    }


def test_school_opens_ready_and_keeps_a_saved_expense_on_refresh(
    person: MakePerson, desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected_background_read(*_args: object) -> None:
        pytest.fail("School setup must finish inside the request")

    monkeypatch.setattr(sample, "read", unexpected_background_read)
    presenter = person()
    opened = presenter.post("/v1/sample?scenario=school")
    assert opened.status_code == 201, opened.text
    presenter.org_id = UUID(opened.json()["id"])
    assert presenter.get("/v1/home").json()["spent"]["amount_minor"] == 36_730_000

    name = "projector-service.pdf"
    added = desk.add(presenter, name, (sample.SCHOOL / name).read_bytes())
    assert added.status_code == 201, added.text
    view = presenter.get(f"/v1/documents/{added.json()['document']['id']}/plain").json()
    assert view["charge_id"] is not None
    projects = presenter.get("/v1/project-costs").json()["projects"]
    classroom = next(item for item in projects if item["name"] == "Classroom Repairs")
    saved = presenter.post(
        f"/v1/receipts/{view['receipt_id']}/save",
        {
            "version": view["version"],
            "charge_id": view["charge_id"],
            "shares": [{"project_id": classroom["project_id"], "share_bp": 10_000}],
        },
    )
    assert saved.status_code == 200, saved.text
    again = presenter.post("/v1/sample?scenario=school")
    assert again.status_code == 200
    assert UUID(again.json()["id"]) == presenter.org_id
    assert presenter.get("/v1/home").json()["spent"]["amount_minor"] == 37_980_000


def test_failed_school_setup_rolls_back_and_leaves_the_existing_sample(
    visitor: Person, person: MakePerson, signer: Signer, urls: Urls, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_invoices(_owner: OrgCaller, _made: sample.Made) -> None:
        raise sample.SampleSetupError("The test interrupted setup after saving the receipts")

    monkeypatch.setattr(sample, "_invoices", fail_invoices)
    files = set(signer.files)
    organization_count = rows(urls, "select count(*) from organizations")

    newcomer = person()
    opened = newcomer.post("/v1/sample?scenario=school")
    assert opened.status_code == 503, opened.text
    assert opened.json()["code"] == "sample_setup_failed"
    assert newcomer.get("/v1/me").json()["organizations"] == []

    failed_reset = visitor.post("/v1/sample/reset")
    assert failed_reset.status_code == 503, failed_reset.text
    assert failed_reset.json()["code"] == "sample_setup_failed"
    listed = visitor.get("/v1/me").json()["organizations"]
    assert [item["id"] for item in listed] == [str(visitor.org_id)]
    assert visitor.get("/v1/home").json()["spent"]["amount_minor"] == 36_730_000
    assert rows(urls, "select count(*) from organizations") == organization_count
    assert set(signer.files) == files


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
    assert rows(urls, "select count(*) from documents where org_id = %s", first["id"]) == [(19,)]
    assert rows(
        urls,
        "select action from audit_events where org_id = %s and action = 'sample.reset'",
        first["id"],
    ) == [("sample.reset",)]
    again = someone.post("/v1/sample/reset")
    assert again.status_code == 409, "the old copy can't be reset twice"
    someone.org_id = UUID(reset.json()["id"])
    assert someone.get("/v1/home").json()["spent"]["amount_minor"] == 36_730_000


def test_these_bank_payments_have_no_receipt_besides_the_demo_ones(visitor: Person) -> None:
    check = visitor.get("/v1/bank-check").json()
    assert sorted(row["amount"]["amount_minor"] for row in check["missing"]) == [
        650_000,
        650_000,
        1_120_000,
        1_250_000,
        4_800_000,
        30_000_000,
    ]
    assert check["found"] == []


def test_the_payment_check_flags_one_example_of_each_rule_and_no_normal_payment(
    visitor: Person,
) -> None:
    flags = visitor.get("/v1/bank-check").json()["flags"]
    assert sorted(flag["amount"]["amount_minor"] for flag in flags) == [
        650_000,
        4_800_000,
        30_000_000,
    ]


def test_it_has_a_paid_and_an_unpaid_invoice(visitor: Person) -> None:
    projects = {item["name"]: item["id"] for item in visitor.get("/v1/projects").json()["items"]}
    science = visitor.get(f"/v1/projects/{projects['Science Lab Supplies']}/invoices").json()
    classrooms = visitor.get(f"/v1/projects/{projects['Classroom Repairs']}/invoices").json()
    assert [(item["label"], item["state"]) for item in science["invoices"]] == [
        ("INV-0001", "paid")
    ]
    assert science["invoices"][0]["total"]["amount_minor"] == 1_600_000
    assert science["client_paid"]["amount_minor"] == 1_600_000
    assert [(item["label"], item["state"]) for item in classrooms["invoices"]] == [
        ("INV-0002", "unpaid")
    ]


def test_the_demo_proofs_one_arrives_and_one_is_not_in_the_bank(
    visitor: Person, desk: Desk
) -> None:
    projects = {item["name"]: item["id"] for item in visitor.get("/v1/projects").json()["items"]}
    states = {}
    for name in ("computer-lab-paid.pdf", "computer-lab-unverified.pdf"):
        content = (sample.SCHOOL / name).read_bytes()
        added = desk.add(
            visitor, name, content, kind="payment", project_id=projects["Computer Lab Upgrade"]
        )
        assert added.status_code == 201, added.text
        document_id = added.json()["document"]["id"]
        states[name] = visitor.get(f"/v1/payments/{document_id}").json()["state"]
    assert states == {
        "computer-lab-paid.pdf": "arrived",
        "computer-lab-unverified.pdf": "not_in_bank",
    }


def test_projector_upload_uses_demo_answers_only_for_the_school_file(
    visitor: Person, owner: MakePerson, desk: Desk
) -> None:
    name = "projector-service.pdf"
    fixture = (sample.SCHOOL / name).read_bytes()
    added = desk.add(visitor, name, fixture)
    assert added.status_code == 201, added.text
    assert added.json()["document"]["status"] == "ready"
    document_id = added.json()["document"]["id"]
    assert visitor.get(f"/v1/documents/{document_id}").json()["status"] == "ready"

    real_company = owner("Independent School", "PKR")
    queued = desk.add(real_company, name, fixture)
    assert queued.status_code == 201, queued.text
    document_id = queued.json()["document"]["id"]
    assert real_company.get(f"/v1/documents/{document_id}").json()["status"] == "uploaded"

    renamed = desk.add(visitor, name, (sample.SCHOOL / "desktops.pdf").read_bytes() + b"\n")
    assert renamed.status_code == 201, renamed.text
    document_id = renamed.json()["document"]["id"]
    assert visitor.get(f"/v1/documents/{document_id}").json()["status"] == "uploaded"


def test_a_windows_copy_of_a_bundled_school_receipt_replays_without_the_worker(
    person: MakePerson, desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    presenter = person()
    # Northstar does not already have this file, so this exercises a new upload.
    made = presenter.post("/v1/sample?scenario=northstar")
    assert made.status_code == 201, made.text
    presenter.org_id = UUID(made.json()["id"])
    name = "desktops.pdf"
    source = (sample.SCHOOL / name).read_bytes().replace(b"\r\n", b"\n")
    added = desk.add(presenter, name, source.replace(b"\n", b"\r\n"))
    assert added.status_code == 201, added.text
    assert added.json()["document"]["status"] in ("ready", "needs_check")

    # Jobs queued before the change should also skip the live reader.
    name = "network-installation.pdf"
    with monkeypatch.context() as earlier:
        earlier.setattr(sample, "school_upload", lambda *_: None)
        queued = desk.add(presenter, name, (sample.SCHOOL / name).read_bytes())
    assert queued.status_code == 201, queued.text
    assert queued.json()["document"]["status"] == "uploaded"
    doc_id = UUID(queued.json()["document"]["id"])
    work = desk.work(lambda _: httpx2.Response(500))
    ReadDocument(work, presenter.org_id, doc_id, 1).run()
    assert not desk.requests
    assert presenter.get(f"/v1/documents/{doc_id}").json()["status"] in ("ready", "needs_check")


def test_the_office_is_close_to_its_budget_on_home(visitor: Person) -> None:
    budgets = visitor.get("/v1/home").json()["budgets"]
    assert [(item["name"], item["budget_state"]) for item in budgets] == [
        ("School Office", "close")
    ]


def test_school_has_seven_reimbursements_ready_to_review(visitor: Person) -> None:
    listed = visitor.get("/v1/paybacks").json()
    assert listed["can_add_sample_claims"] is False
    paybacks = listed["paybacks"]
    assert {item["vendor"] for item in paybacks} == {
        "Tech Square Accessories",
        "Karachi Lab Safety",
        "Gulshan Network Supply",
        "Campus Print Studio",
        "NIPA Hardware Mart",
        "Gulshan Learning Press",
        "Gulshan Medical Supply",
    }
    assert all(item["state"] == "asked" for item in paybacks)
    assert all(item["on"] and item["amount"]["currency"] == "PKR" for item in paybacks)
    assert {item["person"] for item in paybacks if not item["mine"]} == {
        "Sara Ahmed",
        "Ali Raza",
        "Hina Malik",
    }


def test_existing_school_loads_examples_without_resetting_or_counting_them(
    person: MakePerson, monkeypatch: pytest.MonkeyPatch
) -> None:
    presenter = person()
    with monkeypatch.context() as earlier:
        earlier.setattr(sample, "add_school_paybacks", lambda *_: None)
        opened = presenter.post("/v1/sample?scenario=school")
    assert opened.status_code == 201, opened.text
    presenter.org_id = UUID(opened.json()["id"])
    before = presenter.get("/v1/paybacks").json()
    assert before["can_add_sample_claims"] is True
    [original] = before["paybacks"]
    spent = presenter.get("/v1/home").json()["spent"]
    added = presenter.post("/v1/sample/reimbursements")
    assert added.status_code == 200, added.text
    assert added.json()["can_add_sample_claims"] is False
    claims = added.json()["paybacks"]
    assert len(claims) == 7
    assert original in claims
    assert presenter.get("/v1/home").json()["spent"] == spent
    assert presenter.post("/v1/sample").json()["id"] == str(presenter.org_id)

    request = next(row for row in claims if row["vendor"] == "Gulshan Network Supply")
    project = next(
        row["id"]
        for row in presenter.get("/v1/projects").json()["items"]
        if row["name"] == "Computer Lab Upgrade"
    )
    path = f"/v1/paybacks/{request['id']}"
    approved = presenter.post(f"{path}/approve", {"project_id": project})
    assert approved.status_code == 200, approved.text
    paid = presenter.post(f"{path}/paid", {"charge_id": None})
    assert paid.status_code == 200, paid.text
    assert presenter.post("/v1/sample/reimbursements").json() == paid.json()
    assert presenter.get("/v1/home").json()["spent"]["amount_minor"] == (
        spent["amount_minor"] + request["amount"]["amount_minor"]
    )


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
        ("Signed classroom repairs contract", "Waiting for Hina Malik (Finance)")
    ]
    every = {}
    for title, steps in (
        ("Exam paper delivery", 1),
        ("Computers for the school lab", 3),
        ("Extra smart classroom display", 2),
        ("Signed classroom repairs contract", 2),
    ):
        team = [item for item in visitor.get("/v1/team").json()["history"] if title in item["what"]]
        assert len(team) == steps, title
        every[title] = team
    assert [item["what"] for item in every["Computers for the school lab"]][::-1] == [
        'sent "Computers for the school lab" to Logistics',
        'approved "Computers for the school lab" and sent it to Finance',
        'approved "Computers for the school lab"',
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
    assert [item["title"] for item in waiting] == ["Exam paper delivery"]

    refused = [
        ali.post("/v1/organizations", {"name": "Mine", "base_currency": "PKR", "timezone": "UTC"}),
        ali.post("/v1/sample"),
        ali.post("/v1/invitations/accept", {"token": "x" * 40}),
        ali.get("/v1/approvals", headers={"X-Org-Id": str(elsewhere.org_id)}),
        ali.post("/v1/sample/reset"),
    ]
    assert [response.status_code for response in refused] == [403] * 5
    # An older sample company it was added to is not open to it either.
    newer = person().post("/v1/sample?scenario=northstar")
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
    api: Any, signer: Signer, urls: Urls, desk: Desk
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
    upload = desk.add(teammate, "01-cloudharbor-dec.pdf")
    assert upload.status_code == 201, upload.text
    sent = teammate.post(
        "/v1/approvals",
        {
            "title": "Courier",
            "kind": "document",
            "to_department_id": logistics,
            "document_id": upload.json()["document"]["id"],
        },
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
    assert courier["link"]["receipt_access"] is None
    assert ali.get(f"/v1/approvals/{sent.json()['id']}/receipt-file").status_code == 404
    # The owner still sees real names.
    assert (
        presenter.get(f"/v1/approvals/{sent.json()['id']}")
        .json()["sent_by"]
        .startswith("Teammate ")
    )
