#!/usr/bin/env bash
# Verify scripts/migrate-from-stow.sh converts Stow symlinks to Chezmoi without touching personal files or AI skill links.
set -euo pipefail

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)"
command -v chezmoi >/dev/null 2>&1 || {
	printf 'FAIL: chezmoi no está instalado.\n' >&2
	exit 1
}

work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT

home="$work/home"
mkdir -p "$home/.config/hypr" "$home/.local/bin" "$home/.claude/skills" "$home/.local/state/dotfiles" "$home/.config/dotfiles"
printf '%s\n' 'schema = 1' 'bundles = []' >"$home/.config/dotfiles/host.toml"

# Simulate live Stow links (including a retired broken symlink), personal file, and AI skill link.
ln -s "$repo_root/home/dot_config/hypr/hyprland.lua" "$home/.config/hypr/hyprland.lua"
ln -s "$repo_root/noctalia/.local/share/wallpapers/project-atlas/old.png" "$home/.local/bin/retired-link"
printf 'keep me\n' >"$home/.config/personal.txt"
ln -s "$repo_root/ai/skills/engineering-flow" "$home/.claude/skills/engineering-flow"

# --check must be read-only
env HOME="$home" XDG_CONFIG_HOME="$home/.config" XDG_STATE_HOME="$home/.local/state" \
	"$repo_root/scripts/migrate-from-stow.sh" --check --home "$home" --repo "$repo_root" >"$work/check.out"
[[ -L "$home/.config/hypr/hyprland.lua" ]]
[[ -L "$home/.local/bin/retired-link" ]]
grep -Fq 'Symlinks de Stow detectados' "$work/check.out"

# --apply replaces Stow links with Chezmoi regular files and preserves personal/skill entries
env HOME="$home" XDG_CONFIG_HOME="$home/.config" XDG_STATE_HOME="$home/.local/state" \
	DOTFILES_MODE=desktop DOTFILES_SAFE_DEFAULTS=1 DOTFILES_SKIP_RELOAD=1 \
	"$repo_root/scripts/migrate-from-stow.sh" --apply --home "$home" --repo "$repo_root" \
	--skip-packages --skip-ai >"$work/apply.out"

[[ -f "$home/.config/hypr/hyprland.lua" && ! -L "$home/.config/hypr/hyprland.lua" ]]
[[ ! -e "$home/.local/bin/retired-link" && ! -L "$home/.local/bin/retired-link" ]]
[[ "$(cat "$home/.config/personal.txt")" == "keep me" ]]
[[ -L "$home/.claude/skills/engineering-flow" ]]
ls "$home/.local/state/dotfiles"/stow-migration-backup-*.tsv >/dev/null

printf '%s\n' 'PASS: migración segura desde Stow hacia Chezmoi'
