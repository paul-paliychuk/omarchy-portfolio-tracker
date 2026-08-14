#!/usr/bin/env bash
set -euo pipefail

project_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin_id="io.github.paul-paliychuk.portfolio-tracker"
preserved_data_path="${XDG_DATA_HOME:-$HOME/.local/share}/portfolio-tracker"

is_project_link() {
  local source_path="$1"
  local target_path="$2"
  [[ -L "$target_path" && "$(readlink -f "$target_path")" == "$(readlink -f "$source_path")" ]]
}

remove_project_link() {
  local source_path="$1"
  local target_path="$2"
  if is_project_link "$source_path" "$target_path"; then
    unlink "$target_path"
  fi
}

owns_refresh_timer=false
if is_project_link "$project_dir/systemd/portfolio-tracker.timer" "$HOME/.config/systemd/user/portfolio-tracker.timer" ||
   is_project_link "$project_dir/systemd/portfolio-tracker.service" "$HOME/.config/systemd/user/portfolio-tracker.service"; then
  owns_refresh_timer=true
fi

if $owns_refresh_timer && command -v systemctl >/dev/null 2>&1; then
  systemctl --user disable --now portfolio-tracker.timer >/dev/null 2>&1 || true
fi

remove_project_link "$project_dir/bin/portfolio" "$HOME/.local/bin/portfolio"
for skill_path in \
  "$HOME/.agents/skills/manage-portfolio" \
  "$HOME/.codex/skills/manage-portfolio" \
  "$HOME/.claude/skills/manage-portfolio" \
  "$HOME/.copilot/skills/manage-portfolio"; do
  remove_project_link "$project_dir/agent-skill/manage-portfolio" "$skill_path"
done
remove_project_link "$project_dir/systemd/portfolio-tracker.service" "$HOME/.config/systemd/user/portfolio-tracker.service"
remove_project_link "$project_dir/systemd/portfolio-tracker.timer" "$HOME/.config/systemd/user/portfolio-tracker.timer"
remove_project_link "$project_dir" "$HOME/.config/omarchy/plugins/$plugin_id"

if $owns_refresh_timer && command -v systemctl >/dev/null 2>&1; then
  systemctl --user daemon-reload
fi

if command -v omarchy >/dev/null 2>&1; then
  omarchy plugin disable "$plugin_id" >/dev/null 2>&1 || true
fi

printf '%s\n' "Companion links and refresh timer removed."
printf '%s\n' "Portfolio data was preserved under $preserved_data_path."
printf '%s\n' "If this repository was installed by Omarchy, finish with: omarchy plugin remove $plugin_id"
