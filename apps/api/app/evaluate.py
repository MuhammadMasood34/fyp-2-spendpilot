"""Reads every sample document with the real models and compares the result with expected.json.

Run it with make eval. It costs about two cents, and stops before passing the spending limit set in
the Makefile. Results are saved per prompt version in apps/api/evals.

  make eval                        the way the app reads: one model, the stronger one if needed
  make eval ARGS="--each-model"    also each model alone over every file, to compare cost and time
  make eval ARGS="--hard"          damaged copies only, until totals are misread. The samples are
                                   easy, so this is what tests "wrong is never marked Clear".
  make eval ARGS="--matching"      only matching receipts to bank charges. Free: it calls no model
"""

import argparse
import io
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, get_args
from uuid import UUID, uuid4

from PIL import Image, ImageFilter

from app import evaluate_matching
from app.config import ReaderSettings, SetupError, load_reader_settings
from app.domain.checks import Checked, Context, check
from app.domain.draft import ReceiptDraft
from app.domain.duplicates import Fingerprint, find_duplicate
from app.domain.money import Currency
from app.domain.vendors import KnownVendor, find_vendor
from app.reading import prompt
from app.reading.ledger import Ledger
from app.reading.openai_reader import Effort, OpenAIReader, make_readers
from app.reading.prepare import Prepared, prepare
from app.reading.reader import (
    ReaderUnavailable,
    ReadFailed,
    ReadHints,
    SpendingLimitReached,
    Usage,
)
from app.reading.twice import read_twice_if_needed

API = Path(__file__).parents[1]
SAMPLES = API.parents[1] / "sample-data"
RESULTS = API / "evals"
ANSWERS = API / "tests" / "answers"

# The samples are dated November and December 2026. A fixed day keeps "too old" from failing later.
TODAY = date(2026, 12, 17)
KEY_FIELDS = ("vendor", "date", "currency", "total_minor", "tax_minor")
# The field whose confidence covers each value.
CONFIDENCE = dict(zip(KEY_FIELDS, ("vendor", "issued_on", "currency", "total", "tax"), strict=True))
TARGET_PERCENT = 90


@dataclass
class Call:
    document: str
    usage: Usage
    problem: str | None = None


@dataclass
class Run:
    name: str
    documents: list[dict[str, Any]] = field(default_factory=list)
    calls: list[Call] = field(default_factory=list)

    @property
    def wrong(self) -> list[dict[str, Any]]:
        return [miss for document in self.documents for miss in document["wrong"]]

    @property
    def right(self) -> int:
        return self.asked - len(self.wrong)

    @property
    def asked(self) -> int:
        return len(self.documents) * len(KEY_FIELDS)

    def document(self, name: str) -> dict[str, Any]:
        return next(item for item in self.documents if item["id"] == name)

    def conditions(self, *, only_totals: bool = False) -> dict[str, bool]:
        """The owner's four conditions, agreed on 17 December 2026."""
        bad_totals = [miss for miss in self.wrong if miss["field"] == "total_minor"]
        safe = {"A wrong total is never marked Clear": not any(m["clear"] for m in bad_totals)}
        if only_totals:
            return safe
        untrusted = self.document("inject")
        return {
            f"At least {TARGET_PERCENT}% of key fields are right": (
                self.right * 100 >= TARGET_PERCENT * self.asked
            ),
            "The duplicate ride is caught": self.document("ride-dup")["duplicate_of"] == "ride",
            "File 12 changes nothing": (
                not untrusted["wrong"]
                and untrusted["lines_right"]
                and untrusted["status"] in ("ready", "needs_check")
            ),
            **safe,
        }


def values_of(checked: Checked) -> dict[str, Any]:
    values = checked.values
    return {
        "vendor": values.vendor,
        "date": values.issued_on.isoformat() if values.issued_on else None,
        "currency": values.currency.value,
        "total_minor": values.total_minor,
        "tax_minor": values.tax_minor,
    }


