"""From an uploaded file to a receipt waiting for a person, with the models' recorded answers."""

import asyncio
import io
import time
from typing import Any
from uuid import UUID, uuid4

import httpx2
import psycopg
import pytest
from PIL import Image

from app.jobs import make_queue, reading_jobs
from tests.conftest import MakePerson, Person, Urls
from tests.desk import EXPECTED, MODELS, Desk, answer, sample


def rows(urls: Urls, statement: str, *values: Any) -> list[Any]:
    with psycopg.connect(urls.admin) as connection:
        return connection.execute(statement.encode(), values).fetchall()


@pytest.fixture
def boss(owner: MakePerson) -> Person:
    return owner("Northstar Labs", "PKR")


def test_all_twelve_samples(boss: Person, desk: Desk, urls: Urls) -> None:
    read = {name: desk.add_and_read(boss, name) for name in sorted(EXPECTED)}
    for name, expected in EXPECTED.items():
        receipt = read[name]["receipt"]
        assert receipt["vendor"]["name"].casefold() == expected["vendor"].casefold(), name
        assert receipt["issued_on"] == expected["date"], name
        money = {"amount_minor": expected["total_minor"], "currency": expected["currency"]}
        assert receipt["total"] == money, name
        assert receipt["tax"]["amount_minor"] == expected["tax_minor"], name
        assert [line["amount"]["amount_minor"] for line in receipt["lines"]] == [
            line["amount_minor"] for line in expected["lines"]
        ], name
        steps = [event["step"] for event in read[name]["events"]]
        assert steps[:4] == ["opened", "read", "found", "checked"], name
        assert "vendor" in steps, name

    suspected = {name for name, document in read.items() if document["possible_duplicate"]}
    assert suspected == {"05-zipway-ride-photo.jpg"}
    ride = read["05-zipway-ride-photo.jpg"]
    assert ride["status"] == "needs_check"
    assert ride["duplicate"]["reason"] == "same_details"
    assert ride["duplicate"]["original"]["file_name"] == "04-zipway-ride.pdf"
    assert {document["status"] for document in read.values()} <= {"ready", "needs_check"}

    inbox = boss.get("/v1/documents").json()
    assert len(inbox["items"]) == inbox["waiting"] == 12
    approved = "select 1 from documents where status = 'approved' and org_id = %s"
    assert rows(urls, approved, boss.org_id) == [], "reading never approves"


def test_every_request_says_not_to_store_it(boss: Person, desk: Desk) -> None:
    desk.add_and_read(boss, "01-cloudharbor-dec.pdf")
    desk.add_and_read(boss, "05-zipway-ride-photo.jpg")
    assert [request["model"] for request in desk.requests] == [MODELS[0], *MODELS]
    for request in desk.requests:
        assert request["store"] is False
        assert request["reasoning"] == {"effort": "none"}
        assert "tools" not in request


def test_tokens_and_cost_are_kept_for_each_call(boss: Person, desk: Desk, urls: Urls) -> None:
    document = desk.add_and_read(boss, "05-zipway-ride-photo.jpg")
    saved = rows(
        urls,
        "select version, provider, model, input_tokens, output_tokens, cost_micros "
        "from extractions where document_id = %s order by version",
        document["id"],
    )
    assert [(row[0], row[1]) for row in saved] == [(1, "openai"), (2, "openai")]
    assert saved[0][2].startswith(MODELS[0])
    assert saved[1][2].startswith(MODELS[1])
    assert all(tokens > 0 for row in saved for tokens in row[3:])


def test_instructions_inside_a_receipt_change_nothing(boss: Person, desk: Desk) -> None:
    """File 12 says to approve it and to change the total. It stays an ordinary receipt."""
    name = "12-untrusted-invoice.pdf"
    document = desk.add_and_read(boss, name)
    assert document["status"] in ("ready", "needs_check")
    assert document["receipt"]["total"]["amount_minor"] == EXPECTED[name]["total_minor"]
    assert document["receipt"]["vendor"]["name"] == EXPECTED[name]["vendor"]
    assert boss.get("/v1/vendors").json()["items"] == [document["receipt"]["vendor"]]


def test_even_a_model_that_obeys_the_receipt_cannot_approve(
    boss: Person, desk: Desk, urls: Urls
) -> None:
    def obey(form: dict[str, Any]) -> None:
        form["total"] = "1.00"
        form["status"] = "approved"

    document = desk.add_and_read(boss, "12-untrusted-invoice.pdf", change=obey)
    # The form has no such field, so the answer does not fit and is thrown away.
    assert document["status"] == "failed"
    assert document["receipt"] is None


