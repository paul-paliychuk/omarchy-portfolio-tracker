# Ledger semantics

## Accounts

Account IDs are stable machine identifiers. Names, types, colours, brokers,
icons, and currencies are presentation metadata. Account types are free-form;
do not infer tax or legal treatment from an account label.

## Transactions

- `deposit`: external cash entering an account; increases contributions.
- `withdrawal`: external cash leaving an account; decreases contributions.
- `buy`: adds units and reduces same-currency cash by price plus fees.
- `sell`: removes units and adds same-currency cash net of fees.
- `dividend`: adds cash without changing contributions.
- `fee`: removes cash without changing contributions.
- `transfer`: creates linked `transfer_out` and `transfer_in` entries. Use it
  for cash moved between tracked accounts.

All transaction amounts are positive. Direction comes from the transaction
kind. Buys and sells require symbol, quantity, unit price, and currency.

## Opening holdings

When only current quantity and average cost are known, record a deposit equal
to total book cost followed by the buy. This produces the correct units, cost
basis, cash balance, and net contribution without fabricating historical
trades. Label both entries as an opening balance and use the user-confirmed
effective date.

## Currency

Cash remains in transaction currency. Prices remain in instrument currency.
The snapshot converts values into the configured reporting currency using the
latest stored FX rate. Never silently assume parity when the snapshot reports
a missing FX pair.

## Performance

`dayGain` uses current price versus previous close. `totalGain` is current
account value minus net external contributions. Per-account transfers are
treated as flows so they do not create artificial gains; paired transfers
cancel in the all-accounts view. Values are display-oriented and are not tax
calculations.
