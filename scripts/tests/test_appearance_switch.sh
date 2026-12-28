#!/usr/bin/env bash
set -euo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
readonly helper=${1:-"$repo_root/home/dot_local/bin/executable_appearance-switch"}
test_root=$(mktemp -d)
trap 'rm -rf -- "$test_root"' EXIT

mkdir -p "$test_root/bin" "$test_root/state" "$test_root/asset-store" \
	"$test_root/config/noctalia/generated" \
	"$test_root/wallpapers/atlas" "$test_root/wallpapers/dracula" \
	"$test_root/wallpapers/catppuccin" "$test_root/wallpapers/nord"
touch "$test_root/asset-store/atlas-default.png"
ln -s "$test_root/asset-store/atlas-default.png" "$test_root/wallpapers/atlas/default.png"
touch "$test_root/wallpapers/atlas/alternate.jpg" \
	"$test_root/wallpapers/dracula/default.png" "$test_root/wallpapers/dracula/alternate.webp" \
	"$test_root/wallpapers/catppuccin/default.png" "$test_root/wallpapers/catppuccin/alternate.jpg" \
	"$test_root/wallpapers/nord/alternate.png"

cat >"$test_root/catalog.tsv" <<EOF
# id	label	palette_source	palette_name	wallpaper_expected
atlas	Atlas	custom	ProjectAtlas	~/wallpapers/atlas/default.png
dracula	Dracula	builtin	Dracula	~/wallpapers/dracula/default.png
catppuccin	Catppuccin	builtin	Catppuccin	~/wallpapers/catppuccin/default.png
nord	Nord	builtin	Nord	~/wallpapers/nord/missing.png
EOF

cat >"$test_root/bin/noctalia" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
visible=$(readlink -f -- "$TEST_VISIBLE" 2>/dev/null || true)
advance_pending() {
	local pending=$1 live=$2 count=0
	local count_file="$pending.count"
	[[ -f $pending ]] || return 0
	[[ -r $count_file ]] && IFS= read -r count <"$count_file"
	count=$((count + 1))
	if ((count >= 3)); then
		mv -f -- "$pending" "$live"
		rm -f -- "$count_file"
	else
		printf '%s\n' "$count" >"$count_file"
	fi
}
case "$1 $2" in
'msg color-scheme-set')
	printf 'palette:%s:%s:visible=%s\n' "$3" "$4" "$visible" >>"$TEST_LOG"
	[[ ${TEST_FAIL:-} != palette ]] || exit 1
	if [[ ${TEST_ASYNC:-0} == 1 ]]; then
		printf '%s %s\n' "$3" "$4" >"$TEST_SCHEME_FILE.pending"
	else
		printf '%s %s\n' "$3" "$4" >"$TEST_SCHEME_FILE"
	fi
	;;
'msg theme-mode-get')
	if [[ -r $TEST_MODE_FILE ]]; then
		cat "$TEST_MODE_FILE"
	else
		printf '%s\n' 'dark'
	fi
	;;
'msg config-get')
	if [[ ${3:-} == theme.mode ]]; then
		if [[ -r $TEST_MODE_FILE ]]; then
			printf "'%s'\n" "$(<"$TEST_MODE_FILE")"
		else
			printf '%s\n' "'dark'"
		fi
	else
		exit 2
	fi
	;;
'msg theme-mode-set')
	printf 'mode:%s\n' "$3" >>"$TEST_LOG"
	[[ ${TEST_FAIL:-} != mode ]] || exit 1
	printf '%s\n' "$3" >"$TEST_MODE_FILE"
	;;
'msg color-scheme-get')
	advance_pending "$TEST_SCHEME_FILE.pending" "$TEST_SCHEME_FILE"
	if [[ -n ${TEST_SCHEME:-} ]]; then
		printf '%s\n' "$TEST_SCHEME"
	elif [[ -r $TEST_SCHEME_FILE ]]; then
		cat "$TEST_SCHEME_FILE"
	else
		printf '%s\n' 'custom ProjectAtlas'
	fi
	;;
