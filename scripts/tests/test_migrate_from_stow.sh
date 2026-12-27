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
mkdir -p \
	"$home/.config/hypr" \
	"$home/.config/systemd/user/default.target.wants" \
	"$home/.config/systemd/user/timers.target.wants" \
	"$home/.local/bin" \
	"$home/.local/state/noctalia" \
	"$home/.local/state/dotfiles" \
	"$home/.config/dotfiles" \
	"$home/.claude/skills"
printf '%s\n' 'schema = 1' 'bundles = []' >"$home/.config/dotfiles/host.toml"

# Simulate live Stow links (including systemd wants, retired broken symlink), personal file, AI skill link, and legacy wallpaper paths.
ln -s "$repo_root/home/dot_config/hypr/hyprland.lua" "$home/.config/hypr/hyprland.lua"
ln -s "$repo_root/kanata/.config/systemd/user/kanata.service" "$home/.config/systemd/user/default.target.wants/kanata.service"
ln -s "$repo_root/backup/.config/systemd/user/restic-backup.timer" "$home/.config/systemd/user/timers.target.wants/restic-backup.timer"
ln -s "$repo_root/noctalia/.local/share/wallpapers/project-atlas/old.png" "$home/.local/bin/retired-link"
printf 'keep me\n' >"$home/.config/personal.txt"
ln -s "$repo_root/ai/skills/engineering-flow" "$home/.claude/skills/engineering-flow"

legacy_wall="$repo_root/noctalia/.local/share/wallpapers/noctalia-themes/sumi-ink/03-lacquer-bamboo.jpg"
dotdot_wall="$repo_root/noctalia/.local/share/wallpapers/noctalia-themes/../other.jpg"
hash_wall="$repo_root/noctalia/.local/share/wallpapers/noctalia-themes/atlas/b #1.jpg"
cat >"$home/.local/state/noctalia/settings.toml" <<EOF
[wallpaper.default]
path = "$legacy_wall" # trailing comment

[wallpaper.last]
path = "$legacy_wall"

[wallpaper.monitors.DP-1]
path = "$legacy_wall"

[wallpaper.monitors.M-DOTDOT]
path = "$dotdot_wall"

[wallpaper.monitors.M-HASH]
path = "$hash_wall"
EOF
chmod 600 "$home/.local/state/noctalia/settings.toml"

# --check must be read-only
env HOME="$home" XDG_CONFIG_HOME="$home/.config" XDG_STATE_HOME="$home/.local/state" \
	"$repo_root/scripts/migrate-from-stow.sh" --check --home "$home" --repo "$repo_root" >"$work/check.out"
[[ -L "$home/.config/hypr/hyprland.lua" ]]
[[ -L "$home/.local/bin/retired-link" ]]
[[ -L "$home/.config/systemd/user/default.target.wants/kanata.service" ]]
grep -Fq 'Symlinks de Stow detectados' "$work/check.out"
grep -Fq 'Habilitaciones systemd de usuario a redirigir tras Chezmoi: 2' "$work/check.out"
grep -Fq 'Rutas de fondos de Noctalia a migrar:' "$work/check.out"
grep -Fq "$legacy_wall" "$home/.local/state/noctalia/settings.toml"

# --apply replaces Stow links with Chezmoi regular files, restores enabled deployed units, and rewrites wallpaper paths.
env HOME="$home" XDG_CONFIG_HOME="$home/.config" XDG_STATE_HOME="$home/.local/state" \
	DOTFILES_MODE=desktop DOTFILES_SAFE_DEFAULTS=1 DOTFILES_SKIP_RELOAD=1 \
	"$repo_root/scripts/migrate-from-stow.sh" --apply --home "$home" --repo "$repo_root" \
	--skip-packages --skip-ai >"$work/apply.out"

[[ -f "$home/.config/hypr/hyprland.lua" && ! -L "$home/.config/hypr/hyprland.lua" ]]
[[ ! -e "$home/.local/bin/retired-link" && ! -L "$home/.local/bin/retired-link" ]]
[[ -L "$home/.config/systemd/user/default.target.wants/kanata.service" ]]
[[ "$(readlink -- "$home/.config/systemd/user/default.target.wants/kanata.service")" == "$home/.config/systemd/user/kanata.service" ]]
[[ -f "$home/.config/systemd/user/kanata.service" && ! -L "$home/.config/systemd/user/kanata.service" ]]
[[ ! -e "$home/.config/systemd/user/timers.target.wants/restic-backup.timer" && ! -L "$home/.config/systemd/user/timers.target.wants/restic-backup.timer" ]]
[[ "$(stat -c '%a' "$home/.local/state/noctalia/settings.toml")" == 600 ]]
python3 - "$home/.local/state/noctalia/settings.toml" "$home/.local/share/wallpapers/noctalia-themes/sumi-ink/03-lacquer-bamboo.jpg" "$dotdot_wall" "$hash_wall" <<'PY'
import sys
import tomllib
from pathlib import Path

