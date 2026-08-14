from __future__ import annotations

import json
import os
import stat
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any


class ProviderError(RuntimeError):
    pass


@dataclass(frozen=True)
class Quote:
    symbol: str
    price: Decimal
    previous_close: Decimal | None
    currency: str
    as_of: str
    provider: str


@dataclass(frozen=True)
class HistoricalQuote:
    symbol: str
    price: Decimal
    currency: str
    as_of: str
    interval: str
    provider: str


class YahooProvider:
    """Best-effort adapter for Yahoo Finance's unofficial chart endpoint."""

    name = "yahoo"
    endpoint = "https://query1.finance.yahoo.com/v8/finance/chart/{}"

    def _request(self, symbol: str, query: dict[str, str]) -> dict[str, Any]:
        encoded = urllib.parse.quote(symbol, safe="")
        url = self.endpoint.format(encoded) + "?" + urllib.parse.urlencode(query)
        request = urllib.request.Request(
            url,
            headers={"User-Agent": "omarchy-portfolio-tracker/0.1"},
        )
        try:
            with urllib.request.urlopen(request, timeout=18) as response:
                payload = json.load(response)
        except urllib.error.HTTPError as exc:
            raise ProviderError(f"Yahoo Finance request for {symbol} failed: HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise ProviderError(f"Yahoo Finance request for {symbol} failed: {exc}") from exc
        if not isinstance(payload, dict):
            raise ProviderError(f"Yahoo Finance returned an unexpected response for {symbol}")
        error = payload.get("chart", {}).get("error")
        if error:
            detail = error.get("description") if isinstance(error, dict) else error
            raise ProviderError(f"Yahoo Finance request for {symbol} failed: {detail}")
        return payload

    def fetch(self, symbol: str) -> Quote:
        # A one-day range makes chartPreviousClose the prior trading-session
        # close. Longer ranges make it the close before the entire range.
        payload = self._request(symbol, {"range": "1d", "interval": "1m"})
        try:
            result = payload["chart"]["result"][0]
            meta = result["meta"]
            price = Decimal(str(meta["regularMarketPrice"]))
            previous = meta.get("chartPreviousClose")
            if previous is None:
                previous = meta.get("previousClose")
            currency = str(meta["currency"]).upper()
            timestamp = int(meta.get("regularMarketTime") or result["timestamp"][-1])
        except (InvalidOperation, KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderError(f"Yahoo Finance returned an unexpected quote for {symbol}") from exc
        if not price.is_finite() or price <= 0:
            raise ProviderError(f"Yahoo Finance returned a non-positive price for {symbol}")

        return Quote(
            symbol=symbol,
            price=price,
            previous_close=Decimal(str(previous)) if previous is not None else None,
            currency=currency,
            as_of=datetime.fromtimestamp(timestamp, timezone.utc).isoformat(),
            provider=self.name,
        )

    def fetch_history(
        self, symbol: str, start: datetime, end: datetime, interval: str
    ) -> list[HistoricalQuote]:
        payload = self._request(
            symbol,
            {
                "period1": str(int(start.timestamp())),
                "period2": str(int(end.timestamp())),
                "interval": interval,
                "events": "history",
                "includeAdjustedClose": "true",
            },
        )
        try:
            result = payload["chart"]["result"][0]
            currency = str(result["meta"]["currency"]).upper()
            timestamps = result.get("timestamp") or []
            adjusted = result.get("indicators", {}).get("adjclose", [{}])[0].get("adjclose")
            closes = adjusted or result["indicators"]["quote"][0]["close"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(f"Yahoo Finance returned unexpected history for {symbol}") from exc
        return [
            HistoricalQuote(
                symbol=symbol,
                price=Decimal(str(close)),
                currency=currency,
                as_of=datetime.fromtimestamp(int(timestamp), timezone.utc).isoformat(),
                interval=interval,
                provider=self.name,
            )
            for timestamp, close in zip(timestamps, closes)
            if close is not None
        ]

    def fetch_fx(self, base: str, quote: str) -> Quote:
        return self.fetch(f"{base.upper()}{quote.upper()}=X")

    def fetch_fx_history(
        self, base: str, quote: str, start: datetime, end: datetime, interval: str
    ) -> list[HistoricalQuote]:
        return self.fetch_history(f"{base.upper()}{quote.upper()}=X", start, end, interval)


class CommandProvider:
    """Explicit local executable adapter using a small JSON protocol."""

    name = "command"
    max_output_bytes = 20 * 1024 * 1024

    def __init__(self, command: str):
        raw = Path(command).expanduser()
        if not raw.is_absolute():
            raise ProviderError("provider command must be an absolute path")
        try:
            resolved = raw.resolve(strict=True)
            details = resolved.stat()
        except OSError as exc:
            raise ProviderError(f"provider command is unavailable: {raw}") from exc
        if not resolved.is_file() or not os.access(resolved, os.X_OK):
            raise ProviderError(f"provider command is not an executable file: {resolved}")
        if details.st_uid != os.getuid():
            raise ProviderError("provider command must be owned by the current user")
        if details.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            raise ProviderError("provider command must not be writable by group or others")
        self.command = resolved

    def _request(self, arguments: list[str], timeout: int = 60) -> dict[str, Any]:
        try:
            result = subprocess.run(
                [str(self.command), *arguments],
                capture_output=True,
                check=False,
                text=True,
                timeout=timeout,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ProviderError(f"provider command failed: {exc}") from exc
        if result.returncode != 0:
            detail = result.stderr.strip()[:500] or f"exit status {result.returncode}"
            raise ProviderError(f"provider command failed: {detail}")
        if len(result.stdout.encode("utf-8")) > self.max_output_bytes:
            raise ProviderError("provider command returned more than 20 MiB")
        try:
            payload = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise ProviderError("provider command returned invalid JSON") from exc
        if not isinstance(payload, dict):
            raise ProviderError("provider command must return a JSON object")
        return payload

    @staticmethod
    def _currency(payload: dict[str, Any]) -> str:
        currency = str(payload.get("currency") or "").strip().upper()
        if len(currency) != 3 or not currency.isalpha():
            raise ProviderError("provider command returned an invalid currency")
        return currency

    @staticmethod
    def _decimal(value: Any, field: str) -> Decimal:
        try:
            number = Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ProviderError(f"provider command returned an invalid {field}") from exc
        if not number.is_finite() or number <= 0:
            raise ProviderError(f"provider command returned a non-positive {field}")
        return number

    @staticmethod
    def _as_of(value: Any) -> str:
        text = str(value or "").strip()
        try:
            moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ProviderError("provider command returned an invalid asOf timestamp") from exc
        if moment.tzinfo is None:
            raise ProviderError("provider command asOf timestamp must include a timezone")
        return moment.astimezone(timezone.utc).isoformat()

    def _quote(self, payload: dict[str, Any], symbol: str) -> Quote:
        previous = payload.get("previousClose")
        return Quote(
            symbol=symbol,
            price=self._decimal(payload.get("price"), "price"),
            previous_close=self._decimal(previous, "previousClose") if previous is not None else None,
            currency=self._currency(payload),
            as_of=self._as_of(payload.get("asOf")),
            provider=self.name,
        )

    def fetch(self, symbol: str) -> Quote:
        return self._quote(self._request(["quote", symbol]), symbol)

    def fetch_fx(self, base: str, quote: str) -> Quote:
        symbol = f"{base.upper()}/{quote.upper()}"
        return self._quote(self._request(["fx", base.upper(), quote.upper()]), symbol)

    def fetch_history(
        self,
        symbol: str,
        start: datetime,
        end: datetime,
        interval: str,
    ) -> list[HistoricalQuote]:
        payload = self._request(
            ["history", symbol, start.isoformat(), end.isoformat(), interval],
            timeout=120,
        )
        currency = self._currency(payload)
        values = payload.get("values")
        if not isinstance(values, list):
            raise ProviderError("provider command history response requires a values array")
        if len(values) > 100_000:
            raise ProviderError("provider command returned more than 100,000 history points")
        quotes: list[HistoricalQuote] = []
        for value in values:
            if not isinstance(value, dict):
                raise ProviderError("provider command history values must be JSON objects")
            quotes.append(
                HistoricalQuote(
                    symbol=symbol,
                    price=self._decimal(value.get("price"), "history price"),
                    currency=currency,
                    as_of=self._as_of(value.get("asOf")),
                    interval=interval,
                    provider=self.name,
                )
            )
        return quotes

    def fetch_fx_history(
        self, base: str, quote: str, start: datetime, end: datetime, interval: str
    ) -> list[HistoricalQuote]:
        return self.fetch_history(f"{base.upper()}/{quote.upper()}", start, end, interval)


def provider(name: str, config: dict[str, Any] | None = None):
    if name == "yahoo":
        return YahooProvider()
    if name == "manual":
        return None
    if name == "command":
        command = str((config or {}).get("providerCommand") or "").strip()
        if not command:
            raise ProviderError(
                "command provider requires providerCommand; run portfolio config "
                "--price-provider command --provider-command /absolute/path"
            )
        return CommandProvider(command)
    raise ProviderError(f"unknown price provider: {name}")
