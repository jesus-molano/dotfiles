#!/usr/bin/env bash
# Despliega solo la capa de IA en cualquier Linux: sin Stow, Pacman ni permisos
# de administrador. Equivale a ai-setup.ps1 en Windows. Los argumentos extra
# pasan a sync-ai.py (por ejemplo, --clients claude).
set -euo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
mode=${1:-plan}
case "$mode" in
-*) mode=plan ;; # solo opciones: el modo por defecto no escribe
plan | apply | check | rollback) shift || true ;;
*)
	printf 'Uso: %s [plan|apply|check|rollback] [opciones de sync-ai.py]\n' "$0" >&2
	exit 2
	;;
esac

if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
	printf '%s\n' 'Se necesita Python 3.11 o posterior como python3.' >&2
	exit 1
fi

if [[ $(uname -s) != Linux ]]; then
	printf '%s\n' 'AVISO: este sistema no está probado; revisa el plan antes de aplicar.' >&2
fi

exec python3 "$repo_root/scripts/sync-ai.py" "$mode" --clients all "$@"
