#!/usr/bin/env bash
set -euo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
fish_config="$repo_root/home/dot_config/fish/config.fish"
noctalia="$repo_root/home/dot_config/noctalia/config.toml"
productivity="$repo_root/home/dot_config/noctalia/zz-productivity-extra.toml"
common_binds="$repo_root/home/dot_config/hypr/config/user-binds.lua"
timer_service="$repo_root/home/dot_local/share/noctalia/plugins/timer/service.luau"
timer_manifest="$repo_root/home/dot_local/share/noctalia/plugins/timer/plugin.toml"
dap_configs="$repo_root/home/dot_config/nvim/lua/plugins/dap-configs.lua"
sddm_theme="$repo_root/system-etc/sddm/themes/project-atlas/theme.conf"
sddm_qml="$repo_root/system-etc/sddm/themes/project-atlas/Main.qml"
sddm_metadata="$repo_root/system-etc/sddm/themes/project-atlas/metadata.desktop"

python3 - "$noctalia" "$sddm_theme" "$sddm_qml" "$sddm_metadata" <<'PY'
import configparser
import re
import sys
import tomllib
from pathlib import Path

with open(sys.argv[1], "rb") as source:
    config = tomllib.load(source)

bar = config["bar"]["default"]
assert bar["layer"] == "auto"
assert bar["capsule_fill"] == "surface_container"
assert config["shell"]["app_icon_source"] == "window"
assert config["widget"]["media"]["title_scroll"] == "while_playing"
assert config["widget"]["workspaces"]["font_family"] == "JetBrainsMono Nerd Font"
assert bar["concave_edge_corners"] is True
assert bar["contact_shadow"] is True
assert bar["radius_top_left"] == 0 and bar["radius_top_right"] == 0
resources_group = next(g for g in bar["capsule_group"] if g["id"] == "resources")
assert resources_group["accordion"] is True
assert resources_group["accordion_direction"] == "end"
assert config["widget"]["clock"]["capsule_fill"] == "surface_container"
assert config["widget"]["clock"]["color"] == "on_surface"
assert config["shell"]["screen_corners"]["enabled"] is True
assert config["widget"]["tray"]["drawer"] is True
assert config["audio"]["enable_sounds"] is True
assert config["audio"]["sound_volume"] == 0.65
assert "group:resources" in bar["end"]
assert "ai_hub" in bar["end"]
assert "codexbar" not in bar["end"]
assert "screen_recorder" in bar["end"]
assert "localsend" in bar["end"]
assert "timer" in bar["end"]
assert "screen_mirror" not in bar["end"]
assert "dev_pulse" not in bar["end"]
assert config["widget"]["ram"]["stat"] == "ram_pct"
assert config["widget"]["timer"]["type"] == "noctalia/timer:bar"
assert config["widget"]["timer"]["show_idle_on_horizontal"] is False
assert config["widget"]["ai_hub"]["type"] == "noctalia/ai-hub:bar"
assert config["widget"]["localsend"]["type"] == "0rgl/localsend-plus:widget"
assert config["shell"]["clipboard_image_action_command"] == "local-share staged-file {path}"
assert "codexbar" not in config["widget"]
assert all("dev-pulse" not in plugin for plugin in config["plugins"]["enabled"])
assert "noctalia/timer" in config["plugins"]["enabled"]
assert "noctalia/ai-hub" in config["plugins"]["enabled"]
assert "0rgl/localsend-plus" in config["plugins"]["enabled"]
assert "salemsayed/codexbar-meter" not in config["plugins"]["enabled"]
assert "noctalia/notes" in config["plugins"]["enabled"]
ls_settings = config["plugin_settings"]["0rgl/localsend-plus"]
assert ls_settings["auto_accept"] == "favorites"
assert ls_settings["dolphin_menu"] is False
assert ls_settings["terminal_command"] is False
notes = config["plugin_settings"]["noctalia/notes"]
assert notes["notes_dir"] == "~/Documents/Notes"
assert notes["extension"] == "md"
assert config["plugin_settings"]["noctalia/ai-hub"]["refreshIntervalSec"] == 180
assert "salemsayed/codexbar-meter" not in config["plugin_settings"]
assert config["plugins"]["auto_update"] == "none"
assert config["shell"]["avatar_path"].endswith("/avatar.svg")
assert config["widget"]["session"]["color"] == "primary"