'msg wallpaper-get')
	advance_pending "$TEST_WALLPAPER_FILE.pending" "$TEST_WALLPAPER_FILE"
	if [[ -n ${TEST_CURRENT_WALLPAPER:-} ]]; then
		printf '%s\n' "$TEST_CURRENT_WALLPAPER"
	elif [[ -r $TEST_WALLPAPER_FILE ]]; then
		cat "$TEST_WALLPAPER_FILE"
	else
		printf '%s\n' "$TEST_ROOT/wallpapers/atlas/default.png"
	fi
	;;
'msg wallpaper-set')
	if (($# == 4)); then
		printf 'wallpaper:%s:%s:visible=%s\n' "$3" "$4" "$visible" >>"$TEST_LOG"
		[[ ${TEST_FAIL:-} != wallpaper ]] || exit 1
		printf '%s\n' "$4" >"$TEST_WALLPAPER_FILE"
	else
		printf 'wallpaper:%s:visible=%s\n' "$3" "$visible" >>"$TEST_LOG"
		[[ ${TEST_FAIL:-} != wallpaper ]] || exit 1
		if [[ ${TEST_ASYNC:-0} == 1 ]]; then
			printf '%s\n' "$3" >"$TEST_WALLPAPER_FILE.pending"
		else
			printf '%s\n' "$3" >"$TEST_WALLPAPER_FILE"
		fi
	fi
	;;
'msg templates-apply')
	printf 'templates:visible=%s\n' "$visible" >>"$TEST_LOG"
	[[ ${TEST_FAIL:-} != templates ]] || exit 1
	if [[ -r $TEST_SCHEME_FILE ]]; then
		scheme=$(cat "$TEST_SCHEME_FILE")
	else
		scheme='custom ProjectAtlas'
	fi
	case "$scheme" in
	'custom ProjectAtlas') rendered_id=atlas; primary='#ff5b4d'; surface='#14171c' ;;
	'builtin Dracula') rendered_id=dracula; primary='#bd93f9'; surface='#282a36' ;;
	'builtin Catppuccin') rendered_id=catppuccin; primary='#cba6f7'; surface='#1e1e2e' ;;
	'builtin Nord') rendered_id=nord; primary='#88c0d0'; surface='#2e3440' ;;
	'custom WashiPaper') rendered_id=washi; primary='#b93d25'; surface='#f4f0e8' ;;
	*) exit 3 ;;
	esac
	if [[ ${TEST_BAD_PALETTE:-0} == 1 ]]; then
		printf '{"dark":{"mPrimary":"%s","mSurface":"invalid"}}\n' "$primary" >"$TEST_ACTIVE_PALETTE"
	else
		printf '{"dark":{"mPrimary":"%s","mSurface":"%s"}}\n' \
			"$primary" "$surface" >"$TEST_ACTIVE_PALETTE"
	fi
	printf '%s\n' "$rendered_id" >"$TEST_RENDERED_ID_FILE"
	;;
*) printf 'Noctalia inesperado: %s\n' "$*" >&2; exit 2 ;;
esac
EOF
chmod +x "$test_root/bin/noctalia"

cat >"$test_root/bin/bar-style-switch" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
state_file=${TEST_BAR_STATE_FILE:-/dev/null}
if [[ ${1:-} == current ]]; then
	printf 'bar-style:current\n' >>"$TEST_LOG"
	if [[ -r $state_file ]]; then
		cat "$state_file"
	else
		printf '%s\n' 'concave'
	fi
	exit 0
fi
printf 'bar-style:%s\n' "$*" >>"$TEST_LOG"
[[ ${TEST_FAIL:-} != bar_style ]] || exit 1
if [[ ${1:-} == apply && -n ${2:-} ]]; then
	printf '%s\n' "$2" >"$state_file"
fi
EOF
chmod +x "$test_root/bin/bar-style-switch"

