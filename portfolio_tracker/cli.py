from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

from .config import ensure_config, load_config, normalize_currency, save_config
from .db import connect
from .engine import (
    add_account,
    add_instrument,
    add_transaction,
    add_transfer,
    build_snapshot,
    list_accounts,
    refresh_prices,
    rows_as_dicts,
    set_fx_rate,
    set_price,
    update_account,
    void_transaction,
    write_snapshot,
)
from .paths import config_path, database_path, snapshot_path
from .history import backfill_history, history_backfill_stale
from .providers import ProviderError


def emit(value: Any) -> None:
    print(json.dumps(value, indent=2, sort_keys=True, default=str))


def add_common_transaction_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--account", required=True)
    parser.add_argument(
        "--kind",
        required=True,
        choices=["buy", "sell", "deposit", "withdrawal", "dividend", "fee", "transfer_in", "transfer_out"],
    )
    parser.add_argument("--currency", required=True)
    parser.add_argument("--symbol")
    parser.add_argument("--quantity")
    parser.add_argument("--unit-price")
    parser.add_argument("--amount")
    parser.add_argument("--fees", default="0")
    parser.add_argument("--date")
    parser.add_argument("--notes", default="")


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="portfolio", description="Local-first multi-account portfolio tracker")
    root.add_argument("--database", type=Path, help="override the SQLite database path")
    commands = root.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init", help="initialize local configuration and storage")
    init.add_argument("--base-currency", help="three-letter reporting currency for a new ledger")

    account = commands.add_parser("account", help="manage accounts")
    account_commands = account.add_subparsers(dest="account_command", required=True)
    account_add = account_commands.add_parser("add")
    account_add.add_argument("id")
    account_add.add_argument("--name", required=True)
    account_add.add_argument("--type", default="investment")
    account_add.add_argument("--currency", help="account currency; defaults to the configured reporting currency")
    account_add.add_argument("--color", default="#8aadf4")
    account_add.add_argument("--icon", default="◆")
    account_add.add_argument("--broker", default="")
    account_list = account_commands.add_parser("list")
    account_list.add_argument("--all", action="store_true")
    account_update = account_commands.add_parser("update")
    account_update.add_argument("id")
    account_update.add_argument("--name")
    account_update.add_argument("--type")
    account_update.add_argument("--currency")
    account_update.add_argument("--color")
    account_update.add_argument("--icon")
    account_update.add_argument("--broker")
    archive_group = account_update.add_mutually_exclusive_group()
    archive_group.add_argument("--archive", action="store_true")
    archive_group.add_argument("--unarchive", action="store_true")

    instrument = commands.add_parser("instrument", help="manage tracked instruments")
    instrument_commands = instrument.add_subparsers(dest="instrument_command", required=True)
    instrument_add = instrument_commands.add_parser("add")
    instrument_add.add_argument("symbol")
    instrument_add.add_argument("--currency", required=True)
    instrument_add.add_argument("--name")
    instrument_add.add_argument("--type", default="equity")
    instrument_add.add_argument("--quote-symbol")
    instrument_commands.add_parser("list")

    transaction = commands.add_parser("transaction", help="record or inspect transactions")
    transaction_commands = transaction.add_subparsers(dest="transaction_command", required=True)
    transaction_add = transaction_commands.add_parser("add")
    add_common_transaction_arguments(transaction_add)
    transaction_list = transaction_commands.add_parser("list")
    transaction_list.add_argument("--account")
    transaction_list.add_argument("--limit", type=int, default=100)
    transaction_void = transaction_commands.add_parser("void")
    transaction_void.add_argument("id")

    transfer = commands.add_parser("transfer", help="record an atomic cash transfer between accounts")
    transfer.add_argument("--from", dest="from_account", required=True)
    transfer.add_argument("--to", dest="to_account", required=True)
    transfer.add_argument("--amount", required=True)
    transfer.add_argument("--currency", required=True)
    transfer.add_argument("--date")
    transfer.add_argument("--notes", default="")

    price = commands.add_parser("price", help="manage market prices")
    price_commands = price.add_subparsers(dest="price_command", required=True)
    price_set = price_commands.add_parser("set")
    price_set.add_argument("symbol")
    price_set.add_argument("--price", required=True)
    price_set.add_argument("--currency", required=True)
    price_set.add_argument("--previous-close")
    price_set.add_argument("--as-of")
    price_commands.add_parser("list")

    fx = commands.add_parser("fx", help="manage FX conversion rates")
    fx_commands = fx.add_subparsers(dest="fx_command", required=True)
    fx_set = fx_commands.add_parser("set")
    fx_set.add_argument("base")
    fx_set.add_argument("quote")
    fx_set.add_argument("rate")
    fx_set.add_argument("--as-of")
    fx_commands.add_parser("list")

    refresh = commands.add_parser("refresh", help="fetch prices and write the widget snapshot")
    refresh.add_argument("--provider", choices=["yahoo", "manual", "command"])

    history = commands.add_parser("history", help="manage historical portfolio valuations")
    history_commands = history.add_subparsers(dest="history_command", required=True)
    history_backfill = history_commands.add_parser("backfill", help="fetch historical prices and rebuild charts")
    history_backfill.add_argument("--provider", choices=["yahoo", "manual", "command"])

    snapshot = commands.add_parser("snapshot", help="calculate and write the widget snapshot")
    snapshot.add_argument("--output", type=Path)
    snapshot.add_argument("--no-history", action="store_true")

    summary = commands.add_parser("summary", help="print a calculated account or portfolio summary")
    summary.add_argument("--account", default="all")

    config = commands.add_parser("config", help="show or update configuration")
    config.add_argument("--base-currency")
    config.add_argument("--price-provider", choices=["yahoo", "manual", "command"])
    config.add_argument("--provider-command", help="absolute path to a trusted command-provider executable")

    return root


