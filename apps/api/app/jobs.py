"""Background jobs and the queue they run on.

Jobs can run twice, so every job must be safe to repeat. Pass ids to jobs, never personal data:
job arguments are stored and logged.
"""

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from uuid import UUID

from procrastinate import App, Blueprint, JobContext, PsycopgConnector, SyncPsycopgConnector
from procrastinate.jobs import Status
from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from app.db import KEEPALIVES, parse_url
from app.models import Document
from app.reading.job import ReadDocument, Work
from app.repositories.receipts import BEING_READ

log = logging.getLogger("spendpilot.jobs")

READING = "reading"
# A worker reports every 10 seconds. Silent for this long means it was stopped or it crashed.
SILENT_SECONDS = 60
MAX_RUNS = 3
# A receipt waiting longer than this to be picked up is shown as slow, with a way to try again.
SLOW_SECONDS = 30
# Pauses before starting the worker again after it lost the database: 5 s, then longer.
PAUSES = (5, 10, 30, 60)
# A run that lasted this long worked: the next loss starts again from the shortest pause.
GOOD_RUN_SECONDS = 300
# The rescue job runs every minute in a worker that is alive. Silence this long means it is stuck.
QUIET_SECONDS = 180
LOOK_EVERY_SECONDS = 15
# How long a stuck worker may take to let go once cancelled.
LET_GO_SECONDS = 10


@dataclass
class Pulse:
    """When the worker last did something it does every minute when it is well."""

    at: float = field(default_factory=time.monotonic)

    def beat(self) -> None:
        self.at = time.monotonic()

    def quiet_for(self) -> float:
        return time.monotonic() - self.at


def system_jobs() -> Blueprint:
    """Made anew for each queue, because adding a blueprint to a queue renames its tasks."""
    jobs = Blueprint()

    @jobs.task(name="ping", queue="default")
    def ping(note: str) -> str:
        """Proves that the queue, the worker and the database talk to each other."""
        log.info("ping")
        return f"pong {note}"

    return jobs


def reading_jobs(work: Work, pulse: Pulse | None = None) -> Blueprint:
    jobs = Blueprint()

    def document(
        org_id: object, document_id: object, attempt: object, strong: bool
    ) -> ReadDocument:
        return ReadDocument(
            work, UUID(str(org_id)), UUID(str(document_id)), int(str(attempt)), strong=strong
        )

    @jobs.task(name="read_document", queue=READING)
    def read_document(org_id: str, document_id: str, attempt: int, strong: bool = False) -> None:
        document(org_id, document_id, attempt, strong).run()

    @jobs.periodic(cron="* * * * *")
    @jobs.task(name="rescue", queue="default", queueing_lock="rescue", pass_context=True)
    async def rescue(context: JobContext, timestamp: int) -> None:
        """Take over documents whose worker stopped halfway, so none says "Reading" forever."""
        if pulse is not None:
            pulse.beat()
        manager = context.app.job_manager
        for job in await manager.get_stalled_jobs(
            queue=READING, seconds_since_heartbeat=SILENT_SECONDS
        ):
            if job.id is None:
                continue
            if job.attempts + 1 < MAX_RUNS:
                log.warning("Running job %s again: its worker stopped", job.id)
                await manager.retry_job(job)
            else:
                log.error("Giving up on job %s after %s runs", job.id, MAX_RUNS)
                given = job.task_kwargs
                await asyncio.to_thread(
                    document(
                        given["org_id"],
                        given["document_id"],
                        given["attempt"],
                        bool(given.get("strong", False)),
                    ).fail,
                    "We couldn't finish reading this. Try again.",
                )
                await manager.finish_job(job, Status.FAILED, delete_job=False)

    return jobs


@dataclass(frozen=True)
class Waiting:
    """How long a reading has been pending, and whether a worker can take it."""

    seconds: int | None
    reader_running: bool
    queued: bool = False

    def slow(self, status: str) -> bool:
        return status in BEING_READ and (self.seconds is None or self.seconds >= SLOW_SECONDS)


class ReadingQueue:
    """Adds reading jobs from the API, inside the request's own transaction.

    The document and its job are saved together or not at all.
    """

    def __init__(self) -> None:
        # Never opened: every job goes in through the request's connection.
        self._app = App(connector=SyncPsycopgConnector())

    def add(
        self,
        session: Session,
        *,
        org_id: UUID,
        document_id: UUID,
        attempt: int,
        strong: bool = False,
    ) -> None:
        session.flush()
        self._app.configure_task(
            "reading:read_document",
            queue=READING,
            lock=str(document_id),
            connection=session.connection().connection.driver_connection,
        ).defer(org_id=str(org_id), document_id=str(document_id), attempt=attempt, strong=strong)