readonly visible="$test_root/state/dotfiles/appearance-switch/visible"
run() {
	PATH="$test_root/bin:$PATH" HOME="$test_root" APPEARANCE_CATALOG="$test_root/catalog.tsv" \
		APPEARANCE_WALLPAPER_ROOT="$test_root/wallpapers" XDG_STATE_HOME="$test_root/state" \
		APPEARANCE_ACTIVE_PALETTE="$test_root/config/noctalia/generated/active-palette.json" \
		BRAVE_POLICY_DIR="$test_root/state/dotfiles/appearance-switch/brave-policies/managed" \
		APPEARANCE_LOCK_TIMEOUT="${TEST_LOCK_TIMEOUT:-0.1}" APPEARANCE_APPLY_TIMEOUT=2 \
		TEST_VISIBLE="$visible" TEST_LOG="$test_root/log" \
		TEST_ROOT="$test_root" TEST_SCHEME_FILE="$test_root/scheme" \
		TEST_MODE_FILE="$test_root/mode" \
		TEST_BAR_STATE_FILE="$test_root/bar-style-state" \
		TEST_WALLPAPER_FILE="$test_root/wallpaper" \
		TEST_ACTIVE_PALETTE="$test_root/config/noctalia/generated/active-palette.json" \
		TEST_RENDERED_ID_FILE="$test_root/state/dotfiles/appearance-switch/rendered" \
		"$helper" "$@"
}

[[ $(run list) == $'atlas\tAtlas\tcustom ProjectAtlas\ndracula\tDracula\tbuiltin Dracula\ncatppuccin\tCatppuccin\tbuiltin Catppuccin\nnord\tNord\tbuiltin Nord' ]]
[[ $(run current) == atlas ]]
[[ $(run prepare) == atlas ]]
[[ $(readlink -f -- "$visible") == "$test_root/wallpapers/atlas" ]]
[[ $(jq -r '.BrowserThemeColor' "$test_root/state/dotfiles/appearance-switch/brave-policies/managed/project-atlas-theme.json") == '#14171c' ]]
: >"$test_root/log"

[[ $(run apply atlas) == atlas ]]
[[ $(<"$test_root/state/dotfiles/appearance-switch/current") == atlas ]]
[[ $(jq -r '.BrowserThemeColor' "$test_root/state/dotfiles/appearance-switch/brave-policies/managed/project-atlas-theme.json") == '#14171c' ]]
[[ $(<"$test_root/log") == \
	$'palette:custom:ProjectAtlas:visible='"$test_root"$'/wallpapers/atlas\nwallpaper:'"$test_root"$'/wallpapers/atlas/default.png:visible='"$test_root"$'/wallpapers/atlas\ntemplates:visible='"$test_root"$'/wallpapers/atlas' ]]

[[ $(run next) == dracula ]]
[[ $(<"$test_root/state/dotfiles/appearance-switch/current") == dracula ]]
[[ $(jq -r '.BrowserThemeColor' "$test_root/state/dotfiles/appearance-switch/brave-policies/managed/project-atlas-theme.json") == '#282a36' ]]
[[ $(readlink -f -- "$visible") == "$test_root/wallpapers/dracula" ]]
[[ $(run previous) == atlas ]]
[[ $(readlink -f -- "$visible") == "$test_root/wallpapers/atlas" ]]

# Un color inválido también revierte Noctalia y conserva la política anterior.
if TEST_BAD_PALETTE=1 run apply dracula >/dev/null 2>&1; then
	printf '%s\n' 'FAIL: ignoró una paleta inválida para Brave.' >&2
	exit 1
fi
[[ $(<"$test_root/state/dotfiles/appearance-switch/current") == atlas ]]
[[ $(<"$test_root/scheme") == 'custom ProjectAtlas' ]]
[[ $(jq -r '.BrowserThemeColor' "$test_root/state/dotfiles/appearance-switch/brave-policies/managed/project-atlas-theme.json") == '#14171c' ]]
[[ $(readlink -f -- "$visible") == "$test_root/wallpapers/atlas" ]]

