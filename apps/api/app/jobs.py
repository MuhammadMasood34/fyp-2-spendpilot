"""Background jobs and the queue they run on.

Jobs can run twice, so every job must be safe to repeat. Pass ids to jobs, never personal data:
job arguments are stored and logged.
"""

import logging

from procrastinate import App, Blueprint, PsycopgConnector

from app.db import parse_url

log = logging.getLogger("spendpilot.jobs")

system = Blueprint()


@system.task(name="ping", queue="default")
def ping(note: str) -> str:
    """Proves that the queue, the worker and the database talk to each other."""
    log.info("ping")
    return f"pong {note}"


def make_queue(database_url: str, variable: str = "DATABASE_URL") -> App:
    url = parse_url(database_url, variable).set(drivername="postgresql")
    app = App(
        connector=PsycopgConnector(
            conninfo=url.render_as_string(hide_password=False), min_size=1, max_size=3
        )
    )
    app.add_tasks_from(system, namespace="system")
    return app
