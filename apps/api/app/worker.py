"""The background worker, which reads documents. Start it with: python -m app.worker"""

import asyncio
import logging
import signal
import sys

from app.config import SetupError, load_reader_settings, load_settings
from app.db import check_database, make_engine, make_sessions
from app.fx import rate_finder
from app.jobs import Pulse, keep_working, make_queue, reading_jobs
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
        storage=Storage(
            settings.supabase_url,
            settings.supabase_secret_key.get_secret_value(),
            settings.storage_link_base,
        ),
        reader=reader,
        strong_reader=strong_reader,
        monthly_limit_micros=reading.monthly_limit_micros,
        look=True,
        rates=rate_finder(settings.fx_rates_url),
    )

    pulse = Pulse()

    async def once() -> None:
        queue = make_queue(database_url, jobs=[("reading", reading_jobs(work, pulse))])
        async with queue.open_async():
            log.info("Worker ready")
            # Finished jobs are removed. What happened to a document is in document_events.
            await queue.run_worker_async(
                concurrency=AT_ONCE, delete_jobs="successful", install_signal_handlers=False
            )

    async def run() -> None:
        stopping = asyncio.Event()
        loop = asyncio.get_running_loop()
        for number in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(number, stopping.set)
        await keep_working(once, stopping, pulse=pulse)
        log.info("Worker stopped")

    try:
        asyncio.run(run())
    finally:
        work.storage.close()
        engine.dispose()


if __name__ == "__main__":
    main()
