"""Record what the everyday model says about sample files, so the sample company and tests can
replay it without calling anyone. Costs a fraction of a cent per file, counted in the ledger.

    uv run python -m app.record_answers payment ../../sample-data/fake-check/21-....png
"""

import json
import sys
from pathlib import Path
from typing import Any

from app.config import load_reader_settings
from app.reading.ledger import Ledger
from app.reading.openai_reader import make_readers
from app.reading.prepare import prepare
from app.reading.reader import ReadHints

ANSWERS = Path(__file__).parents[1] / "tests" / "answers"


def main(kind: str, paths: list[str]) -> None:
    settings = load_reader_settings()
    ledger = (
        Ledger(settings.ledger_file, settings.ledger_limit_micros) if settings.ledger_file else None
    )
    for name in paths:
        path = Path(name)
        kept: list[dict[str, Any]] = []
        reader, strong = make_readers(
            settings.openai_api_key.get_secret_value(),
            (settings.reader_model, settings.strong_model),
            ledger=ledger,
            keep=kept.append,
        )
        prepared = prepare(path.read_bytes())
        hints = ReadHints(prepared.page_text)
        if kind == "payment":
            print(path.name, reader.read_payment(prepared.pages, hints).draft)
        elif kind == "receipt":
            for model, one in ((settings.reader_model, reader), (settings.strong_model, strong)):
                print(path.name, model, one.read(prepared.pages, hints).draft)
                target = ANSWERS / f"{path.stem}.{model}.json"
                target.write_text(json.dumps(kept[-1], indent=2) + "\n")
            continue
        elif kind == "look":
            print(path.name, reader.look(prepared.pages)[0])
            target = ANSWERS / f"{path.stem}.{settings.reader_model}.look.json"
            target.write_text(json.dumps(kept[-1], indent=2) + "\n")
            continue
        else:
            raise SystemExit(f"Unknown kind {kind}")
        target = ANSWERS / f"{path.stem}.{settings.reader_model}.json"
        target.write_text(json.dumps(kept[-1], indent=2) + "\n")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
