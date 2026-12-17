"""Background jobs and the queue they run on.

Jobs can run twice, so every job must be safe to repeat. Pass ids to jobs, never personal data:
job arguments are stored and logged.
"""

import asyncio
import logging
from collections.abc import Sequence
from uuid import UUID

from procrastinate import App, Blueprint, JobContext, PsycopgConnector, SyncPsycopgConnector
from procrastinate.jobs import Status
from sqlalchemy.orm import Session

from app.db import parse_url
from app.reading.job import ReadDocument, Work

log = logging.getLogger("spendpilot.jobs")

READING = "reading"
# A worker reports every 10 seconds. Silent for this long means it was stopped or it crashed.
SILENT_SECONDS = 60
MAX_RUNS = 3


def system_jobs() -> Blueprint:
    """Made anew for each queue, because adding a blueprint to a queue renames its tasks."""
    jobs = Blueprint()

    @jobs.task(name="ping", queue="default")
    def ping(note: str) -> str:
        """Proves that the queue, the worker and the database talk to each other."""
        log.info("ping")
        return f"pong {note}"

    return jobs


def reading_jobs(work: Work) -> Blueprint:
    jobs = Blueprint()

    def document(org_id: object, document_id: object, attempt: object) -> ReadDocument:
        return ReadDocument(work, UUID(str(org_id)), UUID(str(document_id)), int(str(attempt)))

    @jobs.task(name="read_document", queue=READING)
    def read_document(org_id: str, document_id: str, attempt: int) -> None:
        document(org_id, document_id, attempt).run()

    @jobs.periodic(cron="* * * * *")
    @jobs.task(name="rescue", queue="default", queueing_lock="rescue", pass_context=True)
    async def rescue(context: JobContext, timestamp: int) -> None:
        """Take over documents whose worker stopped halfway, so none says "Reading" forever."""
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
                    document(given["org_id"], given["document_id"], given["attempt"]).fail,
                    "We couldn't finish reading this. Try again.",
                )
                await manager.finish_job(job, Status.FAILED, delete_job=False)

    return jobs


class ReadingQueue:
    """Adds reading jobs from the API, inside the request's own transaction.

    The document and its job are saved together or not at all.
    """

    def __init__(self) -> None:
        # Never opened: every job goes in through the request's connection.
        self._app = App(connector=SyncPsycopgConnector())

    def add(self, session: Session, *, org_id: UUID, document_id: UUID, attempt: int) -> None:
        session.flush()
        self._app.configure_task(
            "reading:read_document",
            queue=READING,
            lock=str(document_id),
            connection=session.connection().connection.driver_connection,
        ).defer(org_id=str(org_id), document_id=str(document_id), attempt=attempt)


def make_queue(
    database_url: str, variable: str = "DATABASE_URL", jobs: Sequence[tuple[str, Blueprint]] = ()
) -> App:
    url = parse_url(database_url, variable).set(drivername="postgresql")
    app = App(
        connector=PsycopgConnector(
            conninfo=url.render_as_string(hide_password=False), min_size=1, max_size=3
        )
    )
    for namespace, blueprint in (("system", system_jobs()), *jobs):
        app.add_tasks_from(blueprint, namespace=namespace)
    return app
