#!/usr/bin/env bash
# La capa de IA debe instalarse sola en un HOME vacío, sin el resto de dotfiles.
set -euo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
test_root=$(mktemp -d)
trap 'rm -rf -- "$test_root"' EXIT
export PYTHONDONTWRITEBYTECODE=1
setup="$repo_root/scripts/ai-setup.sh"
home="$test_root/home with spaces"
mkdir -p "$home" "$test_root/bin"

HOME="$home" "$setup" >"$test_root/plan.out" 2>&1
HOME="$home" "$setup" --clients claude >"$test_root/plan-claude.out" 2>&1
[[ -z "$(find "$home" -mindepth 1 -print -quit)" ]] || {
	printf '%s\n' 'FAIL: el modo por defecto no debe escribir.' >&2
	exit 1
}
HOME="$home" "$setup" apply >"$test_root/apply.out" 2>&1
HOME="$home" "$setup" check >"$test_root/check.out" 2>&1
grep -Fq 'Pending: 0' "$test_root/check.out"
for path in .claude/settings.json .gemini/config/hooks.json; do
	[[ -s "$home/$path" ]]
done
[[ ! -e "$home/.codex/config.toml" ]] || {
	printf '%s\n' 'FAIL: el despliegue por defecto no debe activar codex sin pedirlo.' >&2
	exit 1
}
# Con --clients all, Codex sigue disponible y plug-and-play.
HOME="$home" "$setup" apply --clients all >"$test_root/apply-all.out" 2>&1
[[ -s "$home/.codex/config.toml" ]]

# Sin los avisos de escritorio instalados, el hook Stop termina bien y en silencio.
notify=$(jq -r '.hooks.Stop[].hooks[].command | select(contains("claude-notify"))' "$home/.claude/settings.json")
[[ -n "$notify" ]]
[[ -z "$(PATH="$test_root/bin" /bin/sh -c "$notify" 2>&1)" ]]
# Antigravity espera siempre una decisión en el hook Stop.
agy_notify=$(jq -r '.notify.Stop[0].command' "$home/.gemini/config/hooks.json")
[[ "$(PATH="$test_root/bin" /bin/sh -c "$agy_notify")" == '{"decision":"stop"}' ]]
# Con el aviso instalado, el hook lo ejecuta.
printf '%s\n' '#!/bin/sh' 'echo notified' >"$test_root/bin/claude-notify"
chmod +x "$test_root/bin/claude-notify"
[[ "$(PATH="$test_root/bin" /bin/sh -c "$notify")" == notified ]]

printf '%s\n' '#!/bin/sh' 'exit 1' >"$test_root/bin/python3"
chmod +x "$test_root/bin/python3"
if HOME="$home" PATH="$test_root/bin:$PATH" "$setup" check >"$test_root/python.out" 2>&1; then
	printf '%s\n' 'FAIL: aceptó un Python incompatible.' >&2
	exit 1
fi
grep -Fq 'Python 3.11' "$test_root/python.out"
if "$setup" desconocido >/dev/null 2>&1; then
	printf '%s\n' 'FAIL: aceptó un modo desconocido.' >&2
	exit 1
fi

printf '%s\n' 'PASS: la capa de IA se despliega sola en un HOME vacío'
