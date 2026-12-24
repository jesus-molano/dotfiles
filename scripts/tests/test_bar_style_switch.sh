#!/usr/bin/env bash
set -euo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
readonly helper=${1:-"$repo_root/hypr-common/.local/bin/bar-style-switch"}
readonly styles_dir="$repo_root/noctalia/.config/noctalia/bar-styles"
readonly base_config="$repo_root/noctalia/.config/noctalia/config.toml"
test_root=$(mktemp -d)
trap 'rm -rf -- "$test_root"' EXIT

mkdir -p "$test_root/bin" "$test_root/state/noctalia" "$test_root/config/noctalia"
chmod 700 "$test_root/config/noctalia"

cat >"$test_root/bin/noctalia" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
case "$1 $2" in
'msg config-reload')
	printf 'reload\n' >>"$TEST_LOG"
	[[ ${TEST_FAIL_RELOAD:-0} != 1 ]] || exit 1
	;;
*)
	printf 'Noctalia inesperado: %s\n' "$*" >&2
	exit 2
	;;
esac
EOF

cat >"$test_root/bin/hyprctl" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
printf 'hyprctl:%s\n' "$*" >>"$TEST_LOG"
EOF

chmod +x "$test_root/bin/noctalia" "$test_root/bin/hyprctl"

output_toml="$test_root/config/noctalia/zz-bar-style.toml"
settings_toml="$test_root/state/noctalia/settings.toml"

run() {
	PATH="$test_root/bin:$PATH" HOME="$test_root" \
		XDG_CONFIG_HOME="$test_root/config" XDG_STATE_HOME="$test_root/state" \
		BAR_STYLE_DIR="$styles_dir" BAR_STYLE_CATALOG="$styles_dir/catalog.tsv" \
		BAR_STYLE_OUTPUT="$output_toml" BAR_STYLE_SETTINGS="$settings_toml" \
		BAR_STYLE_LOCK_TIMEOUT="${TEST_LOCK_TIMEOUT:-0.1}" \
		BAR_STYLE_HYPRCTL="$test_root/bin/hyprctl" \
		TEST_LOG="$test_root/log" \
		"$helper" "$@"
}

# Seed settings.toml with shadowed keys plus unrelated keys that MUST survive.
cat >"$settings_toml" <<'TOML'
config_version = 20

[bar.default]
margin_edge = 99
radius = 99

[[bar.default.capsule_group]]
id = "old"
members = [ "cpu" ]

[shell]
avatar_path = "/tmp/avatar.png"
font_family = "Old Font"
corner_radius_scale = 0.5

    [shell.screen_corners]
    enabled = false
    size = 0

[theme]
source = "custom"
custom_palette = "ProjectAtlas"

[widget.workspaces]
style = "minimal"

[widget.clock]
format = "{:%H:%M}"

[wallpaper.default]
path = "/tmp/wall.jpg"
TOML

: >"$test_root/log"
[[ $(run current) == concave ]]
list_out=$(run list)
for id in concave monolith notch instrument islands hairline editorial cyberdeck; do
	grep -q "^${id}"$'\t' <<<"$list_out"
done

# Applying a style writes zz-bar-style.toml, preserves 0700 dir mode, sanitizes settings.toml, and reloads ONCE.
[[ $(run apply islands) == islands ]]
[[ $(stat -c '%a' "$test_root/config/noctalia") == '700' ]]
[[ $(<"$test_root/state/dotfiles/bar-style/current") == islands ]]
cmp -s "$styles_dir/islands.toml" "$output_toml"
[[ $(grep -cx 'reload' "$test_root/log") -eq 1 ]]
grep -q 'hyprctl:--batch keyword decoration:rounding 14' "$test_root/log"
grep -q 'dispatch renameworkspace 1 1 ; .*dispatch renameworkspace 8 8' "$test_root/log"

python3 - "$settings_toml" <<'PY'
import sys, tomllib
from pathlib import Path
data = tomllib.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
assert data["config_version"] == 20
assert "bar" not in data
assert data["shell"]["avatar_path"] == "/tmp/avatar.png"
assert "font_family" not in data["shell"]
assert "corner_radius_scale" not in data["shell"]
assert "screen_corners" not in data["shell"]
assert data["theme"]["custom_palette"] == "ProjectAtlas"
assert data["wallpaper"]["default"]["path"] == "/tmp/wall.jpg"
assert "widget" not in data
PY