data = tomllib.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
expected, dotdot_wall, hash_wall = sys.argv[2], sys.argv[3], sys.argv[4]
assert data["wallpaper"]["default"]["path"] == expected
assert data["wallpaper"]["last"]["path"] == expected
assert data["wallpaper"]["monitors"]["DP-1"]["path"] == expected
assert data["wallpaper"]["monitors"]["M-DOTDOT"]["path"] == dotdot_wall
assert data["wallpaper"]["monitors"]["M-HASH"]["path"] == hash_wall
PY
grep -Fq '# trailing comment' "$home/.local/state/noctalia/settings.toml"
[[ "$(cat "$home/.config/personal.txt")" == "keep me" ]]
[[ -L "$home/.claude/skills/engineering-flow" ]]
ls "$home/.local/state/dotfiles"/stow-migration-backup-*.tsv >/dev/null

# Retry after a failed chezmoi run must preserve and restore systemd wants symlinks.
retry_home="$work/retry_home"
real_chezmoi="$(command -v chezmoi)"
mkdir -p \
	"$work/fake-bin" \
	"$retry_home/.config/systemd/user/default.target.wants" \
	"$retry_home/.config/systemd/user/timers.target.wants" \
	"$retry_home/.config/dotfiles" \
	"$retry_home/.local/state/dotfiles"
printf '%s\n' 'schema = 1' 'bundles = []' >"$retry_home/.config/dotfiles/host.toml"
ln -s "$repo_root/kanata/.config/systemd/user/kanata.service" "$retry_home/.config/systemd/user/default.target.wants/kanata.service"
ln -s "$repo_root/backup/.config/systemd/user/restic-backup.timer" "$retry_home/.config/systemd/user/timers.target.wants/restic-backup.timer"
cat >"$work/fake-bin/chezmoi" <<EOF
#!/usr/bin/env bash
if [[ ! -f "$work/chezmoi-failed-once" ]]; then
	touch "$work/chezmoi-failed-once"
	exit 1
fi
exec "$real_chezmoi" "\$@"
EOF
chmod +x "$work/fake-bin/chezmoi"

if env PATH="$work/fake-bin:$PATH" HOME="$retry_home" XDG_CONFIG_HOME="$retry_home/.config" XDG_STATE_HOME="$retry_home/.local/state" \
	DOTFILES_MODE=desktop DOTFILES_SAFE_DEFAULTS=1 DOTFILES_SKIP_RELOAD=1 \
	"$repo_root/scripts/migrate-from-stow.sh" --apply --home "$retry_home" --repo "$repo_root" \
	--skip-packages --skip-ai >"$work/retry1.out" 2>&1; then
	printf '%s\n' 'FAIL: esperaba fallo de chezmoi en el primer intento.' >&2
	exit 1
fi
[[ -L "$retry_home/.config/systemd/user/default.target.wants/kanata.service" ]]
[[ -L "$retry_home/.config/systemd/user/timers.target.wants/restic-backup.timer" ]]

env PATH="$work/fake-bin:$PATH" HOME="$retry_home" XDG_CONFIG_HOME="$retry_home/.config" XDG_STATE_HOME="$retry_home/.local/state" \
	DOTFILES_MODE=desktop DOTFILES_SAFE_DEFAULTS=1 DOTFILES_SKIP_RELOAD=1 \
	"$repo_root/scripts/migrate-from-stow.sh" --apply --home "$retry_home" --repo "$repo_root" \
	--skip-packages --skip-ai >"$work/retry2.out"
[[ -L "$retry_home/.config/systemd/user/default.target.wants/kanata.service" ]]
[[ "$(readlink -- "$retry_home/.config/systemd/user/default.target.wants/kanata.service")" == "$retry_home/.config/systemd/user/kanata.service" ]]
[[ -f "$retry_home/.config/systemd/user/kanata.service" && ! -L "$retry_home/.config/systemd/user/kanata.service" ]]
[[ ! -e "$retry_home/.config/systemd/user/timers.target.wants/restic-backup.timer" && ! -L "$retry_home/.config/systemd/user/timers.target.wants/restic-backup.timer" ]]

printf '%s\n' 'PASS: migración segura desde Stow hacia Chezmoi'