# Recuerda el último fondo elegido con `/wall` y lo restaura al volver al tema.
printf '%s\n' "$visible/alternate.jpg" >"$test_root/wallpaper"
[[ $(TEST_ASYNC=1 run apply dracula) == dracula ]]
[[ $(<"$test_root/state/dotfiles/appearance-switch/last/atlas") == alternate.jpg ]]
[[ $(run apply atlas) == atlas ]]
[[ $(<"$test_root/wallpaper") == "$test_root/wallpapers/atlas/alternate.jpg" ]]

# Dos rotaciones rápidas esperan el lock y avanzan dos posiciones, no repiten.
TEST_ASYNC=1 TEST_LOCK_TIMEOUT=3 run next >"$test_root/next-1" &
next_pid_1=$!
TEST_ASYNC=1 TEST_LOCK_TIMEOUT=3 run next >"$test_root/next-2" &
next_pid_2=$!
wait "$next_pid_1" "$next_pid_2"
[[ $(<"$test_root/state/dotfiles/appearance-switch/current") == catppuccin ]]
[[ $(<"$test_root/scheme") == 'builtin Catppuccin' ]]
[[ $(run apply atlas) == atlas ]]

# Si desaparece el default configurado, usa el primer raster disponible. Esto
# permite editar las carpetas de fondos sin romper la rotación de temas.
[[ $(run apply nord) == nord ]]
[[ $(<"$test_root/wallpaper") == "$test_root/wallpapers/nord/alternate.png" ]]
[[ $(run apply atlas) == atlas ]]

# Un fallo de Noctalia restaura el conjunto visible y no cambia el estado propio.
if TEST_FAIL=wallpaper run apply dracula >/dev/null 2>&1; then
	printf '%s\n' 'FAIL: ignoró el fallo de wallpaper-set.' >&2
	exit 1
fi
[[ $(<"$test_root/state/dotfiles/appearance-switch/current") == atlas ]]
[[ $(jq -r '.BrowserThemeColor' "$test_root/state/dotfiles/appearance-switch/brave-policies/managed/project-atlas-theme.json") == '#14171c' ]]
[[ $(readlink -f -- "$visible") == "$test_root/wallpapers/atlas" ]]

# Prueba de modo claro (light) y estilo de barra coordinado + --keep-bar-style + rollback.
mkdir -p "$test_root/wallpapers/washi"
touch "$test_root/wallpapers/washi/default.png"
printf '%s\n' $'washi\tWashi Paper\tcustom\tWashiPaper\t-\tlight\thairline' >>"$test_root/catalog.tsv"
: >"$test_root/log"
[[ $(run apply washi) == washi ]]
[[ $(<"$test_root/mode") == light ]]
grep -Fxq 'mode:light' "$test_root/log"
grep -Fxq 'bar-style:apply hairline' "$test_root/log"
[[ $(jq -r '.BrowserThemeColor' "$test_root/state/dotfiles/appearance-switch/brave-policies/managed/project-atlas-theme.json") == '#f4f0e8' ]]

: >"$test_root/log"
[[ $(run --keep-bar-style apply atlas) == atlas ]]
[[ $(<"$test_root/mode") == dark ]]
grep -Fxq 'mode:dark' "$test_root/log"
if grep -q '^bar-style:' "$test_root/log"; then
	printf '%s\n' 'FAIL: --keep-bar-style no omitió bar-style-switch.' >&2
	exit 1
fi

if TEST_FAIL=bar_style run apply washi >/dev/null 2>&1; then
	printf '%s\n' 'FAIL: ignoró el fallo de bar-style-switch.' >&2
	exit 1
fi
[[ $(<"$test_root/mode") == dark ]]
[[ $(<"$test_root/scheme") == 'custom ProjectAtlas' ]]
[[ $(<"$test_root/state/dotfiles/appearance-switch/current") == atlas ]]
[[ $(jq -r '.BrowserThemeColor' "$test_root/state/dotfiles/appearance-switch/brave-policies/managed/project-atlas-theme.json") == '#14171c' ]]

