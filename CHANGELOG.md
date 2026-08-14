# Changelog

## Unreleased

- Add a language-neutral, validated command-provider protocol so users and
  agents can override market data without modifying the plugin checkout.
- Use a no-key Yahoo Finance compatibility provider for latest quotes, adjusted
  history, and FX, with explicit unofficial-provider and terms disclosure.
- Prefer the reviewed, co-located CLI from the bundled Agent Skill before
  falling back to an executable found on `PATH`.
- Group each holding's symbol, name, market value, allocation, daily move, and
  progress bar in a bordered card so adjacent positions cannot be confused.
- Use a genuine Omarchy widget screenshot backed by an isolated synthetic
  portfolio for the marketplace preview.
- Restart the Omarchy shell after companion installation so upgrades replace
  widget components cached by the running Quickshell process.
- Adopt the current Omarchy Quattro root-manifest and `BarWidget.qml` contract.
- Add marketplace-ready install, removal, security, and contribution guidance.

### Added

- Add intraday and historical portfolio backfills.
- Add interactive chart ranges and hover values.
- Reserve a chart-axis gutter so labels cannot overlap the plotted line.

### Initial work

- Initial multi-account ledger, CLI, Agent Skill, and Omarchy dashboard.