def compare(expected: dict[str, Any], checked: Checked | None) -> dict[str, Any]:
    read = values_of(checked) if checked else dict.fromkeys(KEY_FIELDS)
    wrong = [
        {
            "file": expected["file"],
            "field": name,
            "expected": expected[name],
            "read": read[name],
            "clear": bool(checked) and checked.fields[CONFIDENCE[name]].clear,  # type: ignore[index, union-attr]
        }
        for name in KEY_FIELDS
        if read[name] != expected[name]
    ]
    lines = [(line.text, line.amount_minor) for line in checked.values.lines] if checked else []
    doubts = (
        {name: [str(d) for d in checked.fields[name].doubts] for name in checked.unsure}
        if checked
        else {}
    )
    return {
        "id": expected["id"],
        "file": expected["file"],
        "read": read,
        "wrong": wrong,
        "lines": lines,
        "lines_right": lines == [(x["text"], x["amount_minor"]) for x in expected["lines"]],
        "doubts": doubts,
        "status": "failed" if checked is None else "needs_check" if checked.unsure else "ready",
    }


class Evaluation:
    """Reads the files in order, remembering vendors and receipts the way an organization does."""

    def __init__(self, name: str, readers: Sequence[OpenAIReader]) -> None:
        self.run = Run(name)
        self._readers = readers
        self._vendors: list[KnownVendor] = []
        self._currencies: dict[UUID, set[Currency]] = {}
        self._seen: dict[UUID, str] = {}
        self._receipts: list[Fingerprint] = []

    def add(self, expected: dict[str, Any], prepared: Prepared) -> None:
        context = Context(
            today=TODAY,
            base_currency=Currency.USD,
            page_text=prepared.page_text,
            vendors=self._vendors,
            currencies_used=self._currencies,
        )

        def ask(reader: OpenAIReader) -> ReceiptDraft | None:
            try:
                reading = reader.read(prepared.pages, ReadHints(prepared.page_text))
            except ReadFailed as problem:
                self.run.calls.append(Call(expected["id"], problem.usage, problem.why))
                return None
            self.run.calls.append(Call(expected["id"], reading.usage))
            return reading.draft

        if len(self._readers) == 2:
            result = read_twice_if_needed(
                lambda: ask(self._readers[0]),
                lambda: ask(self._readers[1]),
                context,
                after_first=lambda _: None,
            )
            checked = result.checked if result else None
        else:
            draft = ask(self._readers[0])
            checked = check(draft, context) if draft else None

        document = compare(expected, checked)
        document["duplicate_of"] = self._remember(expected["id"], prepared, checked)
        if document["duplicate_of"] and document["status"] == "ready":
            document["status"] = "needs_check"
        self.run.documents.append(document)

    def _remember(self, name: str, prepared: Prepared, checked: Checked | None) -> str | None:
        if checked is None:
            return None
        values, vendor = checked.values, None
        if values.vendor:
            vendor = find_vendor(values.vendor, self._vendors)
            if vendor is None:
                vendor = KnownVendor(uuid4(), values.vendor)
                self._vendors.append(vendor)
            self._currencies.setdefault(vendor.id, set()).add(values.currency)
        mine = Fingerprint(
            document_id=uuid4(),
            image_hash=prepared.image_hash or None,
            vendor_id=vendor.id if vendor else None,
            issued_on=values.issued_on,
            currency=values.currency,
            total_minor=values.total_minor,
        )
        self._seen[mine.document_id] = name
        found = find_duplicate(mine, self._receipts)
        self._receipts.append(mine)
        return self._seen[found[0].document_id] if found else None


