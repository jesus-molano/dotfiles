#!/usr/bin/env bash
# Auditoría portable: composición base, capabilities y bundles, sin perfiles.
# shellcheck disable=SC2015 # Los helpers ok/info/warn/fail siempre devuelven cero.
set -uo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
mode=all
case "${1:-}" in
'') ;;
--config-only) mode=config ;;
--live-only) mode=live ;;
*) printf 'Usage: %s [--config-only|--live-only]\n' "$0" >&2; exit 2 ;;
esac

failures=0
warnings=0
ok() { printf '✓ %s\n' "$1"; }
info() { printf '· %s\n' "$1"; }
warn() { printf '! %s\n' "$1"; warnings=$((warnings + 1)); }
fail() { printf '✗ %s\n' "$1" >&2; failures=$((failures + 1)); }
check_command() { command -v "$2" >/dev/null 2>&1 && ok "$1" || fail "$1"; }
check() {
  local label=$1 output
  shift
  if output="$("$@" 2>&1)"; then ok "$label"; else printf '%s\n' "$output" >&2; fail "$label"; fi
}

plan_json=$(python3 "$repo_root/scripts/dotfiles_host.py" show --safe-defaults 2>&1) || {
  printf '%s\n' "$plan_json" >&2
  fail 'Could not resolve local composition'
  plan_json='{}'
}
has() {
  grep -qx yes < <(python3 -c 'import json,sys; print("yes" if sys.argv[2] in json.load(sys.stdin).get(sys.argv[1], []) else "no")' "$1" "$2" <<<"$plan_json" 2>/dev/null)
}
bundle_packages() {
  awk -F, -v scope="bundle:$1" '$1 == scope { print $3 }' "$repo_root/packages.csv"
}
check_bundle_packages() {
  local bundle=$1 package
  if ! has bundles "$bundle"; then info "Bundle $bundle not selected"; return; fi
  while IFS= read -r package; do
    [[ -n "$package" ]] || continue
    pacman -Qq "$package" >/dev/null 2>&1 && ok "$bundle: $package installed" || fail "$bundle selected: missing $package"
  done < <(bundle_packages "$bundle")
}
check_minimum_versions() {
  local package minimum stable_minimum source version floor comparison
  command -v pacman >/dev/null 2>&1 || { fail 'pacman is not available to check versions'; return; }
  command -v vercmp >/dev/null 2>&1 || { fail 'vercmp is not available to check versions'; return; }
  while IFS=$'\t' read -r package minimum stable_minimum source; do
    [[ -n "$package" ]] || continue
    version=$(pacman -Q "$package" 2>/dev/null | awk 'NR == 1 { print $2 }')
    if [[ -z "$version" ]]; then
      fail "Missing compatible runtime: $package >= $minimum ($source)"
      continue
    fi
    floor=$minimum
    if [[ "$stable_minimum" != - && "$version" != *_beta.* ]]; then
      floor=$stable_minimum
    fi
    comparison=$(vercmp "$version" "$floor")
    if [[ "$comparison" =~ ^-?[0-9]+$ ]] && ((comparison >= 0)); then
      ok "$package $version >= $floor"
    else
      fail "$package $version is below minimum $floor"
    fi
  done < <(python3 -c '
import json, sys
for package, item in sorted(json.load(sys.stdin).get("compatibility", {}).get("packages", {}).items()):
    print(package, item["minimum"], item.get("stable_minimum", "-"), item["source"], sep="\t")
' <<<"$plan_json")
}
check_snapshot() {
  local snapshot="${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles/hardware/capabilities.json" current
  [[ -f "$snapshot" ]] || { info 'No previous hardware snapshot'; return; }
  current=$(python3 "$repo_root/scripts/dotfiles_host.py" detect 2>/dev/null || true)
  [[ -n "$current" ]] || { warn 'Could not refresh hardware detection'; return; }
  if python3 - "$snapshot" "$current" <<'PY'
import json, sys
old = json.load(open(sys.argv[1], encoding="utf-8"))
new = json.loads(sys.argv[2])
keys = ("gpu_vendors", "monitors", "has_internal_panel", "backlights", "batteries", "pipewire")
raise SystemExit(0 if all(old.get(key) == new.get(key) for key in keys) else 1)
PY
  then ok 'Hardware matches last snapshot'
  else warn 'Hardware changed since snapshot; run dotf host refresh before applying preferences'
  fi
}
check_backup() {
  if ! has bundles backup; then info 'Bundle backup not selected'; return; fi
  check_command 'Restic available for backup' restic
  check_command 'rclone available for backup' rclone
  systemctl --user is-enabled --quiet restic-backup.timer restic-maintenance.timer 2>/dev/null && ok 'Restic timers enabled' || info 'Restic timers not enabled'
}
check_android() {
  if "$repo_root/home/dot_local/bin/executable_android-sdk-check" >/dev/null 2>&1; then
    ok 'Android CLI SDK and emulator available'
  else
    warn 'External Android SDK incomplete; run just android-check'
  fi
}
check_base_workflows() {
	check 'Alt/Hyper keyboard and Kanata contract' "$repo_root/scripts/tests/test_keyboard_contract.sh"
	check 'Portable Hyprland fallback' "$repo_root/scripts/tests/test_hypr_host_fallback.sh"
	check 'Host resolution and generation' env PYTHONDONTWRITEBYTECODE=1 python "$repo_root/scripts/tests/test_dotfiles_host.py"
	check 'Minimum versions without pins' "$repo_root/scripts/tests/test_runtime_compatibility.sh"
	check 'Profileless dotf CLI' "$repo_root/scripts/tests/test_dotf_function.sh"
	check 'Hermetic Chezmoi apply' "$repo_root/scripts/tests/test_chezmoi_apply.sh"
	check 'Portable surface and keybinds' "$repo_root/scripts/tests/test_desktop_surface.sh"
  check 'OCR capture to context' "$repo_root/scripts/tests/test_capture_context.sh"
  check 'Reversible focus and demo mode' "$repo_root/scripts/tests/test_desktop_focus_mode.sh"
  check 'Local launcher actions' "$repo_root/scripts/tests/test_desktop_launcher_commands.sh"
  check 'LocalSend sharing' "$repo_root/scripts/tests/test_local_share.sh"
  check 'Media launcher' "$repo_root/scripts/tests/test_desktop_launcher_media.sh"
  check 'Default browser (Google Chrome)' "$repo_root/scripts/tests/test_brave_browser_contract.sh"
  check 'Dynamic Brave policy' "$repo_root/scripts/tests/test_setup_brave_theme_policy.sh"
  check 'Typing practice' "$repo_root/scripts/tests/test_desktop_launcher_typing.sh"
  check 'Coordinated appearances' "$repo_root/scripts/tests/test_appearance_switch.sh"
  check 'Dynamic Thunderbird theme' "$repo_root/scripts/tests/test_thunderbird_theme.sh"
  check 'Generated terminal themes' env PYTHONDONTWRITEBYTECODE=1 python "$repo_root/scripts/tests/test_terminal_theme_generation.py"
  check 'Startup wallpaper collection' "$repo_root/scripts/tests/test_start_noctalia_ready.sh"
  check 'Single-instance 1Password startup' "$repo_root/scripts/tests/test_ensure_1password_tray.sh"
  check 'ChatGPT background launch' "$repo_root/scripts/tests/test_chatgpt_background.sh"
  check 'Capture toolbox' "$repo_root/scripts/tests/test_capture_toolbox.sh"
  check 'Demo Studio' "$repo_root/scripts/tests/test_demo_studio.sh"
  check 'Development ports' "$repo_root/scripts/tests/test_dev_ports.sh"
  check 'Crash context' "$repo_root/scripts/tests/test_crash_context.sh"
  check 'Window widths' "$repo_root/scripts/tests/test_window_width.sh"
  check 'Reversible direct scanout' "$repo_root/scripts/tests/test_direct_scanout_toggle.sh"
  check 'Kanata' kanata --check -c "$repo_root/home/dot_config/kanata/config.kbd"
}
check_optional_config() {
  if has bundles gaming-core; then
    check 'Gaming session without notifications' "$repo_root/scripts/tests/test_game_run_dnd.sh"
  else info 'gaming-core checks not selected'; fi
  if has bundles gaming-launchers; then
    check 'Noctalia gaming' noctalia config validate "$repo_root/home/dot_config/noctalia/gaming.toml"
    check 'Bundle-aware gaming launcher' "$repo_root/scripts/tests/test_gaming_launcher.sh"
  else info 'gaming-launchers checks not selected'; fi
  if has bundles gaming-tools; then
    check 'Gaming benchmark reports' "$repo_root/scripts/tests/test_game_bench_report.sh"
  else info 'gaming-tools checks not selected'; fi
  if has bundles backup; then
    check 'Restic units' "$repo_root/scripts/verify-restic-units.sh"
    check 'Portable backup' "$repo_root/scripts/tests/test_backup_portable.sh"
  else info 'backup checks not selected'; fi
  check 'Generic audio actions' "$repo_root/scripts/tests/test_cycle_desktop_audio_output.sh"
  check 'Configurable HDMI selector' "$repo_root/scripts/tests/test_cycle_desktop_hdmi_audio.sh"
  check 'Startup configured audio' "$repo_root/scripts/tests/test_ensure_main_hdmi_audio.sh"
  check 'Automatic audio routing' "$repo_root/scripts/tests/test_auto_route_audio.sh"
}
check_gaming_packages() {
  if ! has bundles gaming-core && ! has bundles gaming-launchers && ! has bundles gaming-tools; then
    info 'Gaming packages not selected'
    return
  fi
  local -a packages=()
  mapfile -t packages < <(bundle_packages gaming-core; bundle_packages gaming-launchers; bundle_packages gaming-tools)
  ((${#packages[@]})) || { fail 'Manifest declares no gaming packages'; return; }
  ok "Gaming manifest resolved (${#packages[@]} packages)"
}
check_nvidia_stack() {
  has capabilities gpu-nvidia || { info 'NVIDIA stack not selected'; return; }
  if command -v chwd >/dev/null 2>&1; then
    local chwd_profiles
    if chwd_profiles="$(LC_ALL=C chwd --list-installed 2>/dev/null)" && grep -Eqi 'nvidia[-_[:alnum:].+]*' <<<"$chwd_profiles"; then
      ok 'CHWD recognizes an installed NVIDIA profile'
    else
      warn 'CHWD did not confirm an installed NVIDIA profile'
    fi
  else
    info 'CHWD is not available to check NVIDIA'
  fi
  if nvidia-smi --query-gpu=name,driver_version --format=csv,noheader >/dev/null 2>&1; then
    ok 'NVIDIA operational'
  else
    fail 'gpu-nvidia selected but nvidia-smi cannot query the GPU'
  fi
  if has bundles gaming-core; then
    pacman -Qq lib32-nvidia-utils lib32-vulkan-icd-loader >/dev/null 2>&1 && ok '32-bit NVIDIA/Vulkan runtime' || fail 'Missing 32-bit NVIDIA/Vulkan runtime'
  else
    info '32-bit NVIDIA runtime not required without gaming-core'
  fi
}
check_gaming_scheduler() {
  has bundles gaming-core || { info 'Gaming scheduler not selected'; return; }
  local sched_ext_active=0 ananicy_active=0
  [[ "$(cat /sys/kernel/sched_ext/state 2>/dev/null || true)" == enabled ]] && sched_ext_active=1
  systemctl is-active --quiet ananicy-cpp.service && ananicy_active=1
  if ((sched_ext_active && ananicy_active)); then
    warn 'sched-ext and ananicy-cpp active together; disable ananicy-cpp'
  elif ((sched_ext_active)); then
    ok 'sched-ext active (without ananicy-cpp)'
  elif ((ananicy_active)); then
    ok 'ananicy-cpp active'
  else
    fail 'Neither sched-ext nor ananicy-cpp is active'
  fi
  if pacman -Qq gamemode >/dev/null 2>&1 || command -v gamemoderun >/dev/null 2>&1 || pgrep -x gamemoded >/dev/null 2>&1; then
    warn 'GameMode coexists with host scheduler; do not wrap them together'
  else
    ok 'No active coexistence of GameMode and host scheduler'
  fi
  command -v game-performance >/dev/null 2>&1 && ok 'game-performance available' || fail 'game-performance is not available'
  if command -v powerprofilesctl >/dev/null 2>&1; then
    powerprofilesctl get >/dev/null 2>&1 && ok 'Power profile queryable' || fail 'Could not query power profile'
  else
    info 'powerprofilesctl not available on this host'
  fi
}
check_gaming_firmware_state() {
  has capabilities gpu-nvidia || { info 'NVIDIA firmware not selected'; return; }
  if command -v inxi >/dev/null 2>&1; then
    inxi -mxxx --no-host --filter --color 0 >/dev/null 2>&1 && ok 'Memory queryable for audit' || warn 'Could not read effective memory'
  else
    info 'inxi not available to audit memory'
  fi
  local bar_total bar_amount bar_unit
  bar_total="$(nvidia-smi -q 2>/dev/null | awk '/BAR1 Memory Usage/ { in_bar = 1; next } in_bar && /Total/ { print $(NF - 1), $NF; exit }')"
  read -r bar_amount bar_unit <<<"$bar_total"
  if [[ "$bar_amount" =~ ^[0-9]+$ ]]; then
    if [[ "$bar_unit" == GiB || "$bar_unit" == TiB || ( "$bar_unit" == MiB && "$bar_amount" -gt 256 ) ]]; then ok "NVIDIA BAR1 expanded: $bar_total"; else warn "NVIDIA BAR1 limited: $bar_total"; fi
  else info 'Could not determine NVIDIA BAR1'; fi
}
check_gaming_monitors() {
  has bundles gaming-core || { info 'Gaming monitors not selected'; return; }
  [[ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ]] || { info 'Gaming monitor not checked: Hyprland is not accessible'; return; }
  local monitor_json workspace_json
  monitor_json="$(hyprctl -j monitors 2>/dev/null)" || { fail 'Could not query active monitors'; return; }
  workspace_json="$(hyprctl -j workspaces 2>/dev/null)" || { fail 'Could not query active workspaces'; return; }
  if jq -e 'type == "array" and length > 0 and all(.[]; (.name | type) == "string" and (.activeWorkspace.id | type) == "number")' >/dev/null 2>&1 <<<"$monitor_json" && jq -e 'type == "array"' >/dev/null 2>&1 <<<"$workspace_json"; then
    ok 'Hyprland topology available for gaming'
  else fail 'Invalid Hyprland topology for gaming'; fi
}
check_steam_filesystems() {
  has bundles gaming-core || { info 'Steam libraries not selected'; return; }
  local -a steam_paths=("$HOME/.local/share/Steam" "$HOME/.steam/steam" "$HOME/.var/app/com.valvesoftware.Steam/data/Steam") library_files=()
  local steam_path library_file resolved fstype found=0
  local -A seen_paths=()
  for steam_path in "${steam_paths[@]}"; do [[ -f "$steam_path/steamapps/libraryfolders.vdf" ]] && library_files+=("$steam_path/steamapps/libraryfolders.vdf"); done
  for library_file in "${library_files[@]}"; do while IFS= read -r steam_path; do [[ -n "$steam_path" ]] && steam_paths+=("$steam_path"); done < <(sed -nE 's/^[[:space:]]*"path"[[:space:]]*"([^"]+)".*/\1/p' "$library_file"); done
  for steam_path in "${steam_paths[@]}"; do
    [[ -d "$steam_path" ]] || continue; resolved="$(readlink -f -- "$steam_path" 2>/dev/null || true)"; [[ -n "$resolved" && -z "${seen_paths[$resolved]+x}" ]] || continue; seen_paths["$resolved"]=1; found=$((found + 1)); fstype="$(findmnt -n -o FSTYPE -T "$resolved" 2>/dev/null || true)"
    case "$fstype" in btrfs) ok "Steam library on Btrfs: $resolved" ;; ntfs|ntfs3|fuseblk) fail "Steam library on NTFS not supported: $resolved" ;; *) warn "Steam library outside Btrfs ($fstype): $resolved" ;; esac
  done
  ((found > 0)) || info 'Steam has no local library to check yet'
}
check_dualsense() {
  has bundles gaming-core || { info 'DualSense not required without gaming-core'; return; }
  modinfo hid_playstation >/dev/null 2>&1 && ok 'hid-playstation driver available' || info 'hid-playstation driver not available (optional controller)'
  systemctl is-active --quiet bluetooth.service && ok 'Bluetooth active for controller' || warn 'Bluetooth is not active; controller works over USB'
  if grep -Eiq 'Name=.*(DualSense|Sony Interactive Entertainment.*Wireless Controller)' /proc/bus/input/devices 2>/dev/null || { command -v lsusb >/dev/null 2>&1 && grep -Eiq '054c:(0ce6|0df2)' < <(lsusb); }; then ok 'DualSense connected'; else info 'DualSense not connected (optional)'; fi
}
check_nvidia_cache() {
  has capabilities gpu-nvidia || { info 'NVIDIA cache not selected'; return; }
  local cache_config="${XDG_CONFIG_HOME:-$HOME/.config}/environment.d/90-nvidia-game-cache.conf" manager_cache=''
  if [[ ! -f "$cache_config" ]]; then fail "Missing NVIDIA cache config: $cache_config"
  elif grep -qx '__GL_SHADER_DISK_CACHE=1' "$cache_config" && grep -qx '__GL_SHADER_DISK_CACHE_SIZE=12000000000' "$cache_config"; then ok 'NVIDIA shader cache configured'
  else fail 'NVIDIA cache config does not match policy'; fi
  if [[ "${__GL_SHADER_DISK_CACHE:-}" == 1 && "${__GL_SHADER_DISK_CACHE_SIZE:-}" == 12000000000 ]]; then ok 'NVIDIA cache variables loaded in session'
  elif manager_cache="$(systemctl --user show-environment 2>/dev/null | grep -E '^__GL_SHADER_DISK_CACHE(=1|_SIZE=12000000000)$' || true)" && [[ "$manager_cache" == *'__GL_SHADER_DISK_CACHE=1'* && "$manager_cache" == *'__GL_SHADER_DISK_CACHE_SIZE=12000000000'* ]]; then ok 'NVIDIA variables loaded for UWSM'
  else warn 'Session has not loaded NVIDIA cache variables yet'; fi
}
check_ignored_nvidia_parameter() {
  has capabilities gpu-nvidia || return
  local kernel_log
  kernel_log="$(journalctl -b -k --no-pager 2>/dev/null || true)"
  [[ -n "$kernel_log" ]] || { info 'Kernel journal not accessible'; return; }
  grep -Fq "nvidia: unknown parameter 'NVreg_UsePageAttributeTable' ignored" <<<"$kernel_log" && warn 'NVIDIA ignored a known parameter' || ok 'No known ignored NVIDIA parameters'
}
check_backup_runtime() {
  has bundles backup || { info 'Backup runtime not selected'; return; }
  local repository_file="${XDG_CONFIG_HOME:-$HOME/.config}/restic/repository"
  [[ -f "$HOME/.env.op" ]] && ok 'Local secret references present (not read)' || warn 'Missing local secret references for Restic'
  [[ -s "$repository_file" && ! -L "$repository_file" ]] && ok 'Local Restic repository configured (not shown)' || fail 'Missing generated local Restic repository'
  if systemctl --user is-enabled --quiet restic-backup.timer restic-maintenance.timer; then
    [[ -f "$HOME/.local/share/systemd/credentials/restic-password.cred" ]] && ok 'Encrypted Restic credential present (not read)' || fail 'Restic timers active without encrypted credential'
    ok 'Restic timers active'
  else
    if [[ -f "$HOME/.local/share/systemd/credentials/restic-password.cred" ]]; then
      ok 'Encrypted Restic credential present (not read)'
      warn 'Restic timers not enabled despite existing credential (dotf system or just apply-user-timers)'
    else
      info 'Restic credential not created yet'
      info 'Restic timers not enabled'
    fi
  fi
}
check_desktop_runtime() {
  local command plugins_output status_kind message whisper_dir whisper_model candidate suite_status
  for command in zenity localsend wl-copy wl-paste pw-record pw-play pactl whisper-cli xdg-open bluetoothctl notify-send systemd-run tesseract zbarimg ffmpeg magick mpv ss coredumpctl; do command -v "$command" >/dev/null 2>&1 && ok "Base runtime: $command" || fail "Missing base runtime: $command"; done
  pacman -Qq ggml ggml-vulkan >/dev/null 2>&1 && ok 'GGML backends installed' || fail 'Missing GGML backends'
  whisper_dir="${XDG_DATA_HOME:-$HOME/.local/share}/whisper.cpp"
  whisper_model=''
  for candidate in ggml-large-v3-turbo-q8_0.bin ggml-large-v3-turbo.bin ggml-medium.bin ggml-small.bin ggml-base.bin ggml-tiny.bin; do
    if [[ -s "$whisper_dir/$candidate" ]]; then
      whisper_model="$candidate"
      break
    fi
  done
  [[ -n "$whisper_model" ]] && ok "Whisper model present: $whisper_model" || warn 'Missing Whisper model (run: local-dictation setup base)'
  if has bundles local-ai; then
    command -v wtype >/dev/null 2>&1 && ok 'Dictation paste available' || fail 'Missing wtype for local-ai'
  else info 'local-ai runtime not selected'; fi
  if command -v blood-suite-sync >/dev/null 2>&1; then
    suite_status="$(blood-suite-sync --check 2>&1 || true)"
    [[ "$suite_status" == "blood-suite is up to date ("* ]] && ok "$suite_status" || warn "${suite_status:-blood-suite status unavailable}"
  fi
  if has bundles productivity-extra; then for command in ttyper codexbar qmd; do command -v "$command" >/dev/null 2>&1 && ok "Productivity: $command" || fail "Missing productivity: $command"; done; else info 'productivity-extra runtime not selected'; fi
  command -v gpu-screen-recorder >/dev/null 2>&1 && ok 'gpu-screen-recorder available' || fail 'Missing gpu-screen-recorder'
  if command -v ddcutil >/dev/null 2>&1; then ddcutil detect --brief >/dev/null 2>&1 && ok 'DDC/CI responds' || warn 'No accessible DDC/CI display'; else info 'ddcutil not available'; fi
  local reason
  if plugins_output="$(python3 "$repo_root/scripts/noctalia_plugins.py" audit --repo "$repo_root" --format doctor 2>&1)"; then
    while IFS=$'\t' read -r status_kind message; do
      [[ -n "$status_kind" ]] || continue
      case "$status_kind" in
      ok) ok "$message" ;;
      info) info "$message" ;;
      warn) warn "$message" ;;
      fail) fail "$message" ;;
      *) warn "Unexpected output auditing Noctalia plugins: $status_kind${message:+ $message}" ;;
      esac
    done <<<"$plugins_output"
  else
    reason="$(awk 'NF { line = $0 } END { print line }' <<<"$plugins_output")"
    warn "Could not query active Noctalia plugins${reason:+ ($reason)}"
  fi
}
check_kanata_runtime() {
  if ! command -v systemctl >/dev/null 2>&1 || ! systemctl --user show-environment >/dev/null 2>&1; then
    info 'User systemd not accessible to check Kanata'
    return
  fi
  local enabled_state active_state
  enabled_state="$(systemctl --user is-enabled kanata.service 2>/dev/null || true)"
  active_state="$(systemctl --user is-active kanata.service 2>/dev/null || true)"
  if [[ "$enabled_state" == enabled && "$active_state" == active ]]; then
    ok 'Kanata enabled and active'
    if systemctl --user is-active --quiet kanata-device-watcher.service 2>/dev/null; then
      ok 'Kanata device watcher active'
    else
      warn 'kanata-device-watcher.service is not active'
    fi
  elif [[ "$enabled_state" == enabled ]]; then
    fail 'kanata.service enabled but inactive (run systemctl --user enable --now kanata.service)'
  else
    fail "kanata.service is not enabled ($enabled_state / $active_state; run systemctl --user enable --now kanata.service)"
  fi
}
check_noctalia_wallpaper_runtime() {
  local settings_file="${XDG_STATE_HOME:-$HOME/.local/state}/noctalia/settings.toml"
  local missing wl_disp active_wall
  if [[ -f "$settings_file" ]]; then
    if missing="$(python3 - "$settings_file" <<'PY'
import sys
import tomllib
from pathlib import Path

settings_path = Path(sys.argv[1])
data = tomllib.loads(settings_path.read_text(encoding="utf-8"))
wallpaper = data.get("wallpaper")
missing = []

def check_entry(label: str, node: object) -> None:
    if isinstance(node, dict):
        raw = node.get("path")
        if isinstance(raw, str) and raw and not raw.startswith("color:"):
            if not Path(raw).expanduser().is_file():
                missing.append(f"{label}: {raw}")

if isinstance(wallpaper, dict):
    for key in ("default", "last"):
        check_entry(f"wallpaper.{key}", wallpaper.get(key))
    monitors = wallpaper.get("monitors")
    if isinstance(monitors, dict):
        for name, entry in sorted(monitors.items()):
            check_entry(f"wallpaper.monitors.{name}", entry)

for item in missing:
    print(item)
PY
    )"; then
      if [[ -n "$missing" ]]; then
        printf '%s\n' "$missing" >&2
        fail 'Missing wallpaper paths in Noctalia (run appearance-switch prepare)'
      else
        ok 'Configured Noctalia wallpapers present'
      fi
    else
      fail 'Could not validate wallpaper in Noctalia settings.toml'
    fi
  fi

  wl_disp="${WAYLAND_DISPLAY:-}"
  if [[ -z "$wl_disp" ]] && command -v systemctl >/dev/null 2>&1; then
    wl_disp="$(systemctl --user show-environment 2>/dev/null | sed -n 's/^WAYLAND_DISPLAY=//p' || true)"
  fi
  if command -v noctalia >/dev/null 2>&1 && [[ -n "$wl_disp" ]]; then
    active_wall="$(WAYLAND_DISPLAY="$wl_disp" noctalia msg wallpaper-get 2>/dev/null || true)"
    if [[ -n "$active_wall" ]]; then
      if [[ "$active_wall" == color:* ]]; then
        ok 'Active Noctalia wallpaper (solid color)'
      elif [[ -f "$active_wall" ]]; then
        ok 'Active Noctalia wallpaper accessible'
      else
        printf 'Missing active wallpaper: %s\n' "$active_wall" >&2
        fail 'Noctalia points to a missing active wallpaper (run appearance-switch prepare)'
      fi
    else
      info 'Could not query active Noctalia wallpaper'
    fi
  fi
}
check_t3_updates() {
  [[ -f "$HOME/.config/t3-updates/secret" ]] || return 0
  if systemctl --user is-active --quiet t3-updates-watch.service 2>/dev/null; then
    ok 'T3 Code webhook watcher active'
  else
    warn 'T3 Code webhook configured but t3-updates-watch.service is not active'
  fi
}
check_audio_runtime() {
  if jq -e '.audio.auto_route == true' >/dev/null 2>&1 <<<"$plan_json"; then
    systemctl --user is-active --quiet audio-route-manager.service 2>/dev/null && ok 'Automatic audio routing active' || fail 'Automatic audio routing configured but inactive'
  else
    info 'Automatic audio routing not configured'
  fi
}
check_ai_guardrails() {
  local pre_push="${XDG_CONFIG_HOME:-$HOME/.config}/git/hooks/pre-push"
  if [[ -x "$pre_push" ]]; then
    ok 'Global Git pre-push hook installed'
  else
    warn 'Missing global Git pre-push hook (~/.config/git/hooks/pre-push)'
  fi
  local t3_profiles="${T3CODE_HOME:-$HOME/.t3}/userdata/providers/antigravity"
  if [[ -d "$t3_profiles" ]]; then
    local profile hooks_found=0
    for profile in "$t3_profiles"/*; do
      [[ -d "$profile" ]] || continue
      if [[ -f "$profile/config/hooks.json" ]]; then
        hooks_found=1
        info "Antigravity profile in T3 includes config/hooks.json: $(basename -- "$profile")"
      fi
    done
    ((hooks_found)) || warn 'T3 Code isolates Antigravity profile without config/hooks.json; depends on Git pre-push hook and ai.check'
  else
    info 'No Antigravity profile in T3 Code on this host'
  fi
}

if [[ "$mode" != live ]]; then
  printf 'Reproducible configuration\n'
  check_command 'Python 3 to resolve host' python3
  check_command 'Chezmoi available' chezmoi
  check_command 'Hyprland available' Hyprland
  check_command 'Noctalia available' noctalia
  check_minimum_versions
  if command -v noctalia >/dev/null 2>&1; then
    noctalia config validate "$repo_root/home/dot_config/noctalia/config.toml" >/dev/null 2>&1 && ok 'Base Noctalia valid' || fail 'Base Noctalia invalid'
  fi
	check 'Generic Hyprland host' env \
		HYPR_HOST_DIR="$repo_root/home/dot_config/hypr" \
		DOTFILES_DEPLOYED_HYPR_DIR="$repo_root/home/dot_config/hypr" \
		DOTFILES_GENERATED_HYPR_DIR="$repo_root/home/dot_config/hypr" \
		Hyprland --verify-config -c "$repo_root/home/dot_config/hypr/hyprland.lua"
	check_base_workflows
	check_optional_config
  for bundle in gaming-core gaming-launchers gaming-tools backup local-ai productivity-extra; do check_bundle_packages "$bundle"; done
  if has capabilities gpu-nvidia; then
    command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi --query-gpu=name --format=csv,noheader >/dev/null 2>&1 && ok 'Capability gpu-nvidia operational' || fail 'Capability gpu-nvidia selected but not operational'
  else info 'Capability gpu-nvidia not selected'
  fi
  "$repo_root/scripts/tests/test_qmd_template.sh" && ok 'Portable QMD template' || fail 'QMD template not portable'
	check 'Hermetic Chezmoi resolved' "$repo_root/scripts/chezmoi-lint.sh"
  git -C "$repo_root" diff --check && ok 'Git whitespace' || fail 'Git whitespace'
fi

if [[ "$mode" != config ]]; then
  printf '\nLive host\n'
  check_snapshot
	check 'CachyOS base' "$repo_root/home/dot_local/bin/executable_hypr-check-cachyos-base"
	if command -v noctalia >/dev/null 2>&1; then
		noctalia_config="${XDG_CONFIG_HOME:-$HOME/.config}/noctalia"
		if [[ -d "$noctalia_config" ]]; then
			check 'Deployed Noctalia valid, including host overrides' noctalia config validate "$noctalia_config"
		else
			fail 'Missing deployed Noctalia directory'
		fi
	else
		fail 'Noctalia is not available on live host'
	fi
	system_failed="$(systemctl --failed --no-legend --plain 2>/dev/null || true)"
	[[ -z "$system_failed" ]] && ok 'No failed system units' || fail 'System has failed units'
	user_failed="$(systemctl --user --failed --no-legend --plain 2>/dev/null || true)"
	[[ -z "$user_failed" ]] && ok 'No failed user units' || fail 'User has failed units'
	systemctl is-enabled --quiet btrfs-scrub@-.timer && ok 'Periodic Btrfs scrub enabled' || warn 'Periodic Btrfs scrub disabled'
	systemctl is-enabled --quiet smartd.service && ok 'Periodic SMART enabled' || warn 'smartd.service disabled'
	if grep -q 'Timed out waiting for device /dev/tpm' < <(journalctl -b --no-pager 2>/dev/null); then warn 'Boot waited for a missing TPM'; else ok 'No TPM timeout'; fi
  if [[ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ]]; then
    if grep -q . < <(hyprctl configerrors 2>/dev/null); then fail 'Hyprland has active errors'; else ok 'Hyprland without active errors'; fi
  else info 'Hyprland is not available in this session'
  fi
  check_backup
  check_kanata_runtime
  check_noctalia_wallpaper_runtime
  check_desktop_runtime
  check_audio_runtime
  check_t3_updates
  check_backup_runtime
  check_ai_guardrails
  check_android
  check_gaming_packages
  check_nvidia_stack
  check_gaming_scheduler
  check_gaming_firmware_state
  check_gaming_monitors
  check_steam_filesystems
  check_dualsense
  check_nvidia_cache
  check_ignored_nvidia_parameter
  if has bundles local-ai; then check_command 'Whisper available for local-ai' whisper-cli; else info 'Bundle local-ai not selected'; fi
  if has bundles productivity-extra; then check_command 'QMD available for productivity-extra' qmd; else info 'Bundle productivity-extra not selected'; fi
  if has bundles gaming-core; then
    check_command 'Steam available for gaming-core' steam
    check_command 'Gamescope available for gaming-core' gamescope
  else info 'Bundle gaming-core not selected'
  fi
fi

printf '\nResult: %d failure(s), %d warning(s)\n' "$failures" "$warnings"
((failures == 0))