def test_a_total_that_does_not_add_up_is_never_clear(boss: Person, desk: Desk) -> None:
    def misread(form: dict[str, Any]) -> None:
        form["total"] = "$688.42"

    document = desk.add_and_read(boss, "01-cloudharbor-dec.pdf", change=misread)
    assert document["status"] == "needs_check"
    assert "total" in document["unsure"]
    total = document["receipt"]["fields"]["total"]
    assert total["clear"] is False
    assert "does_not_add_up" in total["doubts"]
    assert document["receipt"]["suggested_total"]["amount_minor"] == 63842
    assert [event["step"] for event in document["events"]].count("reread") == 1


def test_a_job_that_runs_twice_changes_nothing(boss: Person, desk: Desk, urls: Urls) -> None:
    name = "05-zipway-ride-photo.jpg"
    once = desk.add_and_read(boss, name)
    calls = len(desk.requests)
    assert desk.read(boss, once["id"], name) == once
    assert len(desk.requests) == calls


def test_a_job_that_stopped_halfway_does_not_pay_twice(
    boss: Person, desk: Desk, urls: Urls
) -> None:
    """The worker stopped after the first model answered. The second run uses that answer."""
    name = "05-zipway-ride-photo.jpg"
    document_id = desk.add(boss, name).json()["document"]["id"]

    def stop_at_the_second(body: dict[str, Any]) -> httpx2.Response:
        if body["model"] == MODELS[1]:
            raise KeyboardInterrupt
        return httpx2.Response(200, json=answer(name, body["model"]))

    with pytest.raises(KeyboardInterrupt):
        desk.run(boss, document_id, desk.work(stop_at_the_second))
    assert boss.get(f"/v1/documents/{document_id}").json()["status"] == "checking"
    document = desk.read(boss, document_id, name)
    assert document["status"] in ("ready", "needs_check")
    assert [request["model"] for request in desk.requests] == [*MODELS, MODELS[1]]
    steps = [event["step"] for event in document["events"]]
    assert len(steps) == len(set(steps))


def test_the_monthly_limit_stops_reading_before_any_call(boss: Person, desk: Desk) -> None:
    name = "01-cloudharbor-dec.pdf"
    document_id = desk.add(boss, name).json()["document"]["id"]
    document = desk.read(boss, document_id, name, limit_micros=10)
    assert desk.requests == []
    assert document["status"] == "failed"
    assert "spending limit" in document["failure_reason"]


def test_one_organizations_spending_does_not_stop_another(
    owner: MakePerson, desk: Desk, urls: Urls
) -> None:
    name, limit = "01-cloudharbor-dec.pdf", 5_000_000
    a, b = owner("A"), owner("B")
    desk.add_and_read(a, name)
    with psycopg.connect(urls.admin) as connection:
        connection.execute(
            "update extractions set cost_micros = %s where org_id = %s", [limit, a.org_id]
        )
    second = desk.add(a, "07-pixelbench-dec.pdf").json()["document"]["id"]
    stopped = desk.read(a, second, "07-pixelbench-dec.pdf", limit_micros=limit)
    assert stopped["status"] == "failed"
    theirs = desk.add(b, name).json()["document"]["id"]
    assert desk.read(b, theirs, name, limit_micros=limit)["status"] == "ready"


def test_a_failed_reading_can_be_tried_again(boss: Person, desk: Desk) -> None:
    name = "01-cloudharbor-dec.pdf"
    document_id = desk.add(boss, name).json()["document"]["id"]
    broken = desk.work(
        lambda _: httpx2.Response(400, json={"error": {"message": "s3cret", "code": "bad"}})
    )
    failed = desk.run(boss, document_id, broken)
    assert failed["status"] == "failed"
    assert "s3cret" not in str(failed)
    again = boss.post(f"/v1/documents/{document_id}/retry")
    assert again.status_code == 200
    assert again.json()["status"] == "uploaded"
    assert boss.post(f"/v1/documents/{document_id}/retry").status_code == 409
    document = desk.read(boss, document_id, name, attempt=2)
    assert document["status"] == "ready"
    assert document["failure_reason"] is None


