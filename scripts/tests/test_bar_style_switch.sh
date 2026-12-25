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

    [shell.panel]
    borders = true
    control_center_placement = "attached"
    wallpaper_placement = "attached"

    [shell.screen_corners]
    enabled = false
    size = 0

[theme]
source = "custom"
custom_palette = "ProjectAtlas"

[widget.special_workspaces]
active_style = "fill"
capsule = true
capsule_radius = 12
max_label_chars = 9

[widget.tray]
capsule = true
drawer = true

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
for id in concave monolith notch instrument islands hairline editorial terrace carbon; do
	grep -q "^${id}"$'\t' <<<"$list_out"
done

# Applying a style writes zz-bar-style.toml, preserves 0700 dir mode, sanitizes settings.toml, persists hyprland.lua, and reloads ONCE.
hypr_state_lua="$test_root/state/dotfiles/bar-style/hyprland.lua"
[[ $(run apply islands) == islands ]]
[[ $(stat -c '%a' "$test_root/config/noctalia") == '700' ]]
[[ $(<"$test_root/state/dotfiles/bar-style/current") == islands ]]
[[ -r $hypr_state_lua ]]
grep -Fq 'style = "islands"' "$hypr_state_lua"
grep -Fq 'rounding = 14' "$hypr_state_lua"
grep -Fq '""' "$hypr_state_lua"
grep -Fq '""' "$hypr_state_lua"
cmp -s "$styles_dir/islands.toml" "$output_toml"
[[ $(grep -cx 'reload' "$test_root/log") -eq 1 ]]
grep -q 'hyprctl:eval hl.config(.*rounding = 14' "$test_root/log"
grep -Fq 'hl.dispatch(hl.dsp.workspace.rename({ workspace = 1, name = "" }))' "$test_root/log"
grep -Fq 'hl.dispatch(hl.dsp.workspace.rename({ workspace = 8, name = "" }))' "$test_root/log"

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
assert data["shell"]["panel"]["borders"] is True
assert "control_center_placement" not in data["shell"]["panel"]
assert "wallpaper_placement" not in data["shell"]["panel"]
assert data["theme"]["custom_palette"] == "ProjectAtlas"
assert data["wallpaper"]["default"]["path"] == "/tmp/wall.jpg"
assert "workspaces" not in data["widget"]
assert "clock" not in data["widget"]
assert data["widget"]["special_workspaces"]["active_style"] == "fill"
for key in ("capsule", "capsule_radius", "capsule_padding", "capsule_min_width", "max_label_chars"):
    assert key not in data["widget"]["special_workspaces"]
assert data["widget"]["tray"]["drawer"] is True
assert "capsule" not in data["widget"]["tray"]
PY

# Re-applying the same style with clean settings.toml triggers ZERO reloads.
: >"$test_root/log"
[[ $(run apply islands) == islands ]]
[[ $(grep -cx 'reload' "$test_root/log") -eq 0 ]]

# Cycling works cleanly across all 8 styles with 1 reload each.
[[ $(run next) == hairline ]]
grep -Fq 'hl.dispatch(hl.dsp.workspace.rename({ workspace = 1, name = "一" }))' "$test_root/log"
grep -Fq 'hl.dispatch(hl.dsp.workspace.rename({ workspace = 8, name = "八" }))' "$test_root/log"
[[ $(run next) == editorial ]]
[[ $(run next) == terrace ]]
grep -Fq 'hl.dispatch(hl.dsp.workspace.rename({ workspace = 1, name = "" }))' "$test_root/log"
grep -Fq 'hl.dispatch(hl.dsp.workspace.rename({ workspace = 8, name = "" }))' "$test_root/log"
[[ $(run next) == carbon ]]
grep -Fq 'hl.dispatch(hl.dsp.workspace.rename({ workspace = 1, name = "SHL" }))' "$test_root/log"
grep -Fq 'hl.dispatch(hl.dsp.workspace.rename({ workspace = 8, name = "SYS" }))' "$test_root/log"
[[ $(run next) == concave ]]
[[ $(run previous) == carbon ]]
[[ $(run apply concave) == concave ]]

# Dry run must not mutate state, output, or invoke noctalia.
: >"$test_root/log"
dry_out=$(run --dry-run apply instrument)
[[ $dry_out == *'instrument.toml'* ]]
[[ $dry_out == *'noctalia msg config-reload'* ]]
[[ $dry_out == *'hyprctl eval'* ]]
[[ $(<"$test_root/state/dotfiles/bar-style/current") == concave ]]
[[ ! -s "$test_root/log" ]]

# Failed config-reload restores previous zz-bar-style.toml and keeps previous state and hyprland.lua.
if TEST_FAIL_RELOAD=1 run apply monolith >/dev/null 2>&1; then
	printf '%s\n' 'FAIL: ignoró el fallo de config-reload.' >&2
	exit 1
fi
[[ $(<"$test_root/state/dotfiles/bar-style/current") == concave ]]
grep -Fq 'style = "concave"' "$hypr_state_lua"
cmp -s "$styles_dir/concave.toml" "$output_toml"