session_actions = {
    action["action"]: action for action in config["shell"]["session"]["actions"]
}
assert session_actions["shutdown"]["variant"] == "destructive"
assert all(
    action["variant"] == "primary"
    for name, action in session_actions.items()
    if name != "shutdown"
)

sddm_theme = configparser.ConfigParser(interpolation=None)
sddm_theme.optionxform = str
assert sddm_theme.read(sys.argv[2]) == [sys.argv[2]]
theme = sddm_theme["General"]
assert theme["accent"].lower() != "#ff5b4d"
assert theme["accent"].lower() != theme["danger"].lower()
assert "background" not in theme

def relative_luminance(value):
    assert re.fullmatch(r"#[0-9a-fA-F]{6}", value)
    channels = [int(value[index:index + 2], 16) / 255 for index in (1, 3, 5)]
    linear = [
        channel / 12.92
        if channel <= 0.04045
        else ((channel + 0.055) / 1.055) ** 2.4
        for channel in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

def contrast_ratio(first, second):
    lighter, darker = sorted(
        (relative_luminance(first), relative_luminance(second)), reverse=True
    )
    return (lighter + 0.05) / (darker + 0.05)

assert contrast_ratio(theme["danger"], theme["dangerText"]) >= 4.5

qml = Path(sys.argv[3]).read_text(encoding="utf-8")
config_tokens = set(re.findall(r'config\.stringValue\("([^"]+)"\)', qml))
assert config_tokens <= set(theme)
assert {
    "backgroundTop",
    "backgroundMiddle",
    "backgroundBottom",
    "accent",
    "warning",
    "danger",
    "dangerText",
} <= config_tokens
assert "PROJECT ATLAS" not in qml
assert "AtlasButton" not in qml
assert 'config.stringValue("background")' not in qml
assert "control.danger ? root.danger" in qml
assert "#ff5b4d" not in qml
assert "#b94f70" not in qml
assert "#d86f91" not in qml

sddm_metadata = configparser.ConfigParser(interpolation=None)
assert sddm_metadata.read(sys.argv[4]) == [sys.argv[4]]
metadata = sddm_metadata["SddmGreeterTheme"]
assert metadata["Name"] == "Neutral Login"
assert metadata["Theme-Id"] == "project-atlas"
PY

if command -v noctalia >/dev/null 2>&1; then
	test_root=$(mktemp -d)
	trap 'rm -rf -- "$test_root"' EXIT
	mkdir -p -- "$test_root/home" "$test_root/config/noctalia" \
		"$test_root/state" "$test_root/data" "$test_root/cache"
	cp -- "$noctalia" "$test_root/config/noctalia/config.toml"
	cp -- "$productivity" "$test_root/config/noctalia/zz-productivity-extra.toml"
	merged=$(
		env HOME="$test_root/home" XDG_CONFIG_HOME="$test_root/config" \
			XDG_STATE_HOME="$test_root/state" XDG_DATA_HOME="$test_root/data" \
			XDG_CACHE_HOME="$test_root/cache" noctalia config export merged
	)
	noctalia plugins lint "$repo_root/home/dot_local/share/noctalia/plugins/ai-hub" >/dev/null
	python3 -c '
import sys, tomllib
config = tomllib.loads(sys.stdin.read())
assert "ai_hub" in config["bar"]["default"]["end"]
assert "codexbar" not in config["bar"]["default"]["end"]
assert "noctalia/ai-hub" in config["plugins"]["enabled"]
assert "salemsayed/codexbar-meter" not in config["plugins"]["enabled"]
' <<<"$merged"
else
	printf '%s\n' 'SKIP: merge Noctalia requiere el runtime; los contratos TOML estáticos continúan validados.'
fi

if grep -Fq 'bind(hyper .. " + O",' "$common_binds"; then
	printf '%s\n' 'Hyper+O debe quedar libre.' >&2
	exit 1
fi
grep -Fq 'if status is-interactive; and command -q mise' "$fish_config"
grep -Fq 'bind(hyper .. " + bracketleft", hl.dsp.exec_cmd(noctalia .. "wallpaper-previous")' "$common_binds"
grep -Fq 'bind(hyper .. " + bracketright", hl.dsp.exec_cmd(noctalia .. "wallpaper-next")' "$common_binds"
grep -Fq 'bind(hyper .. " + T", hl.dsp.exec_cmd(noctalia .. "panel-open launcher /appearance")' "$common_binds"
grep -Fq 'bind(hyper .. " + 2", hl.dsp.exec_cmd(noctalia .. "panel-toggle noctalia/notes:panel")' "$common_binds"
grep -Fq 'bind(hyper .. " + A", hl.dsp.exec_cmd("desktop-launcher open timer")' "$common_binds"
grep -Fq 'bind(hyper .. " + Q", hl.dsp.exec_cmd(noctalia .. "panel-toggle session")' "$common_binds"
grep -Fq 'bind(hyper .. " + K", hl.dsp.exec_cmd(noctalia .. "color-pick")' "$common_binds"
grep -Fq 'bind(hyper .. " + X", hl.dsp.exec_cmd("local-share auto")' "$common_binds"
grep -Fq 'hl.dsp.layout("fit expand")' "$common_binds"
grep -Fq 'hl.dsp.layout("consume_or_expel prev")' "$common_binds"
grep -Fq 'hl.dsp.layout("consume_or_expel next")' "$common_binds"
grep -Fq 'panel-toggle control-center' "$common_binds"

python3 - "$repo_root" <<'PY'
import importlib.util
import sys
from pathlib import Path

root = Path(sys.argv[1])
spec = importlib.util.spec_from_file_location("dotfiles_host", root / "scripts/dotfiles_host.py")
module = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(module)
generated = module.generated_hypr({
    "bundles": ["local-ai"],
    "input": {"keyboard_layouts": ["us", "es"], "local_dictation": True},
    "audio": {"cycle": True},
    "workspaces": {},
})
assert 'local-dictation toggle --paste' in generated["user-inputs.lua"]
assert 'cycle-audio-output' not in generated["hardware-binds.lua"]
without_bundle = module.generated_hypr({
    "bundles": [],
    "input": {"keyboard_layouts": ["us", "es"], "local_dictation": True},
    "audio": {},
    "workspaces": {},
})
assert 'local-dictation toggle --paste' not in without_bundle["user-inputs.lua"]
PY

grep -Fq 'noctalia.sound.load(ALARM_NAME, ALARM_PATH' "$timer_service"
grep -Fq 'noctalia.sound.play(ALARM_NAME)' "$timer_service"
grep -Fq 'event == "preview-alarm"' "$timer_service"
grep -Fq '/usr/share/sounds/freedesktop/stereo/alarm-clock-elapsed.oga' "$timer_service"
grep -Fq 'plugin_api = 20' "$timer_manifest"
grep -Fq 'name = "Vite: dev server (Chrome)"' "$dap_configs"
grep -Fq 'runtimeExecutable = chrome ~= "" and chrome or "/usr/bin/google-chrome-stable"' "$dap_configs"

[[ ! -e "$repo_root/home/dot_local/bin/executable_dev-pulse-status" ]]
[[ ! -e "$repo_root/home/dot_local/share/noctalia/plugins/dev-pulse/plugin.toml" ]]

printf '%s\n' 'PASS: barra útil, sesión coherente, login neutral y paneles T/A/[ ]/R estables'