def reading_waits(session: Session, documents: Sequence[Document]) -> dict[UUID, Waiting]:
    """Only look up jobs for documents the caller has already been allowed to see."""
    ids = [document.id for document in documents if document.status in BEING_READ]
    if not ids:
        return {}
    rows = session.execute(
        text("""
            select d.id, job.id is not null,
                extract(epoch from now() - case
                    when job.id is not null then coalesce(
                        (select max(e.at) from procrastinate_events e
                            where e.job_id = job.id and e.type = 'deferred'),
                        now())
                    when d.source = 'sample' then coalesce(
                        (select max(e.created_at) from document_events e
                            where e.org_id = d.org_id and e.document_id = d.id),
                        d.created_at)
                end)::int
            from documents d
            left join lateral (
                select j.id from procrastinate_jobs j
                where j.queue_name = :queue and j.lock = d.id::text
                    and j.status in ('todo', 'doing')
                order by j.id desc limit 1
            ) job on true
            where d.id in :ids
        """).bindparams(bindparam("ids", expanding=True)),
        {"queue": READING, "ids": ids},
    )
    return {
        document_id: Waiting(seconds=seconds, reader_running=True, queued=queued)
        for document_id, queued, seconds in rows
    }


def waiting(session: Session, document: Document) -> Waiting:
    if document.status not in BEING_READ:
        return Waiting(seconds=None, reader_running=True)
    wait = reading_waits(session, [document])[document.id]
    if document.source == "sample" and not wait.queued:
        return wait
    running = session.execute(
        text("""
            select exists (select 1 from procrastinate_workers
                where last_heartbeat > now() - make_interval(secs => :silent))
        """),
        {"silent": SILENT_SECONDS},
    ).scalar_one()
    return replace(wait, reader_running=bool(running))


async def keep_working(
    work: Callable[[], Awaitable[None]],
    stopping: asyncio.Event,
    pauses: Sequence[float] = PAUSES,
    *,
    pulse: Pulse | None = None,
    quiet_seconds: float = QUIET_SECONDS,
    look_every: float = LOOK_EVERY_SECONDS,
) -> None:
    """Run the worker until asked to stop, starting it again whenever it ends by itself.

    Procrastinate stops the whole worker when one heartbeat fails, as it does when the database
    closes an idle connection. Without this, receipts would wait to be read until someone noticed.
    A connection can also die without a word, as when the computer sleeps, and leave the worker
    waiting forever: with a pulse, a worker that has gone quiet is stopped and started again.
    """
    loop = asyncio.get_running_loop()
    losses = 0

    async def gone_quiet() -> None:
        while pulse is None or pulse.quiet_for() < quiet_seconds:
            await asyncio.sleep(look_every)

    while not stopping.is_set():
        started = loop.time()
        if pulse is not None:
            pulse.beat()
        running = asyncio.ensure_future(work())
        asked = asyncio.ensure_future(stopping.wait())
        quiet = asyncio.ensure_future(gone_quiet())
        await asyncio.wait({running, asked, quiet}, return_when=asyncio.FIRST_COMPLETED)
        went_quiet = quiet.done() and not running.done()
        quiet.cancel()
        if stopping.is_set() or went_quiet:
            running.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception, TimeoutError):
                await asyncio.wait_for(running, LET_GO_SECONDS)
        if stopping.is_set():
            break
        asked.cancel()
        problem = None if went_quiet or running.cancelled() else running.exception()
        if loop.time() - started >= GOOD_RUN_SECONDS:
            losses = 0
        pause = pauses[min(losses, len(pauses) - 1)]
        losses += 1
        log.warning(
            "The worker stopped (%s). Starting it again in %s s",
            "it went quiet"
            if went_quiet
            else type(problem).__name__
            if problem
            else "it lost the database",
            pause,
        )
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stopping.wait(), pause)


def make_queue(
    database_url: str, variable: str = "DATABASE_URL", jobs: Sequence[tuple[str, Blueprint]] = ()
) -> App:
    url = parse_url(database_url, variable).set(drivername="postgresql")
    url = url.update_query_dict({name: str(value) for name, value in KEEPALIVES.items()})
    app = App(
        connector=PsycopgConnector(
            conninfo=url.render_as_string(hide_password=False),
            min_size=1,
            max_size=3,
            max_idle=30,
        )
    )
    for namespace, blueprint in (("system", system_jobs()), *jobs):
        app.add_tasks_from(blueprint, namespace=namespace)
    return app