# Si falla Brave después de aplicar bar-style-switch, también se revierte el estilo de barra.
printf '%s\n' 'concave' >"$test_root/bar-style-state"
: >"$test_root/log"
if TEST_BAD_PALETTE=1 run apply washi >/dev/null 2>&1; then
	printf '%s\n' 'FAIL: ignoró una paleta inválida tras aplicar bar-style-switch.' >&2
	exit 1
fi
[[ $(<"$test_root/mode") == dark ]]
[[ $(<"$test_root/scheme") == 'custom ProjectAtlas' ]]
[[ $(<"$test_root/bar-style-state") == concave ]]
grep -Fxq 'bar-style:apply hairline' "$test_root/log"
grep -Fxq 'bar-style:apply concave' "$test_root/log"
[[ $(jq -r '.BrowserThemeColor' "$test_root/state/dotfiles/appearance-switch/brave-policies/managed/project-atlas-theme.json") == '#14171c' ]]

# Restaurar catálogo temporal para las pruebas siguientes.
sed -i '/^washi	/d' "$test_root/catalog.tsv"

# La simulación muestra el conjunto que usaría sin tocar el enlace ni el estado.
dry_run=$(run --dry-run apply dracula)
[[ $dry_run == *"visible $visible -> $test_root/wallpapers/dracula"* ]]
[[ $dry_run == *'color-scheme-set builtin Dracula'* ]]
[[ $dry_run == *'wallpaper-set'* ]]
[[ $dry_run == *'BrowserThemeColor'* ]]
[[ $(<"$test_root/state/dotfiles/appearance-switch/current") == atlas ]]
[[ $(readlink -f -- "$visible") == "$test_root/wallpapers/atlas" ]]

[[ $(TEST_SCHEME='builtin Dracula' run current) == dracula ]]
if TEST_SCHEME='custom Unknown' run current >/dev/null 2>&1; then
	printf '%s\n' 'FAIL: una paleta viva desconocida reutilizó estado obsoleto.' >&2
	exit 1
fi

rm -f -- "$test_root/state/dotfiles/appearance-switch/rendered"
run template-ready
[[ $(<"$test_root/state/dotfiles/appearance-switch/rendered") == atlas ]]

# prepare repara rutas obsoletas de noctalia-themes en settings.toml y en vivo sin pisar fondos personalizados.
mkdir -p "$test_root/state/noctalia"
touch "$test_root/custom.png"
printf '{"dark":{"mPrimary":"#ff5b4d","mSurface":"#14171c"}}\n' \
	>"$test_root/config/noctalia/generated/active-palette.json"
cat >"$test_root/state/noctalia/settings.toml" <<EOF
[wallpaper.default]
path = "/old/repo/noctalia/.local/share/wallpapers/noctalia-themes/atlas/alternate.jpg"

[wallpaper.last]
path = "/old/repo/noctalia/.local/share/wallpapers/noctalia-themes/atlas/gone.jpg"

[wallpaper.monitors.M-STALE]
path = "/old/repo/noctalia/.local/share/wallpapers/noctalia-themes/atlas/alternate.jpg"

[wallpaper.monitors.M-CUSTOM]
path = "$test_root/custom.png"

[wallpaper.monitors.M-MISSING-CUSTOM]
path = "/tmp/custom-missing.png"

[wallpaper.monitors.M-TILDE]
path = "~/wallpapers/atlas/alternate.jpg"
EOF
chmod 600 "$test_root/state/noctalia/settings.toml"

dry_repair=$(APPEARANCE_SETTINGS_PATH="$test_root/state/noctalia/settings.toml" \
	TEST_CURRENT_WALLPAPER="/old/repo/noctalia/.local/share/wallpapers/noctalia-themes/atlas/alternate.jpg" \
	run --dry-run prepare)
