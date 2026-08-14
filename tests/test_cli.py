from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


PROJECT = Path(__file__).resolve().parents[1]
CLI = PROJECT / "bin" / "portfolio"


class PortfolioCliTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        root = Path(self.temporary.name)
        self.environment = {
            **os.environ,
            "PORTFOLIO_TRACKER_HOME": str(root / "data"),
            "PORTFOLIO_TRACKER_CONFIG_HOME": str(root / "config"),
        }

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def run_cli(self, *arguments: str) -> dict:
        result = subprocess.run(
            [str(CLI), *arguments],
            cwd=PROJECT,
            env=self.environment,
            check=True,
            text=True,
            capture_output=True,
        )
        return json.loads(result.stdout)

    def test_end_to_end_commands(self) -> None:
        initialized = self.run_cli("init", "--base-currency", "EUR")
        self.assertEqual(initialized["config"]["priceProvider"], "yahoo")
        account = self.run_cli("account", "add", "growth", "--name", "Growth")
        self.assertEqual(account["id"], "growth")
        self.run_cli(
            "transaction", "add", "--account", "growth", "--kind", "deposit",
            "--amount", "1000", "--currency", "EUR",
        )
        self.run_cli(
            "transaction", "add", "--account", "growth", "--kind", "buy",
            "--symbol", "ABC", "--quantity", "20", "--unit-price", "40", "--currency", "EUR",
        )
        self.run_cli(
            "price", "set", "ABC", "--price", "42", "--previous-close", "41", "--currency", "EUR",
        )
        summary = self.run_cli("summary", "--account", "all")
        self.assertEqual(summary["value"], 1040.0)
        self.assertEqual(summary["totalGain"], 40.0)
        self.assertEqual(summary["dayGain"], 20.0)

    def test_configures_an_absolute_command_provider(self) -> None:
        self.run_cli("init", "--base-currency", "USD")
        configured = self.run_cli(
            "config",
            "--price-provider",
            "command",
            "--provider-command",
            "/tmp/example-portfolio-provider",
        )
        self.assertEqual(configured["priceProvider"], "command")
        self.assertEqual(configured["providerCommand"], "/tmp/example-portfolio-provider")

    def test_rejects_relative_command_provider_path(self) -> None:
        self.run_cli("init", "--base-currency", "USD")
        result = subprocess.run(
            [
                str(CLI),
                "config",
                "--price-provider",
                "command",
                "--provider-command",
                "relative/provider",
            ],
            cwd=PROJECT,
            env=self.environment,
            check=False,
            text=True,
            capture_output=True,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("absolute path", result.stderr)

if __name__ == "__main__":
    unittest.main()
