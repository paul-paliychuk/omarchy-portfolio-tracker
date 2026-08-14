from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable

from .config import load_config, normalize_currency
from .db import connect
from .paths import snapshot_path
from .providers import ProviderError, provider


ZERO = Decimal("0")


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def decimal(value: Any, field: str = "value") -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a number") from exc
    if not result.is_finite():
        raise ValueError(f"{field} must be finite")
    return result


def number(value: Decimal, places: str = "0.01") -> float:
    return float(value.quantize(Decimal(places)))


def normalize_symbol(symbol: str) -> str:
    cleaned = symbol.strip().upper()
    if not cleaned or any(char.isspace() for char in cleaned):
        raise ValueError("symbol must be non-empty and contain no spaces")
    return cleaned


def add_account(
    conn: sqlite3.Connection,
    account_id: str,
    name: str,
    account_type: str = "investment",
    base_currency: str | None = None,
    color: str = "#8aadf4",
    icon: str = "◆",
    broker: str = "",
) -> dict[str, Any]:
    account_id = account_id.strip().lower()
    if not account_id or not all(c.isalnum() or c in "-_" for c in account_id):
        raise ValueError("account id may contain letters, numbers, hyphens, and underscores")
    if base_currency is None:
        base_currency = str(load_config()["baseCurrency"])
    base_currency = normalize_currency(base_currency)
    created_at = now()
    conn.execute(
        """INSERT INTO accounts(id, name, type, base_currency, color, icon, broker, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (account_id, name.strip(), account_type.strip(), base_currency, color, icon, broker, created_at),
    )
    return dict(conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone())


def list_accounts(conn: sqlite3.Connection, include_archived: bool = False) -> list[dict[str, Any]]:
    query = "SELECT * FROM accounts"
    if not include_archived:
        query += " WHERE archived = 0"
    query += " ORDER BY created_at, id"
    return [dict(row) for row in conn.execute(query)]


def update_account(conn: sqlite3.Connection, account_id: str, **changes: Any) -> dict[str, Any]:
    if conn.execute("SELECT 1 FROM accounts WHERE id = ?", (account_id,)).fetchone() is None:
        raise ValueError(f"unknown account: {account_id}")
    allowed = {"name", "type", "base_currency", "color", "icon", "broker", "archived"}
    updates = {key: value for key, value in changes.items() if key in allowed and value is not None}
    if not updates:
        raise ValueError("provide at least one account field to update")
    if "base_currency" in updates:
        updates["base_currency"] = normalize_currency(str(updates["base_currency"]))
    if "archived" in updates:
        updates["archived"] = 1 if bool(updates["archived"]) else 0
    assignments = ", ".join(f"{key} = ?" for key in updates)
    conn.execute(
        f"UPDATE accounts SET {assignments} WHERE id = ?",  # keys are allow-listed above
        [*updates.values(), account_id],
    )
    return dict(conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone())


def add_instrument(
    conn: sqlite3.Connection,
    symbol: str,
    currency: str,
    name: str | None = None,
    asset_type: str = "equity",
    quote_symbol: str | None = None,
) -> dict[str, Any]:
    symbol = normalize_symbol(symbol)
    conn.execute(
        """INSERT INTO instruments(symbol, name, currency, asset_type, quote_symbol)
           VALUES (?, ?, ?, ?, ?)
           ON CONFLICT(symbol) DO UPDATE SET
             name = excluded.name,
             currency = excluded.currency,
             asset_type = excluded.asset_type,
             quote_symbol = excluded.quote_symbol""",
        (symbol, (name or symbol).strip(), currency.upper(), asset_type, normalize_symbol(quote_symbol or symbol)),
    )
    return dict(conn.execute("SELECT * FROM instruments WHERE symbol = ?", (symbol,)).fetchone())


def add_transaction(
    conn: sqlite3.Connection,
    *,
    account_id: str,
    kind: str,
    currency: str,
    symbol: str | None = None,
    quantity: Any = None,
    unit_price: Any = None,
    amount: Any = None,
    fees: Any = "0",
    occurred_at: str | None = None,
    notes: str = "",
    transfer_id: str | None = None,
    transaction_id: str | None = None,
) -> dict[str, Any]:
    allowed = {"buy", "sell", "deposit", "withdrawal", "dividend", "fee", "transfer_in", "transfer_out"}
    if kind not in allowed:
        raise ValueError(f"kind must be one of: {', '.join(sorted(allowed))}")
    if conn.execute("SELECT 1 FROM accounts WHERE id = ?", (account_id,)).fetchone() is None:
        raise ValueError(f"unknown account: {account_id}")

    normalized_symbol = normalize_symbol(symbol) if symbol else None
    currency = currency.upper()
    qty = decimal(quantity, "quantity") if quantity is not None else None
    price = decimal(unit_price, "unit price") if unit_price is not None else None
    cash_amount = decimal(amount, "amount") if amount is not None else None
    transaction_fees = decimal(fees, "fees")

    if kind in {"buy", "sell"}:
        if normalized_symbol is None or qty is None or price is None:
            raise ValueError(f"{kind} requires symbol, quantity, and unit price")
        if qty <= ZERO or price < ZERO:
            raise ValueError("quantity must be positive and unit price cannot be negative")
        if conn.execute("SELECT 1 FROM instruments WHERE symbol = ?", (normalized_symbol,)).fetchone() is None:
            add_instrument(conn, normalized_symbol, currency)
    elif kind in {"deposit", "withdrawal", "dividend", "fee", "transfer_in", "transfer_out"}:
        if cash_amount is None or cash_amount <= ZERO:
            raise ValueError(f"{kind} requires a positive amount")
    if transaction_fees < ZERO:
        raise ValueError("fees cannot be negative")

    identifier = transaction_id or str(uuid.uuid4())
    timestamp = occurred_at or now()
    conn.execute(
        """INSERT INTO transactions(
             id, account_id, kind, symbol, occurred_at, quantity, unit_price,
             amount, currency, fees, notes, transfer_id, created_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            identifier,
            account_id,
            kind,
            normalized_symbol,
            timestamp,
            str(qty) if qty is not None else None,
            str(price) if price is not None else None,
            str(cash_amount) if cash_amount is not None else None,
            currency,
            str(transaction_fees),
            notes,
            transfer_id,
            now(),
        ),
    )
    return dict(conn.execute("SELECT * FROM transactions WHERE id = ?", (identifier,)).fetchone())


