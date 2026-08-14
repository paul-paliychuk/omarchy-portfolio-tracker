from __future__ import annotations

import sqlite3
from bisect import bisect_right
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Any

from .config import load_config
from .providers import HistoricalQuote, ProviderError, provider


ZERO = Decimal("0")


def _moment(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.astimezone(timezone.utc)


def _store_quotes(conn: sqlite3.Connection, symbol: str, quotes: list[HistoricalQuote]) -> int:
    conn.executemany(
        """INSERT INTO market_history(symbol, recorded_at, interval, price, currency, provider)
           VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT(symbol, recorded_at, interval) DO UPDATE SET
             price = excluded.price, currency = excluded.currency, provider = excluded.provider""",
        [
            (symbol, quote.as_of, quote.interval, str(quote.price), quote.currency, quote.provider)
            for quote in quotes
        ],
    )
    return len(quotes)


def _fetch_job(
    source: Any,
    storage_symbol: str,
    quote_symbol: str,
    expected_currency: str,
    start: datetime,
    end: datetime,
    interval: str,
):
    quotes = source.fetch_history(quote_symbol, start, end, interval)
    mismatches = sorted({quote.currency for quote in quotes if quote.currency != expected_currency})
    if mismatches:
        raise ProviderError(
            f"{storage_symbol}: provider returned {', '.join(mismatches)}, expected {expected_currency}; "
            "check the quote symbol or instrument currency"
        )
    return storage_symbol, quotes


def _fetch_fx_job(
    source: Any,
    base: str,
    quote: str,
    start: datetime,
    end: datetime,
    interval: str,
):
    quotes = source.fetch_fx_history(base, quote, start, end, interval)
    mismatches = sorted({item.currency for item in quotes if item.currency != quote})
    if mismatches:
        raise ProviderError(
            f"{base}/{quote}: provider returned {', '.join(mismatches)}, expected {quote}"
        )
    return f"{base}/{quote}", quotes


def fetch_market_history(
    conn: sqlite3.Connection,
    provider_name: str | None = None,
    now_at: datetime | None = None,
) -> dict[str, Any]:
    config = load_config()
    selected = provider_name or str(config["priceProvider"])
    source = provider(selected, config)
    if source is None or not hasattr(source, "fetch_history"):
        raise ProviderError(f"provider {selected} does not support historical prices")
    current = (now_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    first = conn.execute(
        """SELECT MIN(occurred_at) FROM transactions
           WHERE voided_at IS NULL AND kind IN ('deposit', 'transfer_in')"""
    ).fetchone()[0]
    if first is None:
        return {"provider": selected, "updated": [], "points": 0, "errors": []}
    earliest = _moment(first) - timedelta(days=7)
    intraday_start = max(earliest, current - timedelta(days=31))
    instruments = [dict(row) for row in conn.execute("SELECT * FROM instruments ORDER BY symbol")]
    report_currency = str(config["baseCurrency"]).upper()
    currencies = sorted({str(item["currency"]).upper() for item in instruments} - {report_currency})
    jobs: list[tuple[str, str, str, datetime, datetime, str]] = []
    fx_jobs: list[tuple[str, str, datetime, datetime, str]] = []
    for item in instruments:
        jobs.append((item["symbol"], item["quote_symbol"], item["currency"], earliest, current + timedelta(days=1), "1d"))
        jobs.append((item["symbol"], item["quote_symbol"], item["currency"], intraday_start, current + timedelta(minutes=10), "5m"))
    for currency in currencies:
        fx_jobs.append((currency, report_currency, earliest, current + timedelta(days=1), "1d"))
        fx_jobs.append((currency, report_currency, intraday_start, current + timedelta(minutes=10), "5m"))

    fetched: list[tuple[str, list[HistoricalQuote]]] = []
    errors: list[str] = []
    with ThreadPoolExecutor(max_workers=6) as executor:
        futures = {
            executor.submit(_fetch_job, source, storage, quote, expected, start, end, interval): (storage, interval)
            for storage, quote, expected, start, end, interval in jobs
        }
        futures.update(
            {
                executor.submit(_fetch_fx_job, source, base, quote, start, end, interval): (
                    f"{base}/{quote}",
                    interval,
                )
                for base, quote, start, end, interval in fx_jobs
            }
        )
        for future in as_completed(futures):
            storage, interval = futures[future]
            try:
                fetched.append(future.result())
            except ProviderError as exc:
                errors.append(f"{storage} {interval}: {exc}")
    total = 0
    updated: list[str] = []
    for symbol, quotes in fetched:
        total += _store_quotes(conn, symbol, quotes)
        updated.append(f"{symbol}:{quotes[0].interval}" if quotes else symbol)
    return {"provider": selected, "updated": sorted(updated), "points": total, "errors": sorted(errors)}


def _series_lookup(rows: list[sqlite3.Row]) -> dict[str, tuple[list[datetime], list[Decimal]]]:
    grouped: defaultdict[str, list[tuple[datetime, Decimal]]] = defaultdict(list)
    for row in rows:
        grouped[row["symbol"]].append((_moment(row["recorded_at"]), Decimal(row["price"])))
    result: dict[str, tuple[list[datetime], list[Decimal]]] = {}
    for symbol, values in grouped.items():
        values.sort(key=lambda item: item[0])
        result[symbol] = ([item[0] for item in values], [item[1] for item in values])
    return result


def _price_at(series: dict[str, tuple[list[datetime], list[Decimal]]], symbol: str, at: datetime) -> Decimal | None:
    values = series.get(symbol)
    if not values:
        return None
    moments, prices = values
    index = bisect_right(moments, at) - 1
    return prices[index] if index >= 0 else None


def _account_value_at(
    transactions: list[dict[str, Any]],
    currencies: dict[str, str],
    series: dict[str, tuple[list[datetime], list[Decimal]]],
    report_currency: str,
    at: datetime,
) -> Decimal | None:
    cash: defaultdict[str, Decimal] = defaultdict(lambda: ZERO)
    quantities: defaultdict[str, Decimal] = defaultdict(lambda: ZERO)
    fallback_prices: dict[str, Decimal] = {}
    active = False
    for row in transactions:
        if row["moment"] > at:
            break
        kind = row["kind"]
        currency = row["currency"]
        amount = Decimal(row["amount"]) if row["amount"] is not None else ZERO
        fees = Decimal(row["fees"] or "0")
        if kind in {"deposit", "transfer_in"}:
            cash[currency] += amount
            active = True
        elif kind in {"withdrawal", "transfer_out"}:
            cash[currency] -= amount
        elif kind == "dividend":
            cash[currency] += amount
        elif kind == "fee":
            cash[currency] -= amount
        elif kind in {"buy", "sell"}:
            symbol = row["symbol"]
            quantity = Decimal(row["quantity"])
            unit_price = Decimal(row["unit_price"])
            fallback_prices[symbol] = unit_price
            if kind == "buy":
                quantities[symbol] += quantity
                cash[currency] -= quantity * unit_price + fees
                active = True
            else:
                quantities[symbol] -= quantity
                cash[currency] += quantity * unit_price - fees
    if not active:
        return None

    def convert(value: Decimal, currency: str) -> Decimal:
        if currency == report_currency:
            return value
        rate = _price_at(series, f"{currency}/{report_currency}", at)
        if rate is None:
            raise ValueError(f"missing historical FX rate for {currency}/{report_currency}")
        return value * rate

    total = sum((convert(amount, currency) for currency, amount in cash.items()), ZERO)
    for symbol, quantity in quantities.items():
        if quantity == ZERO:
            continue
        price = _price_at(series, symbol, at) or fallback_prices.get(symbol)
        if price is not None:
            total += convert(quantity * price, currencies[symbol])
    return total


def rebuild_portfolio_history(conn: sqlite3.Connection, now_at: datetime | None = None) -> dict[str, Any]:
    current = (now_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    rows = conn.execute("SELECT * FROM market_history ORDER BY recorded_at").fetchall()
    if not rows:
        return {"points": 0, "start": None, "end": None}
    daily_series = _series_lookup([row for row in rows if row["interval"] == "1d"])
    intraday_series = _series_lookup([row for row in rows if row["interval"] == "5m"])
    security_symbols = {row["symbol"] for row in conn.execute("SELECT symbol FROM instruments")}
    daily_dates = sorted(
        {
            _moment(row["recorded_at"]).date()
            for row in rows
            if row["interval"] == "1d" and row["symbol"] in security_symbols
        }
    )
    intraday_cutoff = current - timedelta(days=31)
    timeline = [
        datetime.combine(day, time(23, 59), tzinfo=timezone.utc)
        for day in daily_dates
        if datetime.combine(day, time(23, 59), tzinfo=timezone.utc) < intraday_cutoff
    ]
    timeline.extend(
        sorted(
            {
                _moment(row["recorded_at"])
                for row in rows
                if row["interval"] == "5m"
                and row["symbol"] in security_symbols
                and _moment(row["recorded_at"]) >= intraday_cutoff
            }
        )
    )
    timeline = sorted(set(moment for moment in timeline if moment <= current))
    if not timeline:
        return {"points": 0, "start": None, "end": None}

    currencies = {row["symbol"]: row["currency"] for row in conn.execute("SELECT symbol, currency FROM instruments")}
    report_currency = str(load_config()["baseCurrency"]).upper()
    accounts = [dict(row) for row in conn.execute("SELECT * FROM accounts WHERE archived = 0 ORDER BY id")]
    account_transactions: dict[str, list[dict[str, Any]]] = {}
    account_starts: dict[str, datetime | None] = {}
    for account in accounts:
        transactions = [
            {**dict(row), "moment": _moment(row["occurred_at"])}
            for row in conn.execute(
                """SELECT * FROM transactions WHERE account_id = ? AND voided_at IS NULL
                   ORDER BY occurred_at, created_at, id""",
                (account["id"],),
            )
        ]
        transactions.sort(key=lambda item: (item["moment"], item["created_at"], item["id"]))
        account_transactions[account["id"]] = transactions
        funded = [item["moment"] for item in transactions if item["kind"] in {"deposit", "transfer_in"}]
        active = [item["moment"] for item in transactions if item["kind"] == "buy"]
        account_starts[account["id"]] = min(funded or active) if funded or active else None

    first_point = timeline[0].isoformat()
    conn.execute("DELETE FROM portfolio_history_points WHERE recorded_at >= ?", (first_point,))
    inserted = 0
    first_valued: datetime | None = None
    last_valued: datetime | None = None
    for moment in timeline:
        selected_series = intraday_series if moment >= intraday_cutoff else daily_series
        combined = ZERO
        combined_active = False
        combined_complete = True
        for account in accounts:
            account_start = account_starts[account["id"]]
            if account_start is None or moment < account_start:
                continue
            try:
                value = _account_value_at(
                    account_transactions[account["id"]], currencies, selected_series, report_currency, moment
                )
            except ValueError:
                combined_complete = False
                continue
            if value is None:
                continue
            combined += value
            combined_active = True
            conn.execute(
                """INSERT OR REPLACE INTO portfolio_history_points(scope_id, recorded_at, value, day_gain)
                   VALUES (?, ?, ?, '0')""",
                (account["id"], moment.isoformat(), str(value)),
            )
            inserted += 1
        if combined_active and combined_complete:
            first_valued = first_valued or moment
            last_valued = moment
            conn.execute(
                """INSERT OR REPLACE INTO portfolio_history_points(scope_id, recorded_at, value, day_gain)
                   VALUES ('all', ?, ?, '0')""",
                (moment.isoformat(), str(combined)),
            )
            inserted += 1
    return {
        "points": inserted,
        "start": first_valued.isoformat() if first_valued else None,
        "end": last_valued.isoformat() if last_valued else None,
    }


def history_backfill_stale(conn: sqlite3.Connection, now_at: datetime | None = None) -> bool:
    current = (now_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    row = conn.execute("SELECT value FROM app_metadata WHERE key = 'history_backfill_at'").fetchone()
    if row is None:
        return True
    try:
        return current - _moment(row["value"]) >= timedelta(hours=6)
    except ValueError:
        return True


def backfill_history(
    conn: sqlite3.Connection,
    provider_name: str | None = None,
    now_at: datetime | None = None,
) -> dict[str, Any]:
    current = (now_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    market = fetch_market_history(conn, provider_name, current)
    valuation = rebuild_portfolio_history(conn, current)
    conn.execute(
        """INSERT INTO app_metadata(key, value) VALUES ('history_backfill_at', ?)
           ON CONFLICT(key) DO UPDATE SET value = excluded.value""",
        (current.isoformat(),),
    )
    return {"market": market, "valuation": valuation}
