from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from portfolio_tracker.providers import CommandProvider, ProviderError, YahooProvider


class YahooProviderTest(unittest.TestCase):
    def setUp(self) -> None:
        self.source = YahooProvider()
        self.requests = []

        def fake_request(symbol, query):
            self.requests.append((symbol, query))
            if "range" in query:
                return {
                    "chart": {"error": None, "result": [{
                        "meta": {
                            "regularMarketPrice": 123.45,
                            "chartPreviousClose": 120,
                            "currency": "EUR" if symbol.endswith(".PA") else "USD",
                            "regularMarketTime": 1786723200,
                        },
                        "timestamp": [1786723200],
                        "indicators": {"quote": [{"close": [123.45]}]},
                    }]}
                }
            return {
                "chart": {"error": None, "result": [{
                    "meta": {"currency": "EUR" if symbol.endswith(".PA") or symbol.endswith("EUR=X") else "USD"},
                    "timestamp": [1786636800, 1786723200],
                    "indicators": {
                        "quote": [{"close": [121.8, 123.4]}],
                        "adjclose": [{"adjclose": [121.5, 123.0]}],
                    },
                }]}
            }

        self.source._request = fake_request

    def test_fetches_quote_with_previous_trading_close(self) -> None:
        quote = self.source.fetch("AIR.PA")
        self.assertEqual(quote.price, Decimal("123.45"))
        self.assertEqual(quote.previous_close, Decimal("120"))
        self.assertEqual(quote.currency, "EUR")
        self.assertEqual(self.requests[0], ("AIR.PA", {"range": "1d", "interval": "1m"}))

    def test_fetches_adjusted_daily_and_intraday_history(self) -> None:
        start = datetime(2026, 8, 13, tzinfo=timezone.utc)
        end = datetime(2026, 8, 15, tzinfo=timezone.utc)
        history = self.source.fetch_history("SPY", start, end, "1d")
        self.assertEqual([item.price for item in history], [Decimal("121.5"), Decimal("123.0")])
        self.assertEqual(self.requests[-1][1]["includeAdjustedClose"], "true")

    def test_fetches_current_and_historical_fx(self) -> None:
        start = datetime(2026, 8, 13, tzinfo=timezone.utc)
        end = datetime(2026, 8, 15, tzinfo=timezone.utc)
        current = self.source.fetch_fx("USD", "EUR")
        history = self.source.fetch_fx_history("USD", "EUR", start, end, "1d")
        self.assertEqual(self.requests[-2][0], "USDEUR=X")
        self.assertEqual(current.price, Decimal("123.45"))
        self.assertEqual(history[0].currency, "EUR")
        self.assertEqual(history[0].symbol, "USDEUR=X")


class CommandProviderTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.command = Path(self.temporary.name) / "provider"
        self.command.write_text(
            """#!/usr/bin/env python3
import json
import sys

operation = sys.argv[1]
if operation == "quote":
    print(json.dumps({"price": "123.45", "previousClose": "120.00", "currency": "USD", "asOf": "2026-08-14T20:00:00Z"}))
elif operation == "fx":
    print(json.dumps({"price": "1.25", "previousClose": None, "currency": sys.argv[3], "asOf": "2026-08-14T20:00:00+00:00"}))
elif operation == "history":
    print(json.dumps({"currency": "USD", "values": [{"price": "119.5", "asOf": "2026-08-13T20:00:00Z"}, {"price": "123.45", "asOf": "2026-08-14T20:00:00Z"}]}))
else:
    raise SystemExit(2)
""",
            encoding="utf-8",
        )
        self.command.chmod(0o700)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_quote_fx_and_history_protocol(self) -> None:
        source = CommandProvider(str(self.command))
        quote = source.fetch("EXAMPLE")
        self.assertEqual(quote.price, Decimal("123.45"))
        self.assertEqual(quote.previous_close, Decimal("120.00"))
        self.assertEqual(quote.currency, "USD")

        fx = source.fetch_fx("USD", "EUR")
        self.assertEqual(fx.symbol, "USD/EUR")
        self.assertEqual(fx.price, Decimal("1.25"))
        self.assertEqual(fx.currency, "EUR")

        history = source.fetch_history(
            "EXAMPLE",
            datetime(2026, 8, 13, tzinfo=timezone.utc),
            datetime(2026, 8, 15, tzinfo=timezone.utc),
            "1d",
        )
        self.assertEqual([item.price for item in history], [Decimal("119.5"), Decimal("123.45")])
        self.assertTrue(all(item.interval == "1d" for item in history))

    def test_rejects_group_writable_command(self) -> None:
        self.command.chmod(0o720)
        with self.assertRaisesRegex(ProviderError, "writable by group or others"):
            CommandProvider(str(self.command))

    def test_rejects_invalid_json(self) -> None:
        self.command.write_text("#!/bin/sh\nprintf 'not json'\n", encoding="utf-8")
        self.command.chmod(0o700)
        with self.assertRaisesRegex(ProviderError, "invalid JSON"):
            CommandProvider(str(self.command)).fetch("EXAMPLE")


if __name__ == "__main__":
    unittest.main()
