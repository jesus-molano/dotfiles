#!/usr/bin/env bash
# Despliega solo la capa de IA en cualquier Linux: sin Chezmoi, Stow, Pacman ni
# permisos de administrador. Equivale a ai-setup.ps1 en Windows. Los argumentos
# extra pasan a sync-ai.py (por ejemplo, --clients claude).
set -euo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
mode=${1:-plan}
update=0
case "$mode" in
-*) mode=plan ;; # solo opciones: el modo por defecto no escribe
plan | apply | check | rollback) shift || true ;;
*)
	printf 'Uso: %s [plan|apply|check|rollback] [--update] [opciones de sync-ai.py]\n' "$0" >&2
	exit 2
	;;
esac

extra_args=()
has_mode_flag=0
has_clients_flag=0
while (($#)); do
	case "$1" in
	--update) update=1 ;;
	--interactive | --non-interactive)
		has_mode_flag=1
		extra_args+=("$1")
		;;
	--clients | --clients=*)
		has_clients_flag=1
		extra_args+=("$1")
		if [[ "$1" == --clients && $# -ge 2 ]]; then
			shift
			extra_args+=("$1")
		fi
		;;
	*) extra_args+=("$1") ;;
	esac
	shift
done

if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
	printf '%s\n' 'Se necesita Python 3.11 o posterior como python3.' >&2
	exit 1
fi

if [[ $(uname -s) != Linux ]]; then
	printf '%s\n' 'AVISO: este sistema no está probado; revisa el plan antes de aplicar.' >&2
fi

if ((update)); then
	if [[ -n "$(git -C "$repo_root" status --porcelain)" ]]; then
		printf '%s\n' 'AVISO: el repositorio tiene cambios locales; se omite git pull.' >&2
	else
		git -C "$repo_root" pull --ff-only
	fi
fi

if ((has_clients_flag == 0)); then
	default_clients=claude,antigravity
	if command -v ai-provider >/dev/null 2>&1; then
		default_clients="$(ai-provider clients 2>/dev/null || printf '%s' claude,antigravity)"
	fi
	extra_args=(--clients "$default_clients" "${extra_args[@]}")
fi
if ((has_mode_flag == 0)) && [[ "$mode" == apply && -t 0 && -t 1 ]]; then
	extra_args+=(--interactive)
fi

exec python3 "$repo_root/scripts/sync-ai.py" "$mode" "${extra_args[@]}"
