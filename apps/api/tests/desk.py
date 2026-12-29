"""Uploads sample files the way the browser does, and reads them the way the worker does.

Real answers from both models were recorded once with `make eval --save-answers`. They are replayed
through the OpenAI library itself, so nothing here costs money or needs a key.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen
from uuid import UUID

import httpx2
import openai
from pydantic import SecretStr
from sqlalchemy.orm import Session, sessionmaker

from app.fx import RateFinder
from app.reading.job import ReadDocument, Work
from app.reading.openai_reader import make_readers
from app.storage import Storage
from tests.conftest import SECRET_KEY, Person, Signer

MODELS = ("gpt-6-luna", "gpt-6.1-terra")
ANSWERS = Path(__file__).parent / "answers"
SAMPLES = Path(__file__).parents[3] / "sample-data"
EXPECTED = {
    Path(document["file"]).name: document
    for document in json.loads((SAMPLES / "expected.json").read_text())["documents"]
}

type Change = Callable[[dict[str, Any]], None]


def sample(name: str) -> bytes:
    return (SAMPLES / "receipts" / name).read_bytes()


def answer(name: str, model: str, change: Change | None = None) -> dict[str, Any]:
    """What a model said about a sample file. change() edits the form it filled in."""
    body: dict[str, Any] = json.loads((ANSWERS / f"{Path(name).stem}.{model}.json").read_text())
    if change:
        for item in body["output"]:
            for part in item.get("content") or []:
                form = json.loads(part["text"])
                change(form)
                part["text"] = json.dumps(form)
    return body


@dataclass
class Desk:
    signer: Signer
    sessions: sessionmaker[Session]
    requests: list[dict[str, Any]] = field(default_factory=list)
    # Exchange rates the worker may fetch. None fetches nothing, as in the worker without a source.
    rates: RateFinder | None = None

    def send(self, person: Person, content: bytes) -> str:
        """Ask for a link and put the file there, as the browser does. Returns the upload's id."""
        link = person.post("/v1/documents/upload-url", {"size_bytes": max(len(content), 1)})
        assert link.status_code == 200, link.text
        put = Request(link.json()["url"], data=content, method="PUT")  # noqa: S310
        with urlopen(put) as response:  # noqa: S310
            assert response.status == 200
        upload_id: str = link.json()["upload_id"]
        return upload_id

    def add(self, person: Person, name: str, content: bytes | None = None, **more: Any) -> Any:
        upload_id = self.send(person, sample(name) if content is None else content)
        return person.post("/v1/documents", {"upload_id": upload_id, "file_name": name, **more})

    def work(
        self, respond: Callable[[dict[str, Any]], httpx2.Response], limit_micros: int = 5_000_000
    ) -> Work:
        def handle(request: httpx2.Request) -> httpx2.Response:
            body = json.loads(request.content)
            self.requests.append(body)
            return respond(body)

        client = openai.OpenAI(
            api_key="test",
            max_retries=0,
            http_client=httpx2.Client(transport=httpx2.MockTransport(handle)),
        )
        reader, strong_reader = make_readers("test", MODELS, client=client)
        work = Work(
            sessions=self.sessions,
            storage=Storage(self.signer.url, SecretStr(SECRET_KEY).get_secret_value()),
            reader=reader,
            strong_reader=strong_reader,
            monthly_limit_micros=limit_micros,
        )
        return replace(work, rates=self.rates) if self.rates else work

    def read(
        self,
        person: Person,
        document_id: str,
        name: str,
        *,
        change: Change | None = None,
        attempt: int = 1,
        limit_micros: int = 5_000_000,
        strong: bool = False,
    ) -> Any:
        """Read a document with the recorded answers for one sample file."""
        work = self.work(
            lambda body: httpx2.Response(200, json=answer(name, body["model"], change)),
            limit_micros,
        )
        return self.run(person, document_id, work, attempt, strong=strong)

    def run(
        self,
        person: Person,
        document_id: str,
        work: Work,
        attempt: int = 1,
        *,
        strong: bool = False,
    ) -> Any:
        assert person.org_id
        ReadDocument(work, person.org_id, UUID(document_id), attempt, strong=strong).run()
        work.storage.close()
        return person.get(f"/v1/documents/{document_id}").json()

    def add_and_read(
        self, person: Person, name: str, *, change: Change | None = None, **more: Any
    ) -> Any:
        added = self.add(person, name, **more)
        assert added.status_code == 201, added.text
        return self.read(person, added.json()["document"]["id"], name, change=change)
