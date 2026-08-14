from __future__ import annotations

import json
import os
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from portfolio_tracker.config import ensure_config
from portfolio_tracker.db import connect
from portfolio_tracker.engine import (
    add_account,
    add_transaction,
    add_transfer,
    build_snapshot,
    set_fx_rate,
    set_price,
    update_account,
    void_transaction,
    write_snapshot,
)


class PortfolioEngineTest(unittest.TestCase):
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

    def tearDown(self) -> None:
        self.conn.close()
        self.environment.stop()
        self.temporary.cleanup()

    def seed_accounts(self) -> None:
        add_account(self.conn, "growth", "Growth", color="#63d297")
        add_account(self.conn, "income", "Income", color="#8aadf4")

    def test_multi_account_snapshot_and_transfer(self) -> None:
        self.seed_accounts()
        add_transaction(self.conn, account_id="growth", kind="deposit", amount="1000", currency="EUR")
        add_transaction(
            self.conn,
            account_id="growth",
            kind="buy",
            symbol="ABC",
            quantity="10",
            unit_price="50",
            currency="EUR",
        )
        add_transaction(self.conn, account_id="income", kind="deposit", amount="500", currency="EUR")
        add_transaction(
            self.conn,
            account_id="income",
            kind="buy",
            symbol="XYZ",
            quantity="5",
            unit_price="80",
            currency="EUR",
        )
        set_price(self.conn, "ABC", "60", "EUR", "55")
        set_price(self.conn, "XYZ", "70", "EUR", "75")

        snapshot = build_snapshot(self.conn)
        self.assertEqual(snapshot["summary"]["value"], 1550.0)
        self.assertEqual(snapshot["summary"]["totalGain"], 50.0)
        self.assertEqual(snapshot["summary"]["dayGain"], 25.0)
        self.assertEqual([item["id"] for item in snapshot["accounts"]], ["growth", "income"])
        self.assertEqual(len(snapshot["summary"]["history"]), 1)
        self.assertEqual(len(snapshot["summary"]["historyRanges"]["1M"]), 2)
        self.assertEqual(len(snapshot["summary"]["historyRanges"]["ALL"]), 2)

        add_transfer(self.conn, from_account="growth", to_account="income", amount="100", currency="EUR")
        transferred = build_snapshot(self.conn)
        growth, income = transferred["accounts"]
        self.assertEqual(growth["value"], 1000.0)
        self.assertEqual(growth["totalGain"], 100.0)
        self.assertEqual(income["value"], 550.0)
        self.assertEqual(income["totalGain"], -50.0)
        self.assertEqual(transferred["summary"]["totalGain"], 50.0)

    def test_void_preserves_transaction_and_reverses_effect(self) -> None:
        self.seed_accounts()
        transaction = add_transaction(
            self.conn, account_id="growth", kind="deposit", amount="250", currency="EUR"
        )
        self.assertEqual(build_snapshot(self.conn)["accounts"][0]["value"], 250.0)
        result = void_transaction(self.conn, transaction["id"])
        self.assertIsNotNone(result["voided_at"])
        self.assertEqual(build_snapshot(self.conn)["accounts"][0]["value"], 0.0)

    def test_account_metadata_is_customizable_and_archivable(self) -> None:
        self.seed_accounts()
        updated = update_account(
            self.conn,
            "income",
            name="Long-term",
            type="pension",
            color="#c6a0f6",
            broker="Example Broker",
        )
        self.assertEqual(updated["name"], "Long-term")
        self.assertEqual(updated["type"], "pension")
        self.assertEqual(updated["broker"], "Example Broker")
        update_account(self.conn, "income", archived=True)
        self.assertEqual([account["id"] for account in build_snapshot(self.conn)["accounts"]], ["growth"])

    def test_multi_currency_conversion_and_warnings(self) -> None:
        add_account(self.conn, "growth", "Growth")
        add_transaction(self.conn, account_id="growth", kind="deposit", amount="100", currency="USD")
        add_transaction(
            self.conn,
            account_id="growth",
            kind="buy",
            symbol="ABC",
            quantity="1",
            unit_price="100",
            currency="USD",
        )
        set_price(self.conn, "ABC", "110", "USD", "105")
        with self.assertRaisesRegex(ValueError, "missing FX rate for USD/EUR"):
            build_snapshot(self.conn)

        set_fx_rate(self.conn, "USD", "EUR", "1.25")
        converted = build_snapshot(self.conn)
        self.assertEqual(converted["summary"]["value"], 137.5)
        self.assertEqual(converted["summary"]["totalGain"], 12.5)
        self.assertEqual(converted["summary"]["dayGain"], 6.25)
        self.assertEqual(converted["warnings"]["missingFx"], [])

    def test_atomic_snapshot_is_private_json(self) -> None:
        self.seed_accounts()
        snapshot = build_snapshot(self.conn)
        target = self.root / "data" / "custom-snapshot.json"
        write_snapshot(snapshot, target)
        loaded = json.loads(target.read_text())
        self.assertEqual(loaded["schemaVersion"], 1)
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)

    def test_oversell_is_rejected_during_valuation(self) -> None:
        add_account(self.conn, "growth", "Growth")
        add_transaction(
            self.conn,
            account_id="growth",
            kind="sell",
            symbol="ABC",
            quantity="1",
            unit_price="10",
            currency="EUR",
        )
        with self.assertRaisesRegex(ValueError, "exceeds held quantity"):
            build_snapshot(self.conn)


if __name__ == "__main__":
    unittest.main()
