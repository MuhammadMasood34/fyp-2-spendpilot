"""Opening files safely, and the limits on spending."""

import io
from pathlib import Path

import httpx2
import openai
import pytest
from PIL import Image

from app.reading.ledger import Ledger
from app.reading.openai_reader import make_readers
from app.reading.prepare import UnusableFile, inspect, locate, prepare
from app.reading.reader import ReaderUnavailable, ReadHints, SpendingLimitReached
from tests.desk import EXPECTED, MODELS, sample


def test_a_photo_taken_sideways_is_turned_upright() -> None:
    photo = Image.new("RGB", (400, 200), "white")
    exif = Image.Exif()
    exif[0x0112] = 6
    out = io.BytesIO()
    photo.save(out, "JPEG", exif=exif)
    prepared = prepare(out.getvalue())
    assert prepared.turned
    with Image.open(io.BytesIO(prepared.pages[0])) as page:
        assert page.width < page.height
        assert not page.getexif(), "where and when a photo was taken is not sent to a model"


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_every_sample_opens(name: str) -> None:
    prepared = prepare(sample(name))
    assert len(prepared.pages) == 1
    assert (prepared.page_text is not None) == name.endswith(".pdf")


def test_a_quote_is_found_on_the_page() -> None:
    boxes = locate(sample("01-cloudharbor-dec.pdf"), {"total": ("638.42", 1), "x": ("nope", 1)})
    assert set(boxes) == {"total"}
    box = boxes["total"]
    assert 0 < box.x < box.x + box.width < 10_000
    assert 0 < box.y < box.y + box.height < 10_000
    assert locate(sample("03-clifton-grill.jpg"), {"total": ("23,650", 1)}) == {}


def test_too_many_pages() -> None:
    out = io.BytesIO()
    page = Image.new("1", (10, 10))
    page.save(out, "PDF", save_all=True, append_images=[page] * 10)
    with pytest.raises(UnusableFile) as caught:
        inspect(out.getvalue())
    assert caught.value.code == "too_many_pages"


def client(respond: httpx2.Response | Exception) -> openai.OpenAI:
    def handle(_: httpx2.Request) -> httpx2.Response:
        if isinstance(respond, Exception):
            raise respond
        return respond

    return openai.OpenAI(
        api_key="test",
        max_retries=0,
        http_client=httpx2.Client(transport=httpx2.MockTransport(handle)),
    )


def test_the_ledger_stops_before_a_call_that_could_pass_the_limit(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "spending.jsonl", 2_000_000)
    reader, _ = make_readers("test", MODELS, ledger=ledger, client=client(httpx2.Response(500)))
    worst = reader.worst_cost_micros([b"page"], ReadHints())
    assert worst > 0
    ledger.record(model="x", cost_micros=2_000_000 - worst + 1, outcome="read")
    with pytest.raises(SpendingLimitReached):
        reader.read([b"page"], ReadHints())
    assert len(ledger.entries()) == 1, "no call was made"


def test_failed_calls_are_counted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.reading.openai_reader.time.sleep", lambda _: None)
    ledger = Ledger(tmp_path / "spending.jsonl", 2_000_000)
    slow = client(httpx2.ReadTimeout("slow"))
    reader, _ = make_readers("test", MODELS, ledger=ledger, client=slow)
    with pytest.raises(ReaderUnavailable):
        reader.read([b"page"], ReadHints())
    # A call that timed out may have been charged, so it counts as the most it could cost.
    assert ledger.total_micros() == 3 * reader.worst_cost_micros([b"page"], ReadHints())