[[ $dry_repair == *'repair [wallpaper.default]'* ]]
[[ $dry_repair == *'repair [wallpaper.last]'* ]]
[[ $dry_repair == *'repair [wallpaper.monitors.M-STALE]'* ]]
[[ $dry_repair == *"noctalia msg wallpaper-set M-STALE $test_root/wallpapers/atlas/alternate.jpg"* ]]
if grep -Fq "noctalia msg wallpaper-set $test_root/wallpapers/atlas/alternate.jpg" <<<"$dry_repair"; then
	printf '%s\n' 'FAIL: --dry-run prepare propuso wallpaper-set global con un monitor personalizado.' >&2
	exit 1
fi
grep -Fq '/old/repo/noctalia/.local/share/wallpapers/noctalia-themes/atlas/alternate.jpg' "$test_root/state/noctalia/settings.toml"

: >"$test_root/log"
[[ $(APPEARANCE_SETTINGS_PATH="$test_root/state/noctalia/settings.toml" \
	TEST_CURRENT_WALLPAPER="/old/repo/noctalia/.local/share/wallpapers/noctalia-themes/atlas/alternate.jpg" \
	run prepare) == atlas ]]
[[ $(stat -c '%a' "$test_root/state/noctalia/settings.toml") == 600 ]]
python3 - "$test_root/state/noctalia/settings.toml" "$test_root/wallpapers/atlas/alternate.jpg" "$test_root/custom.png" <<'PY'
import sys
import tomllib
from pathlib import Path

data = tomllib.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
assert data["wallpaper"]["default"]["path"] == sys.argv[2]
assert data["wallpaper"]["last"]["path"] == sys.argv[2]
assert data["wallpaper"]["monitors"]["M-STALE"]["path"] == sys.argv[2]
assert data["wallpaper"]["monitors"]["M-CUSTOM"]["path"] == sys.argv[3]
assert data["wallpaper"]["monitors"]["M-MISSING-CUSTOM"]["path"] == "/tmp/custom-missing.png"
assert data["wallpaper"]["monitors"]["M-TILDE"]["path"] == "~/wallpapers/atlas/alternate.jpg"
PY
grep -Fxq "wallpaper:M-STALE:$test_root/wallpapers/atlas/alternate.jpg:visible=$test_root/wallpapers/atlas" "$test_root/log"
if grep -Fxq "wallpaper:$test_root/wallpapers/atlas/alternate.jpg:visible=$test_root/wallpapers/atlas" "$test_root/log"; then
	printf '%s\n' 'FAIL: prepare llamó wallpaper-set global con monitores personalizados.' >&2
	exit 1
fi

# Sin settings.toml, un fondo activo obsoleto de noctalia-themes sí se repara globalmente.
rm -f -- "$test_root/state/noctalia/settings.toml"
: >"$test_root/log"
[[ $(APPEARANCE_SETTINGS_PATH="$test_root/state/noctalia/settings.toml" \
	TEST_CURRENT_WALLPAPER="/old/repo/noctalia/.local/share/wallpapers/noctalia-themes/atlas/alternate.jpg" \
	run prepare) == atlas ]]
grep -Fxq "wallpaper:$test_root/wallpapers/atlas/alternate.jpg:visible=$test_root/wallpapers/atlas" "$test_root/log"

# Un settings.toml inválido emite aviso pero no aborta prepare.
printf '%s\n' '[wallpaper.default' >"$test_root/state/noctalia/settings.toml"
[[ $(APPEARANCE_SETTINGS_PATH="$test_root/state/noctalia/settings.toml" \
	run prepare 2>"$test_root/bad-toml.err") == atlas ]]
grep -Fq 'warning' "$test_root/bad-toml.err"
rm -f -- "$test_root/state/noctalia/settings.toml" "$test_root/custom.png" "$test_root/bad-toml.err"

if run apply '../dracula' >/dev/null 2>&1; then
	printf '%s\n' 'FAIL: aceptó un ID con ruta.' >&2
	exit 1
fi
if run apply unknown >/dev/null 2>&1; then
	printf '%s\n' 'FAIL: aceptó un ID desconocido.' >&2
	exit 1
fi

