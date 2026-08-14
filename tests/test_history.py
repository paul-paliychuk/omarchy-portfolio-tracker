from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from portfolio_tracker.config import ensure_config
from portfolio_tracker.db import connect
from portfolio_tracker.engine import add_account, add_transaction
from portfolio_tracker.history import rebuild_portfolio_history


class PortfolioHistoryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.environment = patch.dict(
            os.environ,
            {
                "PORTFOLIO_TRACKER_HOME": str(self.root / "data"),
                "PORTFOLIO_TRACKER_CONFIG_HOME": str(self.root / "config"),
            },
        )
        self.environment.start()
        ensure_config("EUR")
        self.conn = connect(self.root / "portfolio.sqlite3")
        add_account(self.conn, "growth", "Growth")

    def tearDown(self) -> None:
        self.conn.close()
        self.environment.stop()
        self.temporary.cleanup()

    def add_market_point(self, symbol: str, at: str, interval: str, price: str, currency: str) -> None:
        self.conn.execute(
            """INSERT INTO market_history(symbol, recorded_at, interval, price, currency, provider)
               VALUES (?, ?, ?, ?, ?, 'test')""",
            (symbol, at, interval, price, currency),
        )

    def test_rebuilds_daily_values_from_dated_transactions_and_closes(self) -> None:
        add_transaction(
            self.conn, account_id="growth", kind="deposit", amount="1000", currency="EUR",
            occurred_at="2026-01-01T12:00:00Z",
        )
        add_transaction(
            self.conn, account_id="growth", kind="buy", symbol="ABC", quantity="10",
            unit_price="50", currency="EUR", occurred_at="2026-01-02T15:00:00Z",
        )
        self.add_market_point("ABC", "2026-01-02T14:30:00+00:00", "1d", "50", "EUR")
        self.add_market_point("ABC", "2026-01-03T14:30:00+00:00", "1d", "60", "EUR")

        result = rebuild_portfolio_history(
            self.conn, datetime(2026, 3, 10, tzinfo=timezone.utc)
        )

        self.assertEqual(result["points"], 4)
        values = [
            float(row["value"])
            for row in self.conn.execute(
                "SELECT value FROM portfolio_history_points WHERE scope_id = 'growth' ORDER BY recorded_at"
            )
        ]
        self.assertEqual(values, [1000.0, 1100.0])

    def test_rebuilds_five_minute_values_with_historical_fx(self) -> None:
        add_transaction(
            self.conn, account_id="growth", kind="deposit", amount="100", currency="USD",
            occurred_at="2026-08-01T12:00:00Z",
        )
        add_transaction(
            self.conn, account_id="growth", kind="buy", symbol="ABC", quantity="1",
            unit_price="50", currency="USD", occurred_at="2026-08-01T15:00:00Z",
        )
        self.add_market_point("ABC", "2026-08-13T14:30:00+00:00", "5m", "60", "USD")
        self.add_market_point("ABC", "2026-08-13T14:35:00+00:00", "5m", "61", "USD")
        self.add_market_point("USD/EUR", "2026-08-13T14:30:00+00:00", "5m", "0.9", "EUR")
        self.add_market_point("USD/EUR", "2026-08-13T14:35:00+00:00", "5m", "0.9", "EUR")

        rebuild_portfolio_history(self.conn, datetime(2026, 8, 14, tzinfo=timezone.utc))

        values = [
            float(row["value"])
            for row in self.conn.execute(
                "SELECT value FROM portfolio_history_points WHERE scope_id = 'growth' ORDER BY recorded_at"
            )
        ]
        self.assertEqual(values, [99.0, 99.9])


if __name__ == "__main__":
    unittest.main()
