"""The worker starts again by itself when it loses the database, and stops when asked."""

import asyncio

from app.jobs import Pulse, keep_working


def test_the_worker_starts_again_after_losing_the_database() -> None:
    runs: list[int] = []

    async def scenario() -> None:
        stopping = asyncio.Event()

        async def work() -> None:
            runs.append(len(runs))
            if len(runs) < 3:
                raise ConnectionError("server closed the connection unexpectedly")
            await asyncio.sleep(0.01)
            stopping.set()
            await asyncio.sleep(10)

        await asyncio.wait_for(keep_working(work, stopping, pauses=(0, 0)), 5)

    asyncio.run(scenario())
    assert runs == [0, 1, 2]


def test_a_worker_that_returns_on_its_own_is_started_again() -> None:
    runs: list[int] = []

    async def scenario() -> None:
        stopping = asyncio.Event()

        async def work() -> None:
            runs.append(1)
            if len(runs) == 2:
                stopping.set()

        await asyncio.wait_for(keep_working(work, stopping, pauses=(0,)), 5)

    asyncio.run(scenario())
    assert len(runs) == 2


def test_stopping_cancels_the_running_worker_at_once() -> None:
    cancelled: list[bool] = []

    async def scenario() -> None:
        stopping = asyncio.Event()

        async def work() -> None:
            try:
                await asyncio.sleep(10)
            except asyncio.CancelledError:
                cancelled.append(True)
                raise

        async def stop_soon() -> None:
            await asyncio.sleep(0.05)
            stopping.set()

        await asyncio.wait_for(asyncio.gather(keep_working(work, stopping), stop_soon()), 5)

    asyncio.run(scenario())
    assert cancelled == [True]


def test_a_worker_that_goes_quiet_is_started_again() -> None:
    """A connection that died without a word, as after the computer slept, leaves the worker
    waiting forever. Its rescue job stops running each minute, and that is noticed."""
    runs: list[str] = []

    async def scenario() -> None:
        stopping = asyncio.Event()
        pulse = Pulse()

        async def work() -> None:
            runs.append("started")
            if runs.count("started") == 2:
                pulse.beat()
                stopping.set()
            try:
                await asyncio.sleep(10)  # Waiting on a socket that will never answer.
            except asyncio.CancelledError:
                runs.append("cancelled")
                raise

        await asyncio.wait_for(
            keep_working(
                work, stopping, pauses=(0,), pulse=pulse, quiet_seconds=0.05, look_every=0.01
            ),
            5,
        )

    asyncio.run(scenario())
    assert runs[:3] == ["started", "cancelled", "started"]