# El bloqueo compartido evita que dos cambios se intercalen.
exec 8>"$test_root/state/dotfiles/appearance-switch/lock"
flock 8
if run apply dracula >/dev/null 2>&1; then
	printf '%s\n' 'FAIL: no respetó el bloqueo de apariencia.' >&2
	exit 1
fi
# Con coma decimal en LC_NUMERIC, flock debe seguir aceptando un plazo fraccionario.
if grep -qiE '^es_ES\.utf-?8$' < <(locale -a 2>/dev/null); then
	if LC_ALL='' LC_NUMERIC=es_ES.UTF-8 run apply dracula >/dev/null 2>"$test_root/locale-busy.err"; then
		printf '%s\n' 'FAIL: no respetó el bloqueo con LC_NUMERIC=es_ES.UTF-8.' >&2
		exit 1
	fi
	if grep -q 'invalid timeout' "$test_root/locale-busy.err"; then
		printf '%s\n' 'FAIL: flock depende de LC_NUMERIC.' >&2
		exit 1
	fi
	flock -u 8
	LC_ALL='' LC_NUMERIC=es_ES.UTF-8 run apply atlas >/dev/null
else
	flock -u 8
fi

python3 - "$repo_root" <<'PY'
import csv
import json
from pathlib import Path
import re
import sys
import tomllib

root = Path(sys.argv[1])
asset_root = root / 'home/dot_local/share/wallpapers/noctalia-themes'
catalog_path = root / 'home/dot_config/noctalia/appearances/catalog.tsv'
config_path = root / 'home/dot_config/noctalia/config.toml'
sources_path = asset_root / 'SOURCES.md'
with catalog_path.open(encoding='utf-8', newline='') as source:
    catalog = [row for row in csv.reader(source, delimiter='\t') if row and not row[0].startswith('#')]
with config_path.open('rb') as source:
    config = tomllib.load(source)
wallpaper_config = config['wallpaper']
ready_template = config['theme']['templates']['user']['appearance_ready']
assert ready_template['index'] == 10000
assert ready_template['output_path'] == '$XDG_STATE_HOME/dotfiles/appearance-switch/rendered-theme.json'
assert ready_template['post_hook'].endswith('/appearance-switch template-ready')
assert (root / 'home/dot_config/noctalia/templates/appearance-ready.json').is_file()

assert wallpaper_config['directory'].endswith('/.local/state/dotfiles/appearance-switch/visible')
assert len(catalog) == 9
assert len({row[6] for row in catalog}) == 9, 'cada escena debe usar un estilo de barra único'
assert 'favorite' not in wallpaper_config