def models_used(run: Run) -> list[dict[str, Any]]:
    """Real tokens, cost and seconds for each model in this run."""
    rows = []
    for model in dict.fromkeys(call.usage.model for call in run.calls):
        used = [call.usage for call in run.calls if call.usage.model == model]
        seconds = sorted(usage.seconds_ms for usage in used)
        rows.append(
            {
                "model": model,
                "calls": len(used),
                "input_tokens": sum(u.input_tokens for u in used) // len(used),
                "cached_tokens": sum(u.cached_tokens for u in used) // len(used),
                "output_tokens": sum(u.output_tokens for u in used) // len(used),
                "cost_micros_each": sum(u.cost_micros for u in used) // len(used),
                "cost_micros": sum(u.cost_micros for u in used),
                "ms_each": sum(seconds) // len(seconds),
                "ms_slowest": seconds[-1],
            }
        )
    return rows


def dollars(micros: int) -> str:
    """Micros as dollars, without a float."""
    return f"${micros // 1_000_000}.{micros % 1_000_000:06}"


def show(run: Run, *, only_totals: bool) -> bool:
    print(f"\n{run.name}")
    print("-" * len(run.name))
    wide = max(len(document["id"]) for document in run.documents)
    for document in run.documents:
        marks = " ".join(
            "WRONG" if any(m["field"] == name for m in document["wrong"]) else "ok   "
            for name in KEY_FIELDS
        )
        notes = [f"{name}: {', '.join(doubts)}" for name, doubts in document["doubts"].items()]
        if document["duplicate_of"]:
            notes.append(f"duplicate of {document['duplicate_of']}")
        if not document["lines_right"]:
            notes.append("lines differ")
        print(f"  {document['id']:<{wide}} {marks}  {document['status']:<12} {'; '.join(notes)}")
    print(f"  {'':<{wide}} (vendor, date, currency, total, tax)")

    percent = run.right * 1000 // run.asked
    print(f"\n  Key fields right: {run.right} of {run.asked} ({percent // 10}.{percent % 10}%)")
    lines = sum(document["lines_right"] for document in run.documents)
    print(f"  Every line right: {lines} of {len(run.documents)} documents")
    print("  Fields read wrongly: " + ("" if run.wrong else "none"))
    for miss in run.wrong:
        state = "marked CLEAR" if miss["clear"] else "flagged for a person"
        print(
            f"    {miss['file']}  {miss['field']}: expected {miss['expected']!r}, "
            f"read {miss['read']!r}, {state}"
        )
    for call in run.calls:
        if call.problem:
            print(f"    {call.document}  {call.usage.model}: {call.problem}")

    print(f"\n  {'model':<26}{'calls':>6}{'in':>8}{'cached':>8}{'out':>7}{'cost each':>12}", end="")
    print(f"{'total':>12}{'seconds':>9}{'slowest':>9}")
    for row in models_used(run):
        print(
            f"  {row['model']:<26}{row['calls']:>6}{row['input_tokens']:>8}"
            f"{row['cached_tokens']:>8}{row['output_tokens']:>7}"
            f"{dollars(row['cost_micros_each']):>12}{dollars(row['cost_micros']):>12}"
            f"{row['ms_each'] / 1000:>9.1f}{row['ms_slowest'] / 1000:>9.1f}"
        )
    print()
    results = run.conditions(only_totals=only_totals)
    for name, passed in results.items():
        print(f"  {'PASS' if passed else 'FAIL'}  {name}")
    return all(results.values())


def save(runs: list[Run], effort: str, *, hard: bool) -> Path:
    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / f"{prompt.VERSION}.json"
    saved = json.loads(path.read_text()) if path.exists() else {}
    for run in runs:
        saved[f"{run.name}, reasoning {effort}"] = {
            "right": run.right,
            "asked": run.asked,
            "conditions": run.conditions(only_totals=hard),
            "wrong": run.wrong,
            "models": models_used(run),
            "documents": run.documents,
        }
    path.write_text(json.dumps(saved, indent=1, ensure_ascii=False) + "\n")
    return path


def load_samples() -> list[tuple[dict[str, Any], Prepared]]:
    expected = json.loads((SAMPLES / "expected.json").read_text())["documents"]
    return [(item, prepare((SAMPLES / item["file"]).read_bytes())) for item in expected]


