#!/usr/bin/env bash
# One-time migration helper from GNU Stow symlinks to Chezmoi managed files.
set -euo pipefail

MODE=""
TARGET_HOME="$HOME"
REPO_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
SKIP_PACKAGES=0
SKIP_AI=0

usage() {
	cat <<'EOF'
Uso: scripts/migrate-from-stow.sh {--check|--apply} [--home RUTA] [--repo RUTA] [--skip-packages] [--skip-ai]

  --check          Lista los symlinks de Stow que se sustituirán sin modificar nada.
  --apply          Desvincula únicamente los symlinks que apuntan al checkout y ejecuta chezmoi init --apply.
EOF
}

while (($#)); do
	case "$1" in
	--check | --apply) MODE=$1 ;;
	--home)
		(($# >= 2)) || { usage >&2; exit 2; }
		TARGET_HOME=$2
		shift
		;;
	--repo)
		(($# >= 2)) || { usage >&2; exit 2; }
		REPO_ROOT=$2
		shift
		;;
	--skip-packages) SKIP_PACKAGES=1 ;;
	--skip-ai) SKIP_AI=1 ;;
	-h | --help)
		usage
		exit 0
		;;
	*)
		printf 'Argumento no reconocido: %s\n' "$1" >&2
		usage >&2
		exit 2
		;;
	esac
	shift
done

[[ "$MODE" == --check || "$MODE" == --apply ]] || { usage >&2; exit 2; }
TARGET_HOME="$(realpath -m -- "$TARGET_HOME")"
REPO_ROOT="$(realpath -e -- "$REPO_ROOT")"

discover_stow_links() {
	python3 - "$TARGET_HOME" "$REPO_ROOT" <<'PY'
import os
import stat
import sys
from pathlib import Path

home = Path(sys.argv[1]).resolve()
repo = Path(sys.argv[2]).resolve()
state_root = Path(os.environ.get("XDG_STATE_HOME", home / ".local/state")).resolve()
home_dev = os.stat(home).st_dev

pruned = {
    repo,
    home / ".dotfiles",
    state_root / "dotfiles",
    home / ".claude" / "skills",
    home / ".agents" / "skills",
    home / ".gemini" / "config" / "skills",
}

def is_under(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return path != root
    except ValueError:
        return False

def is_pruned(candidate: Path) -> bool:
    for root in pruned:
        if candidate == root or is_under(candidate, root):
            return True
    return False

found = []
for dirpath, dirnames, filenames in os.walk(home, topdown=True, followlinks=False):
    current = Path(dirpath)
    kept = []
    for name in sorted(dirnames):
        cand = current / name
        if is_pruned(cand):
            continue
        try:
            st = os.lstat(cand)
        except OSError:
            continue
        if not stat.S_ISLNK(st.st_mode) and st.st_dev != home_dev:
            continue
        if stat.S_ISLNK(st.st_mode):
            raw = os.readlink(cand)
            resolved = Path(os.path.normpath(os.path.join(dirpath, raw))) if not os.path.isabs(raw) else Path(os.path.normpath(raw))
            if is_under(resolved, repo):
                found.append((str(cand), raw))
            continue
        kept.append(name)
    dirnames[:] = kept
    for name in sorted(filenames):
        cand = current / name
        if not cand.is_symlink():
            continue
        raw = os.readlink(cand)
        resolved = Path(os.path.normpath(os.path.join(dirpath, raw))) if not os.path.isabs(raw) else Path(os.path.normpath(raw))
        if is_under(resolved, repo):
            found.append((str(cand), raw))

for link, raw in sorted(found):
    print(f"{link}\t{raw}")
PY
}

links_output="$(discover_stow_links)"
link_count=0
if [[ -n "$links_output" ]]; then
	link_count="$(printf '%s\n' "$links_output" | wc -l)"
fi

printf 'Symlinks de Stow detectados hacia %s: %d\n' "$REPO_ROOT" "$link_count"
if [[ -n "$links_output" ]]; then
	printf '%s\n' "$links_output" | awk -F'\t' '{ printf "  %s -> %s\n", $1, $2 }'
fi

if [[ "$MODE" == --check ]]; then
	printf '[OK] Simulación completada sin modificar %s.\n' "$TARGET_HOME"
	exit 0
fi

command -v chezmoi >/dev/null 2>&1 || {
	printf '[ERROR] chezmoi no está instalado. Instálalo primero con Shelly o Pacman.\n' >&2
	exit 1
}

orig_home="$(realpath -m -- "$HOME")"
if [[ "$TARGET_HOME" == "$orig_home" ]]; then
	target_config_home="${XDG_CONFIG_HOME:-$TARGET_HOME/.config}"
	target_state_home="${XDG_STATE_HOME:-$TARGET_HOME/.local/state}"
else
	target_config_home="$TARGET_HOME/.config"
	target_state_home="$TARGET_HOME/.local/state"
fi

state_dir="$target_state_home/dotfiles"
mkdir -p "$state_dir"
backup_manifest="$state_dir/stow-migration-backup-$(date +%Y%m%d-%H%M%S).tsv"
if [[ -n "$links_output" ]]; then
	(
		umask 077
		printf '%s\n' "$links_output" >"$backup_manifest"
	)
	while IFS=$'\t' read -r link_path _raw_target; do
		[[ -L "$link_path" ]] && unlink -- "$link_path"
	done <<<"$links_output"
	printf '[OK] %d symlinks desvinculados (lista guardada en %s).\n' "$link_count" "$backup_manifest"
fi

if [[ ! -f "$target_config_home/dotfiles/host.toml" && -t 0 && -t 1 ]]; then
	printf '[INFO] Falta host.toml; abriendo asistente interactivo antes de aplicar Chezmoi...\n'
	env HOME="$TARGET_HOME" XDG_CONFIG_HOME="$target_config_home" XDG_STATE_HOME="$target_state_home" \
		python3 "$REPO_ROOT/scripts/dotfiles_host.py" --repo "$REPO_ROOT" configure --interactive
fi

chezmoi_env=(
	HOME="$TARGET_HOME"
	XDG_CONFIG_HOME="$target_config_home"
	XDG_STATE_HOME="$target_state_home"
	DOTFILES_SKIP_PACKAGES="$SKIP_PACKAGES"
	DOTFILES_SKIP_AI="$SKIP_AI"
)
env "${chezmoi_env[@]}" chezmoi init --source "$REPO_ROOT" --apply
printf '[OK] Migración a Chezmoi completada.\n'
