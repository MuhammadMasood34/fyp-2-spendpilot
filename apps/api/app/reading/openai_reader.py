"""Reads documents with OpenAI's Responses API.

Every request sends store=false, so OpenAI does not keep the response for later use. The call has no
tools, so the worst a hostile document can do is be read wrongly.
"""

import base64
import logging
import time
from collections.abc import Callable
from typing import Any, Literal, cast

import openai
from openai import OpenAI
from openai.types.responses import ResponseInputParam
from pydantic import ValidationError

from app.domain.draft import LookDraft, PaymentDraft, ReceiptDraft
from app.reading import prompt
from app.reading.ledger import Ledger
from app.reading.prices import PRICES
from app.reading.reader import (
    PaymentReading,
    ReaderUnavailable,
    ReadFailed,
    ReadHints,
    Reading,
    Usage,
)

log = logging.getLogger("spendpilot.reading")

PROVIDER = "openai"
Effort = Literal["none", "low", "medium", "high"]

MAX_OUTPUT_TOKENS = 6_000
# A high guess, used only to decide whether a call could pass a limit.
WORST_TOKENS_PER_PAGE = 6_000
TRIES = 3


class OpenAIReader:
    def __init__(
        self,
        client: OpenAI,
        model: str,
        *,
        effort: Effort = "none",
        ledger: Ledger | None = None,
        keep: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        """keep receives each raw answer. make eval uses it to save answers for the tests."""
        self._client = client
        self._keep = keep
        self.model = model
        self.price = PRICES[model]
        self._effort = effort
        self._ledger = ledger

    def worst_cost_micros(self, pages: list[bytes], hints: ReadHints) -> int:
        return self.price.cost(
            input_tokens=len(pages) * WORST_TOKENS_PER_PAGE
            + len(hints.page_text or "")
            + len(prompt.INSTRUCTIONS),
            cached_tokens=0,
            output_tokens=MAX_OUTPUT_TOKENS,
        )

    def read(self, pages: list[bytes], hints: ReadHints) -> Reading:
        for attempt in range(1, TRIES + 1):
            if self._ledger:
                self._ledger.allow(self.worst_cost_micros(pages, hints))
            try:
                return self._call(pages, hints)
            except (
                openai.APIConnectionError,
                openai.RateLimitError,
                openai.InternalServerError,
            ) as error:
                # A call that timed out may still have been charged for what was sent.
                timed_out = isinstance(error, openai.APITimeoutError)
                cost = self.worst_cost_micros(pages, hints) if timed_out else 0
                self._record(cost, type(error).__name__)
                if attempt == TRIES or getattr(error, "code", None) == "insufficient_quota":
                    raise ReaderUnavailable(type(error).__name__) from None
                time.sleep(2**attempt)
            except openai.APIStatusError as error:
                self._record(0, type(error).__name__)
                # The status and code, never the message: it can repeat part of the request.
                raise ReaderUnavailable(
                    f"{type(error).__name__} {error.status_code} {error.code}"
                ) from None
        raise AssertionError("unreachable")

    def _call(self, pages: list[bytes], hints: ReadHints) -> Reading:
        started = time.monotonic()
        raw = self._client.responses.with_raw_response.parse(
            model=self.model,
            instructions=prompt.INSTRUCTIONS,
            input=_input(pages, hints),
            text_format=ReceiptDraft,
            reasoning={"effort": self._effort},
            max_output_tokens=MAX_OUTPUT_TOKENS,
            store=False,
        )
        seconds_ms = round((time.monotonic() - started) * 1000)
        body = raw.http_response.json()
        if self._keep:
            self._keep(body)
        usage = self._usage(body, seconds_ms)
        self._record(usage.cost_micros, "read")
        try:
            response = raw.parse()
        except ValidationError:
            raise ReadFailed("the answer did not fit the form", usage) from None
        if response.status != "completed":
            raise ReadFailed("the answer was cut short", usage)
        if response.output_parsed is None:
            raise ReadFailed("the model declined to read it", usage)
        return Reading(response.output_parsed.without_card_numbers(), usage)

    def read_payment(self, pages: list[bytes], hints: ReadHints) -> PaymentReading:
        """A payment proof, in one call with the everyday model. No retry with a stronger one:
        the bank decides whether the money arrived, not this reading."""
        if self._ledger:
            self._ledger.allow(self.worst_cost_micros(pages, hints))
        started = time.monotonic()
        try:
            raw = self._client.responses.with_raw_response.parse(
                model=self.model,
                instructions=prompt.PAYMENT_INSTRUCTIONS,
                input=_input(pages, hints),
                text_format=PaymentDraft,
                reasoning={"effort": self._effort},
                max_output_tokens=1_000,
                store=False,
            )
        except openai.APIError as error:
            self._record(0, type(error).__name__)
            raise ReaderUnavailable(type(error).__name__) from None
        body = raw.http_response.json()
        if self._keep:
            self._keep(body)
        usage = self._usage(
            body, round((time.monotonic() - started) * 1000), prompt.PAYMENT_VERSION
        )
        self._record(usage.cost_micros, "payment")
        try:
            response = raw.parse()
        except ValidationError:
            raise ReadFailed("the answer did not fit the form", usage) from None
        if response.status != "completed" or response.output_parsed is None:
            raise ReadFailed("no usable answer", usage)
        return PaymentReading(response.output_parsed.without_card_numbers(), usage)

    def look(self, pages: list[bytes]) -> tuple[LookDraft | None, Usage]:
        """One cheap look at how the pages are drawn. A hint only; None when it gave nothing."""
        hints = ReadHints()
        if self._ledger:
            self._ledger.allow(self.worst_cost_micros(pages[:1], hints))
        started = time.monotonic()
        try:
            raw = self._client.responses.with_raw_response.parse(
                model=self.model,
                instructions=prompt.LOOK_INSTRUCTIONS,
                input=_input(pages[:1], hints),
                text_format=LookDraft,
                reasoning={"effort": self._effort},
                max_output_tokens=300,
                store=False,
            )
        except openai.APIError as error:
            self._record(0, type(error).__name__)
            raise ReaderUnavailable(type(error).__name__) from None
        body = raw.http_response.json()
        if self._keep:
            self._keep(body)
        usage = self._usage(body, round((time.monotonic() - started) * 1000), prompt.LOOK_VERSION)
        self._record(usage.cost_micros, "look")
        try:
            response = raw.parse()
        except ValidationError:
            return None, usage
        return (response.output_parsed if response.status == "completed" else None), usage

    def _usage(self, body: dict[str, Any], seconds_ms: int, version: str = prompt.VERSION) -> Usage:
        used = body.get("usage") or {}
        details = used.get("input_tokens_details") or {}
        tokens = {
            "input_tokens": int(used.get("input_tokens", 0)),
            "cached_tokens": int(details.get("cached_tokens", 0)),
            "output_tokens": int(used.get("output_tokens", 0)),
        }
        return Usage(
            provider=PROVIDER,
            model=str(body.get("model", self.model)),
            prompt_version=version,
            cost_micros=self.price.cost(**tokens),
            seconds_ms=seconds_ms,
            **tokens,
        )

    def _record(self, cost_micros: int, outcome: str) -> None:
        if self._ledger:
            self._ledger.record(model=self.model, cost_micros=cost_micros, outcome=outcome)


def _input(pages: list[bytes], hints: ReadHints) -> ResponseInputParam:
    content: list[dict[str, Any]] = [{"type": "input_text", "text": prompt.BEFORE_PAGES}]
    for page in pages:
        picture = base64.b64encode(page).decode()
        content.append(
            {
                "type": "input_image",
                "image_url": f"data:image/jpeg;base64,{picture}",
                "detail": "high",
            }
        )
    if hints.page_text:
        content.append({"type": "input_text", "text": prompt.text_layer(hints.page_text)})
    return cast(ResponseInputParam, [{"role": "user", "content": content}])


def make_readers(
    api_key: str,
    models: tuple[str, str],
    *,
    ledger: Ledger | None = None,
    effort: Effort = "none",
    client: OpenAI | None = None,
    keep: Callable[[dict[str, Any]], None] | None = None,
) -> tuple[OpenAIReader, OpenAIReader]:
    """The everyday reader and the stronger one. We retry ourselves, so every call is counted."""
    client = client or OpenAI(api_key=api_key, max_retries=0, timeout=60)
    first, second = (
        OpenAIReader(client, name, effort=effort, ledger=ledger, keep=keep) for name in models
    )
    return first, second
