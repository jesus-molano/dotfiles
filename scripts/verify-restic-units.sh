#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
units=(
	"$repo_root"/home/dot_config/systemd/user/restic-*.service
	"$repo_root"/home/dot_config/systemd/user/restic-*.timer
)

output=''
if output="$(systemd-analyze --user verify "${units[@]}" 2>&1)"; then
	exit 0
fi

# En una rama todavía no desplegada systemd resuelve %h contra el HOME real.
# Ignora únicamente la ausencia esperada de nuestros dos ejecutables; cualquier
# otro diagnóstico de sintaxis o dependencia sigue haciendo fallar la prueba.
unexpected="$(grep -Ev \
	'^restic-(backup|maintenance)\.service: Command .*/\.local/bin/(desktop-backup(-maintenance)?|dotfiles-backup(-maintenance)?) is not executable: No such file or directory$' \
	<<<"$output" || true)"
if [[ -z "$unexpected" ]]; then
	exit 0
fi

printf '%s\n' "$unexpected" >&2
exit 1
