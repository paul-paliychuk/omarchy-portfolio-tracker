---
name: manage-portfolio
description: Manage a local Portfolio Tracker ledger, accounts, holdings, transactions, prices, FX rates, and Omarchy dashboard snapshots. Use when the user asks the agent to add or correct an investment transaction, create or inspect an investment account, record a transfer, update market data, import current holdings, summarize portfolio performance, or troubleshoot portfolio widget data.
---

# Manage Portfolio

Use the deterministic helper at `scripts/portfolio.py` for every read or
mutation. Treat the SQLite ledger as the source of truth; never edit the
database or widget snapshot directly.

## Workflow

1. Run `python3 scripts/portfolio.py account list` before resolving a natural
   account name.
2. Inspect relevant transactions or instruments before correcting existing
   data.
3. Clarify only material ambiguity: account, transaction type, currency,
   quantity, price, or date. Require a user-confirmed effective date for
   opening holdings and historical activity. Omit `--date` only when the user
   explicitly means the current instant; translate “today” using the user's
   local timezone. Never invent these values.
4. Run the smallest exact command that performs the requested operation.
5. Run `python3 scripts/portfolio.py snapshot` after a mutation so the Omarchy
   widget updates immediately.
6. Report the account, action, symbol or amount, currency, effective date, and
   transaction ID. Surface warnings from the snapshot.

## Safety

- Interpret portfolio commands as record keeping, never authorization to trade.
- Never request or store brokerage passwords or trading credentials.
- Prefer the local ledger or brokerage statements over remembered values.
- Void a transaction only when the user explicitly requests a correction and
  the target ID has been verified. Voiding preserves the audit trail.
- Record internal account transfers with `transfer`, not two unrelated cash
  transactions.
- Record funding before purchases. For opening holdings with only average cost
  available, explain and record a matching opening deposit plus buy so cash and
  contribution-based returns remain coherent.
- Treat market-provider results as informational and surface stale/missing price
  or FX warnings. Do not provide personalized investment advice.
- Create or enable a command-provider adapter only when the user explicitly
  requests a provider override. Keep it outside the plugin checkout, review it
  before execution, and never embed API keys in repository files.

## Common commands

```bash
python3 scripts/portfolio.py account list
python3 scripts/portfolio.py transaction list --account growth
python3 scripts/portfolio.py transaction add --account growth --kind deposit --amount 1000 --currency EUR --date 2026-01-15
python3 scripts/portfolio.py transaction add --account growth --kind buy --symbol EXAMPLE --quantity 5 --unit-price 100 --currency USD --date 2026-01-15
python3 scripts/portfolio.py transfer --from growth --to income --amount 100 --currency EUR
python3 scripts/portfolio.py price set EXAMPLE --price 112.40 --previous-close 110.10 --currency USD
python3 scripts/portfolio.py fx set USD EUR 0.92
python3 scripts/portfolio.py refresh
python3 scripts/portfolio.py history backfill
python3 scripts/portfolio.py summary --account all
python3 scripts/portfolio.py snapshot
```

Read [references/ledger.md](references/ledger.md) when interpreting transaction
types, opening holdings, multi-currency cash, or performance fields.
Read [references/provider-overrides.md](references/provider-overrides.md) before
creating, changing, or troubleshooting an external market-data adapter.
