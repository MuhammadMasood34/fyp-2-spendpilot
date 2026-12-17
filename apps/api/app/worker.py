"""The background worker, which reads documents. Start it with: python -m app.worker"""

import asyncio
import logging
import sys

from app.config import SetupError, load_reader_settings, load_settings
from app.db import check_database, make_engine, make_sessions
from app.jobs import make_queue, reading_jobs
from app.reading.job import Work
from app.reading.ledger import Ledger
from app.reading.openai_reader import make_readers
from app.storage import Storage

log = logging.getLogger("spendpilot.worker")

AT_ONCE = 3


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    # These log every request, with addresses that let anyone open a file for a few minutes.
    for name in ("httpx", "httpx2", "openai"):
        logging.getLogger(name).setLevel(logging.WARNING)
    try:
        settings, reading = load_settings(), load_reader_settings()
        database_url = settings.database_url.get_secret_value()
        engine = make_engine(database_url, variable="DATABASE_URL", pool_size=AT_ONCE)
        check_database(engine)
    except SetupError as problem:
        sys.exit(f"\n{problem}\n")

    ledger = (
        Ledger(reading.ledger_file, reading.ledger_limit_micros) if reading.ledger_file else None
    )
    reader, strong_reader = make_readers(
        reading.openai_api_key.get_secret_value(),
        (reading.reader_model, reading.strong_model),
        ledger=ledger,
    )
    work = Work(
        sessions=make_sessions(engine),
        storage=Storage(settings.supabase_url, settings.supabase_secret_key.get_secret_value()),
        reader=reader,
        strong_reader=strong_reader,
        monthly_limit_micros=reading.monthly_limit_micros,
    )

    async def run() -> None:
        queue = make_queue(database_url, jobs=[("reading", reading_jobs(work))])
        async with queue.open_async():
            log.info("Worker ready")
            # Finished jobs are removed. What happened to a document is in document_events.
            await queue.run_worker_async(concurrency=AT_ONCE, delete_jobs="successful")

    try:
        asyncio.run(run())
    finally:
        work.storage.close()
        engine.dispose()


if __name__ == "__main__":
    main()