def add_transfer(
    conn: sqlite3.Connection,
    *,
    from_account: str,
    to_account: str,
    amount: Any,
    currency: str,
    occurred_at: str | None = None,
    notes: str = "",
) -> list[dict[str, Any]]:
    if from_account == to_account:
        raise ValueError("transfer accounts must be different")
    transfer_id = str(uuid.uuid4())
    return [
        add_transaction(
            conn,
            account_id=from_account,
            kind="transfer_out",
            amount=amount,
            currency=currency,
            occurred_at=occurred_at,
            notes=notes,
            transfer_id=transfer_id,
        ),
        add_transaction(
            conn,
            account_id=to_account,
            kind="transfer_in",
            amount=amount,
            currency=currency,
            occurred_at=occurred_at,
            notes=notes,
            transfer_id=transfer_id,
        ),
    ]


def void_transaction(conn: sqlite3.Connection, transaction_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM transactions WHERE id = ?", (transaction_id,)).fetchone()
    if row is None:
        raise ValueError(f"unknown transaction: {transaction_id}")
    if row["voided_at"]:
        raise ValueError(f"transaction is already voided: {transaction_id}")
    conn.execute("UPDATE transactions SET voided_at = ? WHERE id = ?", (now(), transaction_id))
    return dict(conn.execute("SELECT * FROM transactions WHERE id = ?", (transaction_id,)).fetchone())


def set_price(
    conn: sqlite3.Connection,
    symbol: str,
    price: Any,
    currency: str,
    previous_close: Any = None,
    as_of: str | None = None,
    provider_name: str = "manual",
) -> dict[str, Any]:
    symbol = normalize_symbol(symbol)
    value = decimal(price, "price")
    previous = decimal(previous_close, "previous close") if previous_close is not None else None
    if value < ZERO or (previous is not None and previous < ZERO):
        raise ValueError("prices cannot be negative")
    if conn.execute("SELECT 1 FROM instruments WHERE symbol = ?", (symbol,)).fetchone() is None:
        add_instrument(conn, symbol, currency)
    conn.execute(
        """INSERT INTO prices(symbol, price, previous_close, currency, as_of, provider)
           VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT(symbol) DO UPDATE SET
             price = excluded.price,
             previous_close = excluded.previous_close,
             currency = excluded.currency,
             as_of = excluded.as_of,
             provider = excluded.provider""",
        (symbol, str(value), str(previous) if previous is not None else None, currency.upper(), as_of or now(), provider_name),
    )
    return dict(conn.execute("SELECT * FROM prices WHERE symbol = ?", (symbol,)).fetchone())


def set_fx_rate(
    conn: sqlite3.Connection,
    base: str,
    quote: str,
    rate: Any,
    as_of: str | None = None,
    provider_name: str = "manual",
) -> dict[str, Any]:
    value = decimal(rate, "rate")
    if value <= ZERO:
        raise ValueError("FX rate must be positive")
    base, quote = base.upper(), quote.upper()
    conn.execute(
        """INSERT INTO fx_rates(base_currency, quote_currency, rate, as_of, provider)
           VALUES (?, ?, ?, ?, ?)
           ON CONFLICT(base_currency, quote_currency) DO UPDATE SET
             rate = excluded.rate, as_of = excluded.as_of, provider = excluded.provider""",
        (base, quote, str(value), as_of or now(), provider_name),
    )
    return dict(
        conn.execute(
            "SELECT * FROM fx_rates WHERE base_currency = ? AND quote_currency = ?", (base, quote)
        ).fetchone()
    )


def refresh_prices(conn: sqlite3.Connection, provider_name: str | None = None) -> dict[str, Any]:
    config = load_config()
    selected = provider_name or str(config["priceProvider"])
    source = provider(selected, config)
    if source is None:
        return {"provider": "manual", "updated": [], "errors": []}

    updated: list[str] = []
    errors: list[str] = []
    instruments = list(conn.execute("SELECT * FROM instruments ORDER BY symbol"))
    batched_quotes: dict[str, Any] | None = None
    if hasattr(source, "fetch_many"):
        try:
            batched_quotes = source.fetch_many([str(item["quote_symbol"]) for item in instruments])
        except ProviderError as exc:
            errors.append(str(exc))
            batched_quotes = {}
    for instrument in instruments:
        try:
            quote_symbol = str(instrument["quote_symbol"])
            if batched_quotes is None:
                quote = source.fetch(quote_symbol)
            else:
                quote = batched_quotes.get(quote_symbol.upper())
                if quote is None:
                    raise ProviderError(f"{instrument['symbol']}: provider returned no quote for {quote_symbol}")
            expected_currency = str(instrument["currency"]).upper()
            if quote.currency != expected_currency:
                raise ProviderError(
                    f"{instrument['symbol']}: provider returned {quote.currency}, expected {expected_currency}; "
                    "check the quote symbol or instrument currency"
                )
            set_price(
                conn,
                instrument["symbol"],
                quote.price,
                instrument["currency"],
                quote.previous_close,
                quote.as_of,
                source.name,
            )
            updated.append(instrument["symbol"])
        except ProviderError as exc:
            errors.append(str(exc))

    reporting_currency = str(config["baseCurrency"]).upper()
    currencies = {str(row["currency"]).upper() for row in instruments}
    currencies.update(str(row["currency"]).upper() for row in conn.execute("SELECT DISTINCT currency FROM transactions"))
    for currency in sorted(currencies - {reporting_currency}):
        try:
            quote = source.fetch_fx(currency, reporting_currency)
            set_fx_rate(conn, currency, reporting_currency, quote.price, quote.as_of, source.name)
            updated.append(f"{currency}/{reporting_currency}")
        except ProviderError as exc:
            errors.append(str(exc))
    return {"provider": selected, "updated": updated, "errors": errors}


def _fx_converter(conn: sqlite3.Connection, target: str):
    rates = {
        (row["base_currency"], row["quote_currency"]): Decimal(row["rate"])
        for row in conn.execute("SELECT * FROM fx_rates")
    }
    missing: set[str] = set()

    def convert(value: Decimal, source: str) -> Decimal:
        source = source.upper()
        if source == target:
            return value
        direct = rates.get((source, target))
        if direct is not None:
            return value * direct
        reverse = rates.get((target, source))
        if reverse is not None and reverse != ZERO:
            return value / reverse
        missing.add(f"{source}/{target}")
        raise ValueError(
            f"missing FX rate for {source}/{target}; refresh market data or set it with "
            f"portfolio fx set {source} {target} RATE"
        )

    return convert, missing


def _account_snapshot(
    conn: sqlite3.Connection,
    account: sqlite3.Row,
    report_currency: str,
    convert,
    history: list[dict[str, Any]],
) -> dict[str, Any]:
    cash: defaultdict[str, Decimal] = defaultdict(lambda: ZERO)
    contributed: defaultdict[str, Decimal] = defaultdict(lambda: ZERO)
    positions: dict[str, dict[str, Any]] = {}

    rows = conn.execute(
        """SELECT t.*, i.name AS instrument_name, i.asset_type
           FROM transactions t
           LEFT JOIN instruments i ON i.symbol = t.symbol
           WHERE t.account_id = ? AND t.voided_at IS NULL
           ORDER BY t.occurred_at, t.created_at, t.id""",
        (account["id"],),
    )
    for row in rows:
        kind = row["kind"]
        currency = row["currency"]
        amount = Decimal(row["amount"]) if row["amount"] is not None else ZERO
        fees = Decimal(row["fees"] or "0")
        if kind in {"deposit", "transfer_in"}:
            cash[currency] += amount
            contributed[currency] += amount
        elif kind in {"withdrawal", "transfer_out"}:
            cash[currency] -= amount
            contributed[currency] -= amount
        elif kind == "dividend":
            cash[currency] += amount
        elif kind == "fee":
            cash[currency] -= amount
        elif kind in {"buy", "sell"}:
            symbol = row["symbol"]
            position = positions.setdefault(
                symbol,
                {
                    "symbol": symbol,
                    "name": row["instrument_name"] or symbol,
                    "assetType": row["asset_type"] or "equity",
                    "currency": currency,
                    "quantity": ZERO,
                    "cost": ZERO,
                    "realizedGain": ZERO,
                },
            )
            quantity = Decimal(row["quantity"])
            unit_price = Decimal(row["unit_price"])
            if kind == "buy":
                position["quantity"] += quantity
                position["cost"] += quantity * unit_price + fees
                cash[currency] -= quantity * unit_price + fees
            else:
                held = position["quantity"]
                if quantity > held:
                    raise ValueError(f"{account['id']}: sale of {quantity} {symbol} exceeds held quantity {held}")
                average_cost = position["cost"] / held if held else ZERO
                removed_cost = average_cost * quantity
                proceeds = quantity * unit_price - fees
                position["quantity"] -= quantity
                position["cost"] -= removed_cost
                position["realizedGain"] += proceeds - removed_cost
                cash[currency] += proceeds

    price_rows = {row["symbol"]: row for row in conn.execute("SELECT * FROM prices")}
    book_value_rows = {
        row["symbol"]: row
        for row in conn.execute("SELECT * FROM position_book_values WHERE account_id = ?", (account["id"],))
    }
    latest_transactions = {
        row["symbol"]: row["latest"]
        for row in conn.execute(
            """SELECT symbol, MAX(occurred_at) AS latest FROM transactions
               WHERE account_id = ? AND voided_at IS NULL AND symbol IS NOT NULL GROUP BY symbol""",
            (account["id"],),
        )
    }
    rendered_positions: list[dict[str, Any]] = []
    position_value = ZERO
    position_cost = ZERO
    day_gain = ZERO
    missing_prices: list[str] = []
    for symbol, position in positions.items():
        if position["quantity"] == ZERO:
            continue
        quote = price_rows.get(symbol)
        if quote:
            price = Decimal(quote["price"])
            previous = Decimal(quote["previous_close"]) if quote["previous_close"] else price
            price_as_of = quote["as_of"]
        else:
            price = position["cost"] / position["quantity"] if position["quantity"] else ZERO
            previous = price
            price_as_of = None
            missing_prices.append(symbol)
        market_native = position["quantity"] * price
        cost_native = position["cost"]
        day_native = position["quantity"] * (price - previous)
        market = convert(market_native, position["currency"])
        cost = convert(cost_native, position["currency"])
        book_value = book_value_rows.get(symbol)
        if book_value and book_value["currency"] == report_currency:
            latest = latest_transactions.get(symbol)
            try:
                latest_at = datetime.fromisoformat(latest.replace("Z", "+00:00")) if latest else None
                override_at = datetime.fromisoformat(book_value["as_of"].replace("Z", "+00:00"))
                if latest_at is None or latest_at <= override_at:
                    cost = Decimal(book_value["book_value"])
            except ValueError:
                pass
        gain = market - cost
        daily = convert(day_native, position["currency"])
        position_value += market
        position_cost += cost
        day_gain += daily
        rendered_positions.append(
            {
                "symbol": symbol,
                "name": position["name"],
                "assetType": position["assetType"],
                "currency": position["currency"],
                "quantity": number(position["quantity"], "0.000001"),
                "price": number(price, "0.0001"),
                "previousClose": number(previous, "0.0001"),
                "marketValue": number(market),
                "costBasis": number(cost),
                "gain": number(gain),
                "gainPct": number(gain / cost * 100) if cost else 0.0,
                "dayGain": number(daily),
                "dayGainPct": number((price - previous) / previous * 100) if previous else 0.0,
                "priceAsOf": price_as_of,
                "stale": quote is None,
            }
        )

    cash_value = sum((convert(amount, currency) for currency, amount in cash.items()), ZERO)
    net_contributions = sum((convert(amount, currency) for currency, amount in contributed.items()), ZERO)
    total_value = position_value + cash_value
    total_gain = total_value - net_contributions
    previous_value = total_value - day_gain
    for item in rendered_positions:
        item["weightPct"] = number(Decimal(str(item["marketValue"])) / total_value * 100) if total_value else 0.0
    rendered_positions.sort(key=lambda item: item["marketValue"], reverse=True)

    return {
        "id": account["id"],
        "name": account["name"],
        "type": account["type"],
        "baseCurrency": account["base_currency"],
        "reportCurrency": report_currency,
        "color": account["color"],
        "icon": account["icon"],
        "broker": account["broker"],
        "value": number(total_value),
        "positionsValue": number(position_value),
        "cashValue": number(cash_value),
        "netContributions": number(net_contributions),
        "costBasis": number(position_cost),
        "totalGain": number(total_gain),
        "totalGainPct": number(total_gain / net_contributions * 100) if net_contributions else 0.0,
        "dayGain": number(day_gain),
        "dayGainPct": number(day_gain / previous_value * 100) if previous_value else 0.0,
        "cash": [{"currency": key, "amount": number(value)} for key, value in sorted(cash.items())],
        "positions": rendered_positions,
        "missingPrices": sorted(missing_prices),
        "history": history,
    }


def _history(conn: sqlite3.Connection, scope_id: str, limit: int = 30) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT recorded_on, value, day_gain FROM portfolio_history
           WHERE scope_id = ? ORDER BY recorded_on DESC LIMIT ?""",
        (scope_id, limit),
    ).fetchall()
    return [
        {"date": row["recorded_on"], "value": number(Decimal(row["value"])), "dayGain": number(Decimal(row["day_gain"]))}
        for row in reversed(rows)
    ]


def _history_ranges(conn: sqlite3.Connection, scope_id: str, generated_at: str) -> dict[str, list[dict[str, Any]]]:
    current = datetime.fromisoformat(generated_at.replace("Z", "+00:00"))
    rows = conn.execute(
        """SELECT recorded_at, value, day_gain FROM portfolio_history_points
           WHERE scope_id = ? ORDER BY recorded_at""",
        (scope_id,),
    ).fetchall()
    points = [
        {
            "at": datetime.fromisoformat(row["recorded_at"].replace("Z", "+00:00")),
            "value": number(Decimal(row["value"])),
            "dayGain": number(Decimal(row["day_gain"])),
        }
        for row in rows
    ]
    definitions = {
        "1D": (timedelta(days=1), 300),
        "1W": (timedelta(days=7), 3600),
        "1M": (timedelta(days=31), 21600),
        "3M": (timedelta(days=93), 86400),
        "1Y": (timedelta(days=366), 259200),
        "ALL": (None, 604800),
    }
    result: dict[str, list[dict[str, Any]]] = {}
    for label, (window, bucket_seconds) in definitions.items():
        cutoff = current - window if window is not None else None
        selected = [point for point in points if cutoff is None or point["at"] >= cutoff]
        if cutoff is not None:
            before = [point for point in points if point["at"] < cutoff]
            if before:
                selected.insert(0, before[-1])
        if len(selected) <= 2:
            sampled = selected
        else:
            buckets: dict[int, dict[str, Any]] = {}
            for point in selected:
                bucket = int(point["at"].timestamp()) // bucket_seconds
                buckets[bucket] = point
            sampled = list(buckets.values())
            if sampled[0]["at"] != selected[0]["at"]:
                sampled.insert(0, selected[0])
            if sampled[-1]["at"] != selected[-1]["at"]:
                sampled.append(selected[-1])
        result[label] = [
            {
                "date": point["at"].isoformat(),
                "value": point["value"],
                "dayGain": point["dayGain"],
            }
            for point in sampled
        ]
    return result


def build_snapshot(conn: sqlite3.Connection, record_history: bool = True) -> dict[str, Any]:
    config = load_config()
    report_currency = str(config["baseCurrency"]).upper()
    convert, missing_fx = _fx_converter(conn, report_currency)
    accounts = [
        _account_snapshot(conn, account, report_currency, convert, _history(conn, account["id"]))
        for account in conn.execute("SELECT * FROM accounts WHERE archived = 0 ORDER BY created_at, id")
    ]

    total_value = sum((Decimal(str(account["value"])) for account in accounts), ZERO)
    contributions = sum((Decimal(str(account["netContributions"])) for account in accounts), ZERO)
    day_gain = sum((Decimal(str(account["dayGain"])) for account in accounts), ZERO)
    previous_value = total_value - day_gain
    all_positions: defaultdict[str, dict[str, Any]] = defaultdict(
        lambda: {"marketValue": ZERO, "gain": ZERO, "dayGain": ZERO}
    )
    for account in accounts:
        for position in account["positions"]:
            aggregate = all_positions[position["symbol"]]
            aggregate["symbol"] = position["symbol"]
            aggregate["name"] = position["name"]
            aggregate["currency"] = position["currency"]
            aggregate["marketValue"] += Decimal(str(position["marketValue"]))
            aggregate["gain"] += Decimal(str(position["gain"]))
            aggregate["dayGain"] += Decimal(str(position["dayGain"]))

    combined_positions = []
    for aggregate in all_positions.values():
        market = aggregate["marketValue"]
        combined_positions.append(
            {
                "symbol": aggregate["symbol"],
                "name": aggregate["name"],
                "currency": aggregate["currency"],
                "marketValue": number(market),
                "gain": number(aggregate["gain"]),
                "dayGain": number(aggregate["dayGain"]),
                "weightPct": number(market / total_value * 100) if total_value else 0.0,
            }
        )
    combined_positions.sort(key=lambda item: item["marketValue"], reverse=True)

    combined = {
        "id": "all",
        "name": "All accounts",
        "type": "aggregate",
        "reportCurrency": report_currency,
        "color": "#8aadf4",
        "icon": "◈",
        "value": number(total_value),
        "netContributions": number(contributions),
        "totalGain": number(total_value - contributions),
        "totalGainPct": number((total_value - contributions) / contributions * 100) if contributions else 0.0,
        "dayGain": number(day_gain),
        "dayGainPct": number(day_gain / previous_value * 100) if previous_value else 0.0,
        "positions": combined_positions,
        "history": _history(conn, "all"),
        "missingPrices": sorted({symbol for account in accounts for symbol in account["missingPrices"]}),
    }
    generated = now()
    backfill_row = conn.execute(
        "SELECT value FROM app_metadata WHERE key = 'history_backfill_at'"
    ).fetchone()
    snapshot = {
        "schemaVersion": 1,
        "generatedAt": generated,
        "baseCurrency": report_currency,
        "summary": combined,
        "accounts": accounts,
        "historySource": {
            "provider": str(config["priceProvider"]),
            "backfilledAt": backfill_row["value"] if backfill_row else None,
            "recentInterval": "5m",
            "longInterval": "1d",
        },
        "warnings": {
            "missingPrices": combined["missingPrices"],
            "missingFx": sorted(missing_fx),
        },
    }

    if record_history:
        day = generated[:10]
        for scope in [combined, *accounts]:
            conn.execute(
                """INSERT INTO portfolio_history(scope_id, recorded_on, value, day_gain)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(scope_id, recorded_on) DO UPDATE SET
                     value = excluded.value, day_gain = excluded.day_gain""",
                (scope["id"], day, str(scope["value"]), str(scope["dayGain"])),
            )
            point_count = conn.execute(
                "SELECT COUNT(*) FROM portfolio_history_points WHERE scope_id = ?",
                (scope["id"],),
            ).fetchone()[0]
            if point_count == 0:
                baseline_at = (datetime.fromisoformat(generated) - timedelta(days=1)).isoformat()
                baseline_value = Decimal(str(scope["value"])) - Decimal(str(scope["dayGain"]))
                conn.execute(
                    """INSERT INTO portfolio_history_points(scope_id, recorded_at, value, day_gain)
                       VALUES (?, ?, ?, ?)""",
                    (scope["id"], baseline_at, str(baseline_value), "0"),
                )
            conn.execute(
                """INSERT INTO portfolio_history_points(scope_id, recorded_at, value, day_gain)
                   VALUES (?, ?, ?, ?)""",
                (scope["id"], generated, str(scope["value"]), str(scope["dayGain"])),
            )
            scope["history"] = _history(conn, scope["id"])
    for scope in [combined, *accounts]:
        scope["historyRanges"] = _history_ranges(conn, scope["id"], generated)
    return snapshot


def write_snapshot(snapshot: dict[str, Any], path: Path | None = None) -> Path:
    target = path or snapshot_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(target.parent, 0o700)
    payload = json.dumps(snapshot, indent=2, sort_keys=True) + "\n"
    fd, temporary = tempfile.mkstemp(prefix=".snapshot-", suffix=".json", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        os.chmod(temporary, 0o600)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return target


def refresh_and_snapshot(database: Path | None = None, provider_name: str | None = None) -> dict[str, Any]:
    conn = connect(database)
    try:
        with conn:
            refresh = refresh_prices(conn, provider_name)
            snapshot = build_snapshot(conn)
            write_snapshot(snapshot)
        return {"refresh": refresh, "snapshot": snapshot}
    finally:
        conn.close()


def rows_as_dicts(rows: Iterable[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(row) for row in rows]