# Re-applying the same style with clean settings.toml triggers ZERO reloads.
: >"$test_root/log"
[[ $(run apply islands) == islands ]]
[[ $(grep -cx 'reload' "$test_root/log") -eq 0 ]]

# Cycling works cleanly across all 8 styles with 1 reload each.
[[ $(run next) == hairline ]]
grep -q 'dispatch renameworkspace 1 一 ; .*dispatch renameworkspace 8 八' "$test_root/log"
[[ $(run next) == editorial ]]
[[ $(run next) == cyberdeck ]]
grep -q 'dispatch renameworkspace 1 Q ; .*dispatch renameworkspace 8 P' "$test_root/log"
[[ $(run next) == concave ]]
[[ $(run previous) == cyberdeck ]]
[[ $(run apply concave) == concave ]]

# Dry run must not mutate state, output, or invoke noctalia.
: >"$test_root/log"
dry_out=$(run --dry-run apply instrument)
[[ $dry_out == *'instrument.toml'* ]]
[[ $dry_out == *'noctalia msg config-reload'* ]]
[[ $dry_out == *'hyprctl --batch'* ]]
[[ $(<"$test_root/state/dotfiles/bar-style/current") == concave ]]
[[ ! -s "$test_root/log" ]]

# Failed config-reload restores previous zz-bar-style.toml and keeps previous state.
if TEST_FAIL_RELOAD=1 run apply monolith >/dev/null 2>&1; then
	printf '%s\n' 'FAIL: ignoró el fallo de config-reload.' >&2
	exit 1
fi
[[ $(<"$test_root/state/dotfiles/bar-style/current") == concave ]]
cmp -s "$styles_dir/concave.toml" "$output_toml"

# Failed config-reload when no output existed removes the newly written file and restores settings.toml.
rm -f -- "$output_toml"
cat >"$settings_toml" <<'TOML'
config_version = 20

[bar.default]
margin_edge = 42

[theme]
source = "custom"
custom_palette = "ProjectAtlas"
TOML
if TEST_FAIL_RELOAD=1 run apply monolith >/dev/null 2>&1; then
	printf '%s\n' 'FAIL: ignoró el fallo de config-reload sin archivo previo.' >&2
	exit 1
fi
[[ ! -e "$output_toml" ]]
grep -Fq 'margin_edge = 42' "$settings_toml"

if run apply '../islands' >/dev/null 2>&1; then
	printf '%s\n' 'FAIL: aceptó un ID con ruta.' >&2
	exit 1
fi
if run apply unknown >/dev/null 2>&1; then
	printf '%s\n' 'FAIL: aceptó un ID desconocido.' >&2
	exit 1
fi

# Lock contention (including es_ES.UTF-8 decimal locale safety).
exec 8>"$test_root/state/dotfiles/bar-style/lock"
flock 8
if run apply islands >/dev/null 2>&1; then
	printf '%s\n' 'FAIL: no respetó el bloqueo de bar-style-switch.' >&2
	exit 1
fi
if grep -qiE '^es_ES\.utf-?8$' < <(locale -a 2>/dev/null); then
	if LC_ALL='' LC_NUMERIC=es_ES.UTF-8 run apply islands >/dev/null 2>"$test_root/locale-busy.err"; then
		printf '%s\n' 'FAIL: no respetó el bloqueo con LC_NUMERIC=es_ES.UTF-8.' >&2
		exit 1
	fi
	if grep -q 'invalid timeout' "$test_root/locale-busy.err"; then
		printf '%s\n' 'FAIL: flock depende de LC_NUMERIC.' >&2
		exit 1
	fi
fi
flock -u 8

# Validate all 8 TOML fragments merged with base config.toml via noctalia config validate.
if command -v noctalia >/dev/null 2>&1; then
	for style in concave monolith notch instrument islands hairline editorial cyberdeck; do
		val_dir=$(mktemp -d)
		cp -- "$base_config" "$val_dir/config.toml"
		cp -- "$styles_dir/$style.toml" "$val_dir/zz-bar-style.toml"
		if ! out=$(noctalia config validate "$val_dir" 2>&1); then
			rm -rf -- "$val_dir"
			printf 'FAIL: noctalia config validate falló para %s:\n%s\n' "$style" "$out" >&2
			exit 1
		fi
		rm -rf -- "$val_dir"
	done
fi

printf '%s\n' 'PASS: bar-style-switch atómico, 8 estilos TOML, sanitización de settings y rollback'
