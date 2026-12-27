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

orig_home="$(realpath -m -- "$HOME")"
if [[ "$TARGET_HOME" == "$orig_home" ]]; then
	target_config_home="${XDG_CONFIG_HOME:-$TARGET_HOME/.config}"
	target_state_home="${XDG_STATE_HOME:-$TARGET_HOME/.local/state}"
	target_data_home="${XDG_DATA_HOME:-$TARGET_HOME/.local/share}"
else
	target_config_home="$TARGET_HOME/.config"
	target_state_home="$TARGET_HOME/.local/state"
	target_data_home="$TARGET_HOME/.local/share"
fi

discover_stow_links() {
	python3 - "$TARGET_HOME" "$REPO_ROOT" "$target_config_home" "$target_state_home" <<'PY'
import os
import stat
import sys
from pathlib import Path

home = Path(sys.argv[1]).resolve()
repo = Path(sys.argv[2]).resolve()
config_root = Path(sys.argv[3]).resolve()
state_root = Path(sys.argv[4]).resolve()
systemd_user_dir = config_root / "systemd" / "user"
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

def classify(cand: Path, raw: str) -> str:
    if (
        cand.parent.parent == systemd_user_dir
        and cand.parent.name.endswith((".wants", ".requires"))
    ):
        return f"systemd-wants\t{cand}\t{raw}\t{cand.parent.name}/{cand.name}"
    return f"stow\t{cand}\t{raw}\t"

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
                found.append(classify(cand, raw))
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
            found.append(classify(cand, raw))

for entry in sorted(found):
    print(entry)
PY
}

migrate_noctalia_wallpapers() {
	local apply_mode=$1
	local settings_file="$target_state_home/noctalia/settings.toml"
	[[ -f "$settings_file" ]] || return 0
	python3 - "$apply_mode" "$settings_file" "$REPO_ROOT" "$target_data_home" <<'PY'
import json
import os
import re
import sys
import tempfile
import tomllib
from pathlib import Path

apply_mode = sys.argv[1] == "apply"
settings_path = Path(sys.argv[2])
repo_root = Path(sys.argv[3]).resolve()
data_home = Path(sys.argv[4]).resolve()
wallpaper_root = data_home / "wallpapers" / "noctalia-themes"
marker = "/wallpapers/noctalia-themes/"

original = settings_path.read_text(encoding="utf-8")
def normalize_section(name: str) -> str:
    return ".".join(part.strip().strip('"').strip("'") for part in name.split("."))

def is_wallpaper_section(name: str) -> bool:
    norm = normalize_section(name)
    return norm == "wallpaper" or norm.startswith("wallpaper.")

def split_toml_value_and_comment(rhs: str) -> tuple[str, str]:
    in_single = False
    in_double = False
    escape = False
    for idx, ch in enumerate(rhs):
        if escape:
            escape = False
            continue
        if in_double:
            if ch == "\\":
                escape = True
            elif ch == '"':
                in_double = False
        elif in_single:
            if ch == "'":
                in_single = False
        else:
            if ch == '"':
                in_double = True
            elif ch == "'":
                in_single = True
            elif ch == "#":
                value = rhs[:idx].rstrip()
                return value, rhs[len(value):]
    value = rhs.rstrip()
    return value, rhs[len(value):]

def remap_path(raw_path: str) -> str | None:
    if marker not in raw_path:
        return None
    normalized = os.path.normpath(raw_path)
    if marker not in normalized:
        return None
    repo_prefix = f"{repo_root}/"
    if not normalized.startswith(repo_prefix):
        return None
    rel = normalized.rsplit(marker, 1)[1]
    if not rel or rel.startswith("/"):
        return None
    parts = rel.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return None
    candidate = wallpaper_root / Path(*parts)
    try:
        candidate.parent.resolve().relative_to(wallpaper_root.resolve())
    except ValueError:
        return None
    if apply_mode:
        if not candidate.is_file():
            return None
    else:
        source_candidate = repo_root / "home" / "dot_local" / "share" / "wallpapers" / "noctalia-themes" / Path(*parts)
        if not candidate.is_file() and not source_candidate.is_file():
            return None
    return str(candidate)

header_re = re.compile(r"^\s*(?:\[\[([^\]]+)\]\]|\[([^\]]+)\])\s*(?:#.*)?$")
kv_prefix_re = re.compile(r"^(\s*path\s*=\s*)(.*)$")
eol_re = re.compile(r"(\r?\n)$")
out_lines: list[str] = []
changes: list[tuple[str, str, str]] = []
current_section = ""

for line in original.splitlines(keepends=True):
    eol_match = eol_re.search(line)
    eol = eol_match.group(1) if eol_match else ""
    body = line[: len(line) - len(eol)] if eol else line

    hm = header_re.match(body)
    if hm:
        current_section = (hm.group(1) or hm.group(2)).strip()
        out_lines.append(line)
        continue

    if is_wallpaper_section(current_section):
        km = kv_prefix_re.match(body)
        if km:
            raw_value, trailing = split_toml_value_and_comment(km.group(2))
            try:
                parsed = tomllib.loads(f"v = {raw_value}")["v"]
            except tomllib.TOMLDecodeError:
                parsed = None
            if isinstance(parsed, str):
                remapped = remap_path(parsed)
                if remapped and remapped != parsed:
                    changes.append((current_section, parsed, remapped))
                    out_lines.append(f"{km.group(1)}{json.dumps(remapped, ensure_ascii=False)}{trailing}{eol}")
                    continue
    out_lines.append(line)

if not changes:
    sys.exit(0)

for section, old_path, new_path in changes:
    print(f"  [{section}] {old_path} -> {new_path}")

if not apply_mode:
    sys.exit(0)

candidate_text = "".join(out_lines)
tomllib.loads(candidate_text)

# Atomic rewrite matching bar-style-switch::sanitize_settings so file mode is preserved.
fd, tmp_name = tempfile.mkstemp(prefix=".settings.", dir=str(settings_path.parent))
try:
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(candidate_text)
    os.chmod(tmp_name, settings_path.stat().st_mode & 0o777)
    os.replace(tmp_name, settings_path)
except Exception:
    try:
        os.unlink(tmp_name)
    except OSError:
        pass
    raise
PY
}

