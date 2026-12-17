"""A running total of every real model call made from this computer.

The database already keeps each organization's cost. This file also covers `make eval`, which has no
organization, and calls that failed. It holds no document content.
"""

import fcntl
import json
from datetime import UTC, datetime
from pathlib import Path

from app.reading.reader import SpendingLimitReached


class Ledger:
    def __init__(self, path: Path, limit_micros: int) -> None:
        self._path = path
        self.limit_micros = limit_micros

    def entries(self) -> list[dict[str, object]]:
        if not self._path.exists():
            return []
        return [json.loads(line) for line in self._path.read_text().splitlines() if line]

    def total_micros(self) -> int:
        return sum(int(str(entry["cost_micros"])) for entry in self.entries())

    def allow(self, worst_micros: int) -> None:
        spent = self.total_micros()
        if spent + worst_micros > self.limit_micros:
            raise SpendingLimitReached(
                f"Stopped before spending more. Used ${spent / 1e6:.4f} of "
                f"${self.limit_micros / 1e6:.2f}, and the next call could cost up to "
                f"${worst_micros / 1e6:.4f}. Ask the owner before raising the limit."
            )

    def record(self, *, model: str, cost_micros: int, outcome: str) -> None:
        entry = {
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
            "model": model,
            "cost_micros": cost_micros,
            "outcome": outcome,
        }
        with self._path.open("a") as file:
            fcntl.flock(file, fcntl.LOCK_EX)
            file.write(json.dumps(entry) + "\n")


def main() -> None:
    from app.config import load_reader_settings

    settings = load_reader_settings()
    if settings.ledger_file is None:
        raise SystemExit("Run this with make spending.")
    ledger = Ledger(settings.ledger_file, settings.ledger_limit_micros)
    print(f"{len(ledger.entries())} calls, ${ledger.total_micros() / 1e6:.4f} of ", end="")
    print(f"${ledger.limit_micros / 1e6:.2f}")


if __name__ == "__main__":
    main()
