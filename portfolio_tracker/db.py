from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .paths import database_path


SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    type TEXT NOT NULL DEFAULT 'investment',
    base_currency TEXT NOT NULL,
    color TEXT NOT NULL DEFAULT '#8aadf4',
    icon TEXT NOT NULL DEFAULT '◆',
    broker TEXT NOT NULL DEFAULT '',
    archived INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS instruments (
    symbol TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    currency TEXT NOT NULL,
    asset_type TEXT NOT NULL DEFAULT 'equity',
    quote_symbol TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS transactions (
    id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES accounts(id),
    kind TEXT NOT NULL CHECK(kind IN (
        'buy', 'sell', 'deposit', 'withdrawal', 'dividend', 'fee',
        'transfer_in', 'transfer_out'
    )),
    symbol TEXT REFERENCES instruments(symbol),
    occurred_at TEXT NOT NULL,
    quantity TEXT,
    unit_price TEXT,
    amount TEXT,
    currency TEXT NOT NULL,
    fees TEXT NOT NULL DEFAULT '0',
    notes TEXT NOT NULL DEFAULT '',
    transfer_id TEXT,
    voided_at TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS transactions_account_date
ON transactions(account_id, occurred_at);

CREATE TABLE IF NOT EXISTS prices (
    symbol TEXT PRIMARY KEY REFERENCES instruments(symbol),
    price TEXT NOT NULL,
    previous_close TEXT,
    currency TEXT NOT NULL,
    as_of TEXT NOT NULL,
    provider TEXT NOT NULL DEFAULT 'manual'
);

CREATE TABLE IF NOT EXISTS fx_rates (
    base_currency TEXT NOT NULL,
    quote_currency TEXT NOT NULL,
    rate TEXT NOT NULL,
    as_of TEXT NOT NULL,
    provider TEXT NOT NULL DEFAULT 'manual',
    PRIMARY KEY(base_currency, quote_currency)
);

CREATE TABLE IF NOT EXISTS position_book_values (
    account_id TEXT NOT NULL REFERENCES accounts(id),
    symbol TEXT NOT NULL REFERENCES instruments(symbol),
    book_value TEXT NOT NULL,
    currency TEXT NOT NULL,
    as_of TEXT NOT NULL,
    source TEXT NOT NULL,
    PRIMARY KEY(account_id, symbol)
);

CREATE TABLE IF NOT EXISTS portfolio_history (
    scope_id TEXT NOT NULL,
    recorded_on TEXT NOT NULL,
    value TEXT NOT NULL,
    day_gain TEXT NOT NULL,
    PRIMARY KEY(scope_id, recorded_on)
);

CREATE TABLE IF NOT EXISTS portfolio_history_points (
    scope_id TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    value TEXT NOT NULL,
    day_gain TEXT NOT NULL,
    PRIMARY KEY(scope_id, recorded_at)
);

CREATE INDEX IF NOT EXISTS portfolio_history_points_scope_date
ON portfolio_history_points(scope_id, recorded_at);

CREATE TABLE IF NOT EXISTS market_history (
    symbol TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    interval TEXT NOT NULL,
    price TEXT NOT NULL,
    currency TEXT NOT NULL,
    provider TEXT NOT NULL,
    PRIMARY KEY(symbol, recorded_at, interval)
);

CREATE INDEX IF NOT EXISTS market_history_symbol_date
ON market_history(symbol, recorded_at);

CREATE TABLE IF NOT EXISTS app_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

PRAGMA user_version = 1;
"""


def connect(path: Path | None = None) -> sqlite3.Connection:
    target = path or database_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(target.parent, 0o700)
    conn = sqlite3.connect(target)
    os.chmod(target, 0o600)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA)
    return conn


@contextmanager
def transaction(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = connect(path)
    try:
        with conn:
            yield conn
    finally:
        conn.close()