links_output="$(discover_stow_links)"
link_count=0
stow_count=0
systemd_wants=()
if [[ -n "$links_output" ]]; then
	link_count="$(printf '%s\n' "$links_output" | wc -l)"
	while IFS=$'\t' read -r kind _link _raw extra; do
		if [[ "$kind" == systemd-wants && -n "$extra" ]]; then
			systemd_wants+=("$extra")
		elif [[ "$kind" == stow ]]; then
			stow_count=$((stow_count + 1))
		fi
	done <<<"$links_output"
fi

printf 'Symlinks de Stow detectados hacia %s: %d\n' "$REPO_ROOT" "$link_count"
if [[ -n "$links_output" ]]; then
	printf '%s\n' "$links_output" | awk -F'\t' '{ printf "  [%s] %s -> %s\n", $1, $2, $3 }'
fi
if ((${#systemd_wants[@]} > 0)); then
	printf 'Habilitaciones systemd de usuario a redirigir tras Chezmoi: %d\n' "${#systemd_wants[@]}"
	for rel_want in "${systemd_wants[@]}"; do
		unit_name="${rel_want##*/}"
		printf '  %s -> %s/systemd/user/%s\n' "$rel_want" "$target_config_home" "$unit_name"
	done
fi

if [[ "$MODE" == --check ]]; then
	wallpaper_preview="$(migrate_noctalia_wallpapers check)"
	if [[ -n "$wallpaper_preview" ]]; then
		printf 'Rutas de fondos de Noctalia a migrar:\n%s\n' "$wallpaper_preview"
	fi
	printf '[OK] Simulación completada sin modificar %s.\n' "$TARGET_HOME"
	exit 0
fi

command -v chezmoi >/dev/null 2>&1 || {
	printf '[ERROR] chezmoi no está instalado. Instálalo primero con Shelly o Pacman.\n' >&2
	exit 1
}

state_dir="$target_state_home/dotfiles"
mkdir -p "$state_dir"
backup_manifest="$state_dir/stow-migration-backup-$(date +%Y%m%d-%H%M%S).tsv"
if [[ -n "$links_output" ]]; then
	(
		umask 077
		awk -F'\t' 'BEGIN { OFS = "\t" } { print $2, $3 }' <<<"$links_output" >"$backup_manifest"
	)
	# Keep systemd *.wants/*.requires links until Chezmoi succeeds so a retry does not lose them.
	while IFS=$'\t' read -r kind link_path _raw_target _extra; do
		[[ "$kind" == stow && -L "$link_path" ]] && unlink -- "$link_path"
	done <<<"$links_output"
	printf '[OK] %d symlinks de Stow desvinculados (manifiesto de %d entradas guardado en %s).\n' \
		"$stow_count" "$link_count" "$backup_manifest"
fi

if [[ ! -f "$target_config_home/dotfiles/host.toml" && -t 0 && -t 1 ]]; then
	printf '[INFO] Falta host.toml; abriendo asistente interactivo antes de aplicar Chezmoi...\n'
	env HOME="$TARGET_HOME" XDG_CONFIG_HOME="$target_config_home" XDG_STATE_HOME="$target_state_home" XDG_DATA_HOME="$target_data_home" \
		python3 "$REPO_ROOT/scripts/dotfiles_host.py" --repo "$REPO_ROOT" configure --interactive
fi

chezmoi_env=(
	HOME="$TARGET_HOME"
	XDG_CONFIG_HOME="$target_config_home"
	XDG_STATE_HOME="$target_state_home"
	XDG_DATA_HOME="$target_data_home"
	DOTFILES_SKIP_PACKAGES="$SKIP_PACKAGES"
	DOTFILES_SKIP_AI="$SKIP_AI"
)
if [[ "$TARGET_HOME" != "$orig_home" ]]; then
	chezmoi_env+=(DOTFILES_SKIP_RELOAD=1)
fi
env "${chezmoi_env[@]}" chezmoi init --source "$REPO_ROOT" --apply

restored_wants=0
if ((${#systemd_wants[@]} > 0)); then
	systemd_user_dir="$target_config_home/systemd/user"
	for rel_want in "${systemd_wants[@]}"; do
		subdir="${rel_want%/*}"
		unit_name="${rel_want##*/}"
		unit_file="$systemd_user_dir/$unit_name"
		if [[ -f "$unit_file" && ! -L "$unit_file" ]]; then
			mkdir -p -- "$systemd_user_dir/$subdir"
			ln -sfn -- "$unit_file" "$systemd_user_dir/$rel_want"
			restored_wants=$((restored_wants + 1))
			printf '[OK] Habilitación systemd restaurada: %s -> %s\n' "$rel_want" "$unit_file"
		else
			if [[ -L "$systemd_user_dir/$rel_want" ]]; then
				unlink -- "$systemd_user_dir/$rel_want"
			fi
			printf '[INFO] Habilitación systemd retirada (unidad no desplegada): %s\n' "$rel_want"
		fi
	done
fi

if ((restored_wants > 0)) && [[ "$TARGET_HOME" == "$orig_home" && "${DOTFILES_SKIP_RELOAD:-0}" != 1 ]]; then
	if command -v systemctl >/dev/null 2>&1 && systemctl --user show-environment >/dev/null 2>&1; then
		systemctl --user daemon-reload || printf '[AVISO] No se pudo recargar systemd de usuario.\n' >&2
	fi
fi

wallpaper_applied="$(migrate_noctalia_wallpapers apply)"
if [[ -n "$wallpaper_applied" ]]; then
	printf '[OK] Rutas de fondos de Noctalia actualizadas:\n%s\n' "$wallpaper_applied"
fi

printf '[OK] Migración a Chezmoi completada.\n'