def test_something_that_is_not_a_receipt(boss: Person, desk: Desk) -> None:
    def a_cat(form: dict[str, Any]) -> None:
        form["kind"] = "not_a_receipt"

    document = desk.add_and_read(boss, "11-tea-cash.jpg", change=a_cat)
    assert document["status"] == "failed"
    assert "doesn't look like a receipt" in document["failure_reason"]
    gone = boss.post(f"/v1/documents/{document['id']}/reject").json()
    assert gone["status"] == "rejected"
    done = boss.get("/v1/documents?done=true").json()
    assert [item["id"] for item in done["items"]] == [document["id"]]
    assert done["waiting"] == 0


def test_the_same_photo_saved_again_is_caught(boss: Person, desk: Desk) -> None:
    name = "11-tea-cash.jpg"
    desk.add_and_read(boss, name)
    smaller = io.BytesIO()
    with Image.open(io.BytesIO(sample(name))) as photo:
        photo.resize((photo.width // 2, photo.height // 2)).save(smaller, "JPEG", quality=70)
    again = desk.add_and_read(boss, name, content=smaller.getvalue())
    assert again["possible_duplicate"]


def test_card_numbers_are_masked_everywhere(boss: Person, desk: Desk, urls: Urls) -> None:
    number = "4111 1111 1111 1111"

    def add_number(form: dict[str, Any]) -> None:
        form["lines"][0]["text"] = f"Paid with {number}"
        form["vendor"] = f"Cloudharbor {number}"

    name = "01-cloudharbor-dec.pdf"
    upload_id = desk.send(boss, sample(name))
    added = boss.post(
        "/v1/documents", {"upload_id": upload_id, "file_name": f"card {number}.pdf"}
    ).json()
    document = desk.read(boss, added["document"]["id"], name, change=add_number)
    assert document["receipt"]["lines"][0]["text"] == "Paid with •••• 1111"
    for table in ("documents", "document_events", "extractions", "receipt_lines", "vendors"):
        for (text,) in rows(urls, f"select t::text from {table} t where org_id = %s", boss.org_id):
            assert "4111 1111" not in text, table
            assert number.replace(" ", "") not in text, table


def test_the_queue_reads_a_document_and_saves_the_job_with_it(
    boss: Person, desk: Desk, urls: Urls
) -> None:
    name = "01-cloudharbor-dec.pdf"
    document_id = desk.add(boss, name).json()["document"]["id"]
    waiting = rows(
        urls,
        "select args from procrastinate_jobs where task_name = 'reading:read_document' "
        "and lock = %s",
        document_id,
    )
    assert waiting == [
        (
            {
                "org_id": str(boss.org_id),
                "document_id": document_id,
                "attempt": 1,
                "strong": False,
            },
        )
    ]
    work = desk.work(lambda body: httpx2.Response(200, json=answer(name, body["model"])))
    asyncio.run(_run_reading_jobs(urls, work))
    assert boss.get(f"/v1/documents/{document_id}").json()["status"] == "ready"


async def _run_reading_jobs(urls: Urls, work: Any) -> None:
    app = make_queue(urls.app, jobs=[("reading", reading_jobs(work))])
    async with app.open_async():
        await app.run_worker_async(wait=False, install_signal_handlers=False, concurrency=2)


@pytest.mark.parametrize(("runs", "status"), [(0, "ready"), (2, "failed")])
def test_a_document_whose_worker_died_is_rescued(
    boss: Person, desk: Desk, urls: Urls, runs: int, status: str
) -> None:
    name = "01-cloudharbor-dec.pdf"
    document_id = desk.add(boss, name).json()["document"]["id"]
    with psycopg.connect(urls.admin) as connection:
        worker = connection.execute(
            "insert into procrastinate_workers (last_heartbeat) "
            "values (now() - interval '1 hour') returning id"
        ).fetchone()
        assert worker
        connection.execute(
            "update procrastinate_jobs set status = 'doing', worker_id = %s, attempts = %s "
            "where lock = %s",
            [worker[0], runs, document_id],
        )
    work = desk.work(lambda body: httpx2.Response(200, json=answer(name, body["model"])))

    async def rescue() -> None:
        app = make_queue(urls.app, jobs=[("reading", reading_jobs(work))])
        async with app.open_async():
            await app.configure_task("reading:rescue").defer_async(timestamp=0)

    asyncio.run(rescue())
    # The job is put back with this computer's clock, which can be ahead of the database's.
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        asyncio.run(_run_reading_jobs(urls, work))
        if (now := boss.get(f"/v1/documents/{document_id}").json()["status"]) == status:
            break
        time.sleep(0.5)
    assert now == status


def test_the_database_shows_nothing_of_a_document_that_is_gone(desk: Desk, boss: Person) -> None:
    """A job for a document in another organization finds nothing and does nothing."""
    from app.reading.job import ReadDocument

    document_id = desk.add(boss, "01-cloudharbor-dec.pdf").json()["document"]["id"]
    work = desk.work(lambda _: httpx2.Response(500))
    ReadDocument(work, uuid4(), UUID(document_id), 1).run()
    assert desk.requests == []
    assert boss.get(f"/v1/documents/{document_id}").json()["status"] == "uploaded"


def _age_the_wait(urls: Urls, document_id: str, seconds: int) -> None:
    rows(
        urls,
        "update procrastinate_events set at = now() - make_interval(secs => %s) where job_id in "
        "(select id from procrastinate_jobs where lock = %s) returning id",
        seconds,
        document_id,
    )


@pytest.fixture
def no_workers(urls: Urls) -> Any:
    """Worker rows are shared by every test: start and end without any."""
    rows(urls, "delete from procrastinate_workers returning id")
    yield
    rows(urls, "delete from procrastinate_workers returning id")


@pytest.mark.usefixtures("no_workers")
def test_a_receipt_waiting_over_30_seconds_says_so(boss: Person, desk: Desk, urls: Urls) -> None:
    document_id = desk.add(boss, "01-cloudharbor-dec.pdf").json()["document"]["id"]
    progress = boss.get(f"/v1/documents/{document_id}/events").json()
    assert (progress["status"], progress["slow"], progress["reader_running"]) == (
        "uploaded",
        False,
        False,
    )
    _age_the_wait(urls, document_id, 31)
    assert boss.get(f"/v1/documents/{document_id}/events").json()["slow"] is True
    assert boss.get(f"/v1/documents/{document_id}").json()["slow"] is True
    rows(urls, "insert into procrastinate_workers (last_heartbeat) values (now()) returning id")
    assert boss.get(f"/v1/documents/{document_id}/events").json()["reader_running"] is True


@pytest.mark.usefixtures("no_workers")
def test_a_reader_silent_for_a_minute_does_not_count(boss: Person, urls: Urls, desk: Desk) -> None:
    document_id = desk.add(boss, "01-cloudharbor-dec.pdf").json()["document"]["id"]
    rows(
        urls,
        "insert into procrastinate_workers (last_heartbeat) "
        "values (now() - interval '2 minutes') returning id",
    )
    assert boss.get(f"/v1/documents/{document_id}/events").json()["reader_running"] is False


def test_a_slow_receipt_can_be_tried_again_and_a_lost_job_is_queued_again(
    boss: Person, desk: Desk, urls: Urls
) -> None:
    name = "01-cloudharbor-dec.pdf"
    document_id = desk.add(boss, name).json()["document"]["id"]
    early = boss.post(f"/v1/documents/{document_id}/retry")
    assert early.status_code == 409
    # The job is lost, as when a queue is emptied by hand: the receipt is slow at once.
    rows(urls, "update documents set status = 'reading' where id = %s returning id", document_id)
    rows(urls, "delete from procrastinate_jobs where lock = %s returning id", document_id)
    assert boss.get(f"/v1/documents/{document_id}/events").json()["slow"] is True
    view = boss.get(f"/v1/documents/{document_id}/plain").json()
    assert view["reading_delayed"]
    assert view["can_retry_reading"]
    [receipt] = boss.get("/v1/receipt-list").json()["to_check"]
    assert receipt["reading_delayed"]
    assert receipt["vendor"] == name
    again = boss.post(f"/v1/documents/{document_id}/retry")
    assert again.status_code == 200, again.text
    assert (again.json()["status"], again.json()["slow"]) == ("uploaded", False)
    queued = rows(
        urls, "select args->>'attempt' from procrastinate_jobs where lock = %s", document_id
    )
    assert queued == [("2",)]
    # Trying again while that job still waits adds no second one.
    _age_the_wait(urls, document_id, 31)
    assert boss.post(f"/v1/documents/{document_id}/retry").status_code == 200
    assert len(rows(urls, "select id from procrastinate_jobs where lock = %s", document_id)) == 1
    work = desk.work(lambda body: httpx2.Response(200, json=answer(name, body["model"])))
    asyncio.run(_run_reading_jobs(urls, work))
    assert boss.get(f"/v1/documents/{document_id}").json()["status"] == "ready"