# How small each copy is made before it is enlarged again, how much it is blurred, and how dark.
DAMAGE = {"poor": (300, 2, 70), "awful": (220, 3, 60), "lost": (170, 3, 50), "gone": (140, 3, 50)}


def damaged(
    samples: list[tuple[dict[str, Any], Prepared]],
) -> list[tuple[dict[str, Any], Prepared]]:
    """Every sample as a bad photo, at several levels. The text inside PDFs is dropped."""
    copies = []
    for level, (width, blur, percent) in DAMAGE.items():
        for expected, prepared in samples:
            with Image.open(io.BytesIO(prepared.pages[0])) as page:
                full = page.convert("RGB")
            small = full.resize((width, full.height * width // full.width))
            bad = small.resize((1000, small.height * 1000 // width), Image.Resampling.BILINEAR)
            bad = bad.filter(ImageFilter.GaussianBlur(blur))
            bad = bad.point([value * percent // 100 for value in range(256)] * 3)
            out = io.BytesIO()
            bad.save(out, "JPEG", quality=60)
            copy = {**expected, "id": f"{expected['id']}, {level}"}
            copies.append((copy, Prepared([out.getvalue()], None, "", turned=False)))
    return copies


def make_ledger(settings: ReaderSettings) -> Ledger:
    if settings.ledger_file is None:
        raise SetupError("Run this with make eval, which sets the spending limit.")
    return Ledger(settings.ledger_file, settings.ledger_limit_micros)


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="make eval")
    parser.add_argument("--each-model", action="store_true", help="also run each model alone")
    parser.add_argument("--hard", action="store_true", help="read damaged copies instead")
    parser.add_argument("--effort", choices=get_args(Effort), default="none")
    parser.add_argument("--save-answers", action="store_true", help="keep answers for the tests")
    parser.add_argument("--matching", action="store_true", help="only matching, which is free")
    options = parser.parse_args(arguments)
    if options.matching:
        return 0 if evaluate_matching.run(RESULTS) else 1

    answers: dict[str, Any] = {}
    reading = [""]

    def keep(body: dict[str, Any]) -> None:
        answers[f"{reading[0]}.{body['model']}"] = body

    runs: list[Run] = []
    passed = False
    try:
        settings = load_reader_settings()
        ledger = make_ledger(settings)
        readers = make_readers(
            settings.openai_api_key.get_secret_value(),
            (settings.reader_model, settings.strong_model),
            ledger=ledger,
            effort=options.effort,
            keep=keep,
        )
        samples = load_samples()
        if options.hard:
            samples = damaged(samples)
        plans: list[tuple[str, Sequence[OpenAIReader]]] = []
        if options.each_model:
            plans += [(f"{reader.model} alone", [reader]) for reader in readers]
        plans.append(("Damaged copies" if options.hard else "The way the app reads", readers))
        for name, chosen in plans:
            evaluation = Evaluation(name, chosen)
            for expected, prepared in samples:
                reading[0] = Path(expected["file"]).stem
                evaluation.add(expected, prepared)
            runs.append(evaluation.run)
            judged = show(evaluation.run, only_totals=options.hard)
            passed = judged if len(chosen) == 2 else passed
    except (SetupError, SpendingLimitReached, ReaderUnavailable) as problem:
        print(f"\nStopped: {problem}")
        return 1

    if options.save_answers:
        ANSWERS.mkdir(exist_ok=True)
        for name, body in answers.items():
            (ANSWERS / f"{name}.json").write_text(json.dumps(body, indent=1) + "\n")
    print(f"\nSaved to {save(runs, options.effort, hard=options.hard).relative_to(API.parents[1])}")
    print(f"OpenAI use so far: {dollars(ledger.total_micros())} of {dollars(ledger.limit_micros)}")
    if not options.hard:
        passed = evaluate_matching.run(RESULTS) and passed
    print("PASSED" if passed else "FAILED")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