# sync-hypr regenerates a missing hyprland.lua and runs hyprctl eval WITHOUT reloading Noctalia.
rm -f -- "$hypr_state_lua"
: >"$test_root/log"
dry_sync=$(run --dry-run sync-hypr)
[[ $dry_sync == *'hypr-state'* ]]
[[ $dry_sync == *'hyprctl eval'* ]]
[[ ! -e $hypr_state_lua ]]
[[ ! -s "$test_root/log" ]]

[[ $(run sync-hypr) == concave ]]
[[ -r $hypr_state_lua ]]
grep -Fq 'style = "concave"' "$hypr_state_lua"
[[ $(grep -cx 'reload' "$test_root/log") -eq 0 ]]
grep -q 'hyprctl:eval hl.config(' "$test_root/log"

if command -v hyprland >/dev/null 2>&1; then
	verify_home=$(mktemp -d)
	mkdir -p "$verify_home/.local/state/dotfiles/bar-style"
	cp -- "$hypr_state_lua" "$verify_home/.local/state/dotfiles/bar-style/hyprland.lua"
	if ! BAR_STYLE_HYPR_STATE="$verify_home/.local/state/dotfiles/bar-style/hyprland.lua" \
		hyprland --verify-config -c "$repo_root/hypr-common/.config/hypr/hyprland.lua" >/dev/null 2>&1; then
		rm -rf -- "$verify_home"
		printf '%s\n' 'FAIL: hyprland --verify-config rechazó hyprland.lua generado.' >&2
		exit 1
	fi
	rm -rf -- "$verify_home"
fi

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
python3 - "$styles_dir" "$repo_root/noctalia/.local/share/noctalia/plugins" "$base_config" <<'PY'
import sys
import tomllib
from pathlib import Path

styles_dir = Path(sys.argv[1])
plugins_dir = Path(sys.argv[2])
base_ws = tomllib.loads(Path(sys.argv[3]).read_text(encoding="utf-8"))["widget"]["workspaces"]
styles = ["concave", "monolith", "notch", "instrument", "islands", "hairline", "editorial", "terrace", "carbon"]

for style in styles:
    data = tomllib.loads((styles_dir / f"{style}.toml").read_text(encoding="utf-8"))
    bar = data["bar"]["default"]
    panel = data["shell"]["panel"]
    tray = data["widget"]["tray"]
    special = data["widget"]["special_workspaces"]
    ws = data["widget"]["workspaces"]
    effective_ws = {**base_ws, **ws}
    assert ws["style"] != "focus_hint", style
    assert ws["show_icons"] is False, style
    assert ws["show_labels"] is True, style
    assert ws["labels_only_when_occupied"] is False, style
    if effective_ws["style"] == "regular":
        assert effective_ws["occupied_color"] == "secondary", (style, effective_ws["occupied_color"])
        assert effective_ws["empty_color"] == "outline_variant", (style, effective_ws["empty_color"])
    elif effective_ws["style"] == "minimal":
        assert effective_ws["occupied_color"] == "on_surface", (style, effective_ws["occupied_color"])
        assert effective_ws["empty_color"] == "on_surface_variant", (style, effective_ws["empty_color"])
    assert special["max_label_chars"] == 3, style
    if style == "terrace":
        assert bar["background_opacity"] == 0.78, style
        assert bar["compositor_blur"] is True, style
        assert bar["capsule_thickness"] == 0.74, style
        assert panel["control_center_placement"] == "floating", style
        assert panel["wallpaper_placement"] == "floating", style
    elif style == "carbon":
        assert bar["position"] == "bottom", style
        assert bar["background_opacity"] == 0.92, style
        assert bar["compositor_blur"] is True, style
        assert bar["capsule_thickness"] == 0.74, style
        assert panel["control_center_placement"] == "attached", style
        assert panel["wallpaper_placement"] == "attached", style
    else:
        assert bar["capsule_thickness"] == 0.72, style
    if bar["background_opacity"] == 0.0:
        assert panel["control_center_placement"] == "floating", style
        assert panel["wallpaper_placement"] == "floating", style
        grouped = {
            member
            for group in bar.get("capsule_group", [])
            for member in group.get("members", [])
        }
        top_level = bar["start"] + bar["center"] + bar["end"]
        for widget in ("workspaces", "active_window"):
            assert widget not in top_level or widget in grouped, (style, widget)
        if "tray" in top_level:
            assert tray["capsule"] is True, (style, "tray")
    elif style != "terrace":
        assert panel["control_center_placement"] == "attached", style
        assert panel["wallpaper_placement"] == "attached", style
        assert tray["capsule"] is False, (style, "tray")

for plugin in ("ai-hub", "timer"):
    manifest = tomllib.loads((plugins_dir / plugin / "plugin.toml").read_text(encoding="utf-8"))
    for panel_def in manifest.get("panel", []):
        assert panel_def["placement"] == "floating", (plugin, panel_def["id"])
PY

if command -v noctalia >/dev/null 2>&1; then
	for style in concave monolith notch instrument islands hairline editorial terrace carbon; do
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
	for plugin in ai-hub timer; do
		if ! out=$(noctalia plugins lint "$repo_root/noctalia/.local/share/noctalia/plugins/$plugin" 2>&1); then
			printf 'FAIL: noctalia plugins lint falló para %s:\n%s\n' "$plugin" "$out" >&2
			exit 1
		fi
	done
fi

printf '%s\n' 'PASS: bar-style-switch atómico, 9 estilos TOML, sanitización de settings y rollback'
