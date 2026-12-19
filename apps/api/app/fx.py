"""Exchange rates fetched from Frankfurter (frankfurter.dev): free, no key.

Only currency codes and dates are sent, never anything about an organization. PKR comes from the
State Bank of Pakistan first. It publishes once a month, so when it has nothing for a date yet, the
blended daily rate Frankfurter works out from many central banks is used, and saved as such.
"""

import json
import logging
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol

import httpx

from app.domain.money import Currency
from app.domain.rates import USABLE_DAYS, Pair, Rate, find_rate

log = logging.getLogger("spendpilot.fx")

SBP = "State Bank of Pakistan"
BLENDED = "Frankfurter"
TIMEOUT_SECONDS = 5
# A date that had no rate is not asked for again for this long.
FORGET_SECONDS = 3600


class RatesUnavailable(Exception):
    """The service could not be reached, or answered with something unexpected."""


class RateSource(Protocol):
    def fetch(self, one: Currency, other: Currency, first: date, last: date) -> list[Rate]: ...

    def latest(self, one: Currency, other: Currency) -> Rate | None: ...


class NoRates:
    """For tests and the sample company: nothing is ever fetched."""

    def fetch(self, one: Currency, other: Currency, first: date, last: date) -> list[Rate]:
        return []

    def latest(self, one: Currency, other: Currency) -> Rate | None:
        return None


class Frankfurter:
    def __init__(self, url: str, client: httpx.Client | None = None) -> None:
        self._url = url.rstrip("/")
        self._client = client or httpx.Client(timeout=TIMEOUT_SECONDS)

    def fetch(self, one: Currency, other: Currency, first: date, last: date) -> list[Rate]:
        """Every rate that could cover a day from first to last: 1 `one` = x `other`."""
        days = [first + timedelta(days=n) for n in range((last - first).days + 1)]
        found: list[Rate] = []
        if Currency.PKR in (one, other):
            found += self._rows(one, other, first - timedelta(days=USABLE_DAYS), last, SBP)
        gaps = [day for day in days if find_rate(found, one, other, day) is None]
        if gaps:
            start = gaps[0] - timedelta(days=USABLE_DAYS)
            found += self._rows(one, other, start, gaps[-1], BLENDED)
        return found

    def latest(self, one: Currency, other: Currency) -> Rate | None:
        rows = self._get({"base": one.value, "quotes": other.value})
        rates = self._parse(rows, one, other, date.max, BLENDED)
        return max(rates, key=lambda rate: rate.on, default=None)

    def _rows(
        self, one: Currency, other: Currency, start: date, end: date, name: str
    ) -> list[Rate]:
        params = {"base": one.value, "quotes": other.value, "from": str(start), "to": str(end)}
        if name == SBP:
            params = {"providers": "SBP", **params}
        return self._parse(self._get(params), one, other, end, name)

    def _get(self, params: Mapping[str, str]) -> list[Any]:
        try:
            response = self._client.get(f"{self._url}/v2/rates", params=params)
            response.raise_for_status()
            # Rates are read as decimals: a float would change the last digits.
            rows = json.loads(response.text, parse_float=Decimal, parse_int=Decimal)
        except (httpx.HTTPError, ValueError) as error:
            raise RatesUnavailable(type(error).__name__) from None
        if not isinstance(rows, list):
            raise RatesUnavailable("not a list")
        return rows

    @staticmethod
    def _parse(
        rows: Sequence[Any], one: Currency, other: Currency, end: date, name: str
    ) -> list[Rate]:
        now = datetime.now(UTC)
        rates = []
        for item in rows:
            try:
                on = date.fromisoformat(item["date"])
                value = Decimal(item["rate"])
                pair = (item["base"], item["quote"])
            except (KeyError, TypeError, ValueError, InvalidOperation):
                continue
            if pair != (one.value, other.value) or on > end or not value > 0:
                continue
            rates.append(Rate(on, one, other, value, name, now))
        return rates


class RateFinder:
    """Fetches what is missing, once. A failing service never stops the work that asked."""

    def __init__(self, source: RateSource, clock: Callable[[], float] = time.monotonic) -> None:
        self.source = source
        self._clock = clock
        self._empty: dict[tuple[Pair, date], float] = {}

    @property
    def on(self) -> bool:
        return not isinstance(self.source, NoRates)

    def fetch(self, wanted: Mapping[Pair, Sequence[date]]) -> list[Rate]:
        now = self._clock()
        found: list[Rate] = []
        for pair, days in wanted.items():
            fresh = [
                day
                for day in days
                if now - self._empty.get((pair, day), -FORGET_SECONDS) >= FORGET_SECONDS
            ]
            if not fresh:
                continue
            # Asked as 1 USD = x PKR, never 1 PKR = x USD: the numbers people know.
            one, other = pair if pair[0] != Currency.PKR else pair[::-1]
            try:
                rates = self.source.fetch(one, other, fresh[0], fresh[-1])
            except RatesUnavailable as problem:
                log.warning("Exchange rates are unavailable: %s", problem)
                continue
            for day in fresh:
                if find_rate(rates, *pair, day) is None:
                    self._empty[(pair, day)] = now
            found += rates
        return found

    def latest(self, one: Currency, other: Currency) -> Rate | None:
        try:
            return self.source.latest(one, other)
        except RatesUnavailable as problem:
            log.warning("Exchange rates are unavailable: %s", problem)
            return None


def rate_finder(url: str) -> RateFinder:
    return RateFinder(Frankfurter(url) if url else NoRates())
