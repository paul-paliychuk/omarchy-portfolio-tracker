#!/usr/bin/env bash
set -euo pipefail

project_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
timestamp="$(date +%Y%m%d%H%M%S)"
plugin_id="io.github.paul-paliychuk.portfolio-tracker"
legacy_plugin_id="io.github.portfolio-tracker"
install_service=true
migrated_legacy_plugin=false
base_currency="${PORTFOLIO_BASE_CURRENCY:-}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-service)
      install_service=false
      shift
      ;;
    --base-currency)
      [[ $# -ge 2 ]] || { printf '%s\n' 'Missing value for --base-currency.' >&2; exit 2; }
      base_currency="$2"
      shift 2
      ;;
    *)
      printf 'Usage: %s [--base-currency CODE] [--no-service]\n' "$0" >&2
      exit 2
      ;;
  esac
done

link_path() {
  local source_path="$1"
  local target_path="$2"
  mkdir -p "$(dirname "$target_path")"
  if [[ -e "$target_path" && "$(readlink -f "$target_path")" == "$(readlink -f "$source_path")" ]]; then
    return
  fi
  if [[ -L "$target_path" && "$(readlink -f "$target_path")" == "$(readlink -f "$source_path")" ]]; then
    return
  fi
  if [[ -e "$target_path" || -L "$target_path" ]]; then
    mv "$target_path" "$target_path.bak.$timestamp"
  fi
  ln -s "$source_path" "$target_path"
}

remove_legacy_link() {
  local legacy_path="$HOME/.config/omarchy/plugins/$legacy_plugin_id"
  local expected_path="$project_dir/omarchy-plugin"
  if [[ -L "$legacy_path" && "$(readlink -f "$legacy_path")" == "$(readlink -f "$expected_path")" ]]; then
    unlink "$legacy_path"
    migrated_legacy_plugin=true
  fi
}

link_path "$project_dir/bin/portfolio" "$HOME/.local/bin/portfolio"
remove_legacy_link
link_path "$project_dir" "$HOME/.config/omarchy/plugins/$plugin_id"
skill_source="$project_dir/agent-skill/manage-portfolio"
link_path "$skill_source" "$HOME/.agents/skills/manage-portfolio"
for agent_home in "$HOME/.codex" "$HOME/.claude" "$HOME/.copilot"; do
  if [[ -d "$agent_home" ]]; then
    link_path "$skill_source" "$agent_home/skills/manage-portfolio"
  fi
done

chmod +x "$project_dir/bin/portfolio" "$skill_source/scripts/portfolio.py"
config_home="${XDG_CONFIG_HOME:-$HOME/.config}"
if [[ -f "$config_home/portfolio-tracker/config.json" ]]; then
  "$project_dir/bin/portfolio" init >/dev/null
else
  if [[ -z "$base_currency" && -t 0 ]]; then
    read -r -p "Reporting currency (three-letter code, e.g. USD, EUR, JPY): " base_currency
  fi
  if [[ -z "$base_currency" ]]; then
    printf '%s\n' 'A reporting currency is required for first-time setup.' >&2
    printf 'Run: %s --base-currency CODE\n' "$0" >&2
    exit 2
  fi
  "$project_dir/bin/portfolio" init --base-currency "$base_currency" >/dev/null
fi

if $install_service; then
  link_path "$project_dir/systemd/portfolio-tracker.service" "$HOME/.config/systemd/user/portfolio-tracker.service"
  link_path "$project_dir/systemd/portfolio-tracker.timer" "$HOME/.config/systemd/user/portfolio-tracker.timer"
  systemctl --user daemon-reload
  systemctl --user enable --now portfolio-tracker.timer
fi

if command -v omarchy >/dev/null 2>&1; then
  omarchy plugin validate "$project_dir"
  if omarchy-shell shell rescanPlugins >/dev/null 2>&1; then
    if $migrated_legacy_plugin; then
      omarchy plugin disable "$legacy_plugin_id" >/dev/null 2>&1 || true
    fi
    omarchy plugin enable "$plugin_id" >/dev/null 2>&1 || true
  fi
  # Quickshell discovers changed files during a rescan but may keep an already
  # instantiated widget component alive. A shell restart guarantees upgrades
  # load the new QML instead of rendering the previous component in memory.
  omarchy restart shell >/dev/null 2>&1 || true
fi

printf '%s\n' "Portfolio Tracker installed ($plugin_id)."
printf '%s\n' 'Next: portfolio account add primary --name "Primary account"'