def run(args: argparse.Namespace) -> Any:
    if args.command == "init":
        config = ensure_config(args.base_currency)
        conn = connect(args.database)
        conn.close()
        return {"config": config, "configPath": str(config_path()), "databasePath": str(args.database or database_path())}

    if args.command == "config":
        config = load_config()
        if args.base_currency:
            config["baseCurrency"] = normalize_currency(args.base_currency)
        if args.price_provider:
            config["priceProvider"] = args.price_provider
        if args.provider_command:
            command = Path(args.provider_command).expanduser()
            if not command.is_absolute():
                raise ValueError("--provider-command must be an absolute path")
            config["providerCommand"] = str(command)
        if config["priceProvider"] == "command" and not config.get("providerCommand"):
            raise ValueError("command provider requires --provider-command /absolute/path")
        save_config(config)
        return config

    conn = connect(args.database)
    try:
        with conn:
            if args.command == "account":
                if args.account_command == "add":
                    currency = args.currency or str(load_config()["baseCurrency"])
                    return add_account(conn, args.id, args.name, args.type, currency, args.color, args.icon, args.broker)
                if args.account_command == "update":
                    archived = True if args.archive else (False if args.unarchive else None)
                    return update_account(
                        conn,
                        args.id,
                        name=args.name,
                        type=args.type,
                        base_currency=args.currency,
                        color=args.color,
                        icon=args.icon,
                        broker=args.broker,
                        archived=archived,
                    )
                return list_accounts(conn, args.all)

            if args.command == "instrument":
                if args.instrument_command == "add":
                    return add_instrument(conn, args.symbol, args.currency, args.name, args.type, args.quote_symbol)
                return rows_as_dicts(conn.execute("SELECT * FROM instruments ORDER BY symbol"))

            if args.command == "transaction":
                if args.transaction_command == "add":
                    return add_transaction(
                        conn,
                        account_id=args.account,
                        kind=args.kind,
                        currency=args.currency,
                        symbol=args.symbol,
                        quantity=args.quantity,
                        unit_price=args.unit_price,
                        amount=args.amount,
                        fees=args.fees,
                        occurred_at=args.date,
                        notes=args.notes,
                    )
                if args.transaction_command == "void":
                    return void_transaction(conn, args.id)
                sql = "SELECT * FROM transactions"
                parameters: list[Any] = []
                if args.account:
                    sql += " WHERE account_id = ?"
                    parameters.append(args.account)
                sql += " ORDER BY occurred_at DESC, created_at DESC LIMIT ?"
                parameters.append(args.limit)
                return rows_as_dicts(conn.execute(sql, parameters))

            if args.command == "transfer":
                return add_transfer(
                    conn,
                    from_account=args.from_account,
                    to_account=args.to_account,
                    amount=args.amount,
                    currency=args.currency,
                    occurred_at=args.date,
                    notes=args.notes,
                )

            if args.command == "price":
                if args.price_command == "set":
                    result = set_price(conn, args.symbol, args.price, args.currency, args.previous_close, args.as_of)
                    write_snapshot(build_snapshot(conn))
                    return result
                return rows_as_dicts(conn.execute("SELECT * FROM prices ORDER BY symbol"))

            if args.command == "fx":
                if args.fx_command == "set":
                    result = set_fx_rate(conn, args.base, args.quote, args.rate, args.as_of)
                    write_snapshot(build_snapshot(conn))
                    return result
                return rows_as_dicts(conn.execute("SELECT * FROM fx_rates ORDER BY base_currency, quote_currency"))

            if args.command == "refresh":
                refresh_result = refresh_prices(conn, args.provider)
                history_result = None
                selected_provider = args.provider or str(load_config()["priceProvider"])
                if selected_provider != "manual" and history_backfill_stale(conn):
                    history_result = backfill_history(conn, selected_provider)
                snapshot_result = build_snapshot(conn)
                market_errors = list(refresh_result["errors"])
                if history_result:
                    market_errors.extend(history_result["market"]["errors"])
                snapshot_result["warnings"]["marketData"] = market_errors
                write_snapshot(snapshot_result)
                return {
                    "refresh": refresh_result,
                    "history": history_result,
                    "summary": snapshot_result["summary"],
                    "warnings": snapshot_result["warnings"],
                }

            if args.command == "history" and args.history_command == "backfill":
                result = backfill_history(conn, args.provider)
                snapshot_result = build_snapshot(conn)
                snapshot_result["warnings"]["marketData"] = list(result["market"]["errors"])
                write_snapshot(snapshot_result)
                return {"history": result, "summary": snapshot_result["summary"], "warnings": snapshot_result["warnings"]}

            if args.command == "snapshot":
                snapshot_result = build_snapshot(conn, not args.no_history)
                destination = write_snapshot(snapshot_result, args.output)
                return {"path": str(destination), "snapshot": snapshot_result}

            if args.command == "summary":
                snapshot_result = build_snapshot(conn, record_history=False)
                if args.account == "all":
                    return snapshot_result["summary"]
                for account in snapshot_result["accounts"]:
                    if account["id"] == args.account:
                        return account
                raise ValueError(f"unknown account: {args.account}")

    finally:
        conn.close()
    raise ValueError("unsupported command")


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        emit(run(args))
        return 0
    except (ValueError, sqlite3.IntegrityError, OSError, ProviderError) as exc:
        print(f"portfolio: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