def relative_luminance(value):
    assert re.fullmatch(r'#[0-9a-f]{6}', value)
    channels = [int(value[index:index + 2], 16) / 255 for index in (1, 3, 5)]
    linear = [
        channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
        for channel in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

def contrast_ratio(first, second):
    lighter, darker = sorted((relative_luminance(first), relative_luminance(second)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)

with (root / 'home/dot_config/noctalia/palettes/ProjectAtlas.json').open(encoding='utf-8') as source:
    atlas_term = json.load(source)['dark']['terminal']
for ansi in ('red', 'green', 'yellow', 'blue', 'magenta', 'cyan'):
    assert atlas_term['bright'][ansi] != atlas_term['normal'][ansi], f'ProjectAtlas bright.{ansi} debe distinguirse'

for custom_name in ('FieldInstrument', 'MeridianIslands', 'SumiInk', 'WashiPaper', 'JadeTerrace', 'KuroiCarbon'):
    with (root / f'home/dot_config/noctalia/palettes/{custom_name}.json').open(encoding='utf-8') as source:
        payload = json.load(source)
    for variant in ('dark', 'light'):
        block = payload[variant]
        for fg_key, bg_key in (
            ('mOnPrimary', 'mPrimary'),
            ('mOnSecondary', 'mSecondary'),
            ('mOnTertiary', 'mTertiary'),
            ('mOnError', 'mError'),
            ('mOnSurface', 'mSurface'),
            ('mOnSurfaceVariant', 'mSurface'),
            ('mOnSurface', 'mSurfaceVariant'),
            ('mOnSurfaceVariant', 'mSurfaceVariant'),
            ('mOnHover', 'mHover'),
            ('mPrimary', 'mSurface'),
        ):
            ratio = contrast_ratio(block[fg_key], block[bg_key])
            assert ratio >= 4.5, f'{custom_name}.{variant} {fg_key}/{bg_key} contraste bajo: {ratio:.2f}'
    assert relative_luminance(payload['light']['mSurface']) > 0.5
    assert relative_luminance(payload['dark']['mSurface']) < 0.2

with (root / 'home/dot_config/noctalia/palettes/ObsidianAmber.json').open(encoding='utf-8') as source:
    obsidian_amber = json.load(source)['dark']
assert obsidian_amber['mPrimary'] == '#ffc857'
assert obsidian_amber['mSecondary'] == '#ff9f1c'
assert obsidian_amber['mSurface'] == '#0a0907'
assert obsidian_amber['terminal']['background'] == '#070604'

with (root / 'home/dot_config/noctalia/palettes/ViceAfterglow.json').open(encoding='utf-8') as source:
    vice_afterglow = json.load(source)['dark']
assert vice_afterglow['mPrimary'] == '#f77e9c'
assert vice_afterglow['mSecondary'] == '#9b89f5'
assert vice_afterglow['mTertiary'] == '#ffdf80'
assert vice_afterglow['mSurface'] == '#0c0d1b'
assert vice_afterglow['terminal']['background'] == '#070810'
official_gta_vi_css_colors = {
    '#070810', '#0c0d1b', '#111222', '#18182d', '#1f1f38', '#252644',
    '#2f2e52', '#433f6a', '#5a5589', '#799fec', '#89f5e3', '#9b89f5',
    '#d263e9', '#e963c7', '#f4717c', '#f77e9c', '#fc97b1', '#fdfbff',
    '#ffdf80',
}

def collect_hex_colors(value):
    if isinstance(value, dict):
        return {color for child in value.values() for color in collect_hex_colors(child)}
    if isinstance(value, str) and re.fullmatch(r'#[0-9a-f]{6}', value):
        return {value}
    return set()

assert collect_hex_colors(vice_afterglow) <= official_gta_vi_css_colors

for row in catalog:
    assert len(row) == 7, f'esperaba 7 columnas en {row}'
    scene_id, _label, palette_source, palette_name, wallpaper, theme_mode, bar_style = row
    assert theme_mode in {'dark', 'light'}, f'{scene_id}: modo inválido {theme_mode}'
    assert bar_style in {'concave', 'monolith', 'notch', 'instrument', 'islands', 'hairline', 'editorial', 'terrace', 'carbon'}, f'{scene_id}: estilo inválido {bar_style}'
    theme_dir = asset_root / scene_id
    assert wallpaper == '-', f'{scene_id}: el default debe resolverse desde la carpeta'
    rasters = [path for path in theme_dir.iterdir() if path.suffix.lower() in {'.png', '.jpg', '.jpeg', '.webp'}]
    assert len(rasters) >= 3, f'{scene_id}: esperaba al menos 3 fondos, hay {len(rasters)}'

actual_assets = {
    str(path.relative_to(asset_root))
    for path in asset_root.glob('*/*')
    if path.suffix.lower() in {'.png', '.jpg', '.jpeg', '.webp'}
}
scene_pattern = '|'.join(re.escape(row[0]) for row in catalog)
documented_assets = set(re.findall(
    rf'`((?:{scene_pattern})/[^`]+\.(?:png|jpe?g|webp))`',
    sources_path.read_text(encoding='utf-8'),
    flags=re.IGNORECASE,
))
assert documented_assets == actual_assets, (
    f'fuentes desincronizadas: faltan={actual_assets - documented_assets}, '
    f'sobran={documented_assets - actual_assets}'
)

PY

printf '%s\n' 'PASS: colecciones, último fondo, espera asíncrona, bloqueo y rollback de enlace'
