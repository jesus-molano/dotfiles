#!/usr/bin/env bash
# Suite reproducible para CI: valida contratos que no necesitan hardware,
# sesión gráfica, secretos, paquetes AUR ni acceso administrativo.
set -euo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
cd -- "$repo_root"

run() {
	local label=$1
	shift
	printf '==> %s\n' "$label"
	"$@"
}

mapfile -t shell_files < <(
	# Only the first line identifies an executable script. Skip Go templates
	# (.tmpl), which are rendered and shellchecked separately below.
	git ls-files -z | python3 -c '
import pathlib,re,sys
for name in sys.stdin.buffer.read().split(b"\0"):
    if not name:
        continue
    decoded = name.decode()
    if decoded.endswith(".tmpl"):
        continue
    path=pathlib.Path(decoded)
    if not path.is_file():
        continue
    with path.open("rb") as source:
        first=source.readline()
    if re.match(rb"^#!(?:/usr/bin/env bash|/usr/bin/bash|/bin/bash|/bin/sh)(?:\s|$)", first):
        print(path)
'
)
((${#shell_files[@]})) || {
	printf '%s\n' 'No se encontraron scripts Shell versionados.' >&2
	exit 1
}
run 'Sintaxis y contratos de todos los scripts Shell versionados' \
	shellcheck -x "${shell_files[@]}"
if command -v chezmoi >/dev/null 2>&1; then
	tmp_rendered="$(mktemp -d)"
	trap 'rm -rf -- "$tmp_rendered"' EXIT
	rendered_scripts=()
	for tmpl in home/.chezmoiscripts/*.sh.tmpl; do
		[[ -f "$tmpl" ]] || continue
		out="$tmp_rendered/$(basename -- "${tmpl%.tmpl}")"
		chezmoi execute-template \
			--source "$repo_root" \
			--init \
			--override-data '{"mode":"desktop","bundles":[],"gpu_nvidia":false,"ai_clients":"all","skip_packages":false,"skip_ai":false}' \
			<"$tmpl" >"$out"
		rendered_scripts+=("$out")
	done
	if ((${#rendered_scripts[@]})); then
		run 'Sintaxis de hooks .chezmoiscripts renderizados' \
			shellcheck -x "${rendered_scripts[@]}"
	fi
fi
run 'Sintaxis Python' python3 -c \
	'import ast,pathlib; [ast.parse(path.read_text(encoding="utf-8"), filename=str(path)) for path in pathlib.Path("scripts").rglob("*.py")]'
run 'Sintaxis Fish' fish -n \
	home/dot_config/fish/config.fish \
	home/dot_config/fish/conf.d/*.fish \
	home/dot_config/fish/functions/*.fish
run 'Configuración Zellij' env -u ZELLIJ_CONFIG_FILE ZELLIJ_CONFIG_DIR="$repo_root/home/dot_config/zellij" \
	zellij setup --check
run 'Versioned skills and rendered Codex agents' just skills-check
run 'Adaptadores IA renderizados desde ai/' env PYTHONDONTWRITEBYTECODE=1 \
	python3 scripts/render-ai.py --check
run 'Pruebas Python' env PYTHONDONTWRITEBYTECODE=1 \
	python3 -m unittest discover -s scripts/tests -p 'test_*.py'
run 'Generación de temas terminales y Micro' env PYTHONDONTWRITEBYTECODE=1 \
	python3 scripts/tests/test_terminal_theme_generation.py

mapfile -t shell_tests < <(
	find scripts/tests -maxdepth 1 -type f -name 'test_*.sh' -printf '%f\n' | LC_ALL=C sort
)
((${#shell_tests[@]})) || {
	printf '%s\n' 'No se encontraron pruebas Shell en scripts/tests.' >&2
	exit 1
}
for test in "${shell_tests[@]}"; do
	run "$test" bash "scripts/tests/$test"
done

run 'Whitespace Git' git diff --check
run 'Whitespace del árbol Git en HEAD' \
	git diff --check "$(git hash-object -t tree /dev/null)" HEAD
printf '%s\n' 'CI reproducible completado.'
