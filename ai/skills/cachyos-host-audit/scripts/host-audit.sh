#!/usr/bin/env bash
set -euo pipefail

if (($#)); then
	printf 'Uso: %s\n' "$0" >&2
	exit 2
fi

doctor=''
for candidate in "${DOTFILES_DIR:-}" "$HOME/.dotfiles"; do
	[[ -n "$candidate" && -x "$candidate/scripts/doctor.sh" ]] || continue
	doctor="$candidate/scripts/doctor.sh"
	break
done

if [[ -z "$doctor" ]]; then
	printf '%s\n' 'No se encontró scripts/doctor.sh en DOTFILES_DIR ni ~/.dotfiles.' >&2
	printf '%s\n' 'Ejecuta las comprobaciones de references/checklist.md manualmente.' >&2
	exit 1
fi
exec "$doctor" --live-only
