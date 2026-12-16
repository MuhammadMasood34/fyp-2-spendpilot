"""The background worker. Start it with: python -m app.worker"""

import asyncio
import logging
import sys

from app.config import SetupError, load_settings
from app.db import check_database, make_engine
from app.jobs import make_queue

log = logging.getLogger("spendpilot.worker")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    try:
        database_url = load_settings().database_url.get_secret_value()
        engine = make_engine(database_url, variable="DATABASE_URL", pool_size=1)
        check_database(engine)
        engine.dispose()
    except SetupError as problem:
        sys.exit(f"\n{problem}\n")

    async def run() -> None:
        queue = make_queue(database_url)
        async with queue.open_async():
            log.info("Worker ready")
            await queue.run_worker_async(concurrency=2)

    asyncio.run(run())


if __name__ == "__main__":
    main()
