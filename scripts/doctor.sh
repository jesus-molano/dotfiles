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
*) printf 'Uso: %s [--config-only|--live-only]\n' "$0" >&2; exit 2 ;;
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
  fail 'No se pudo resolver la composición local'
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
  if ! has bundles "$bundle"; then info "Bundle $bundle no seleccionado"; return; fi
  while IFS= read -r package; do
    [[ -n "$package" ]] || continue
    pacman -Qq "$package" >/dev/null 2>&1 && ok "$bundle: $package instalado" || fail "$bundle seleccionado: falta $package"
  done < <(bundle_packages "$bundle")
}
check_minimum_versions() {
  local package minimum stable_minimum source version floor comparison
  command -v pacman >/dev/null 2>&1 || { fail 'Pacman no está disponible para comprobar versiones'; return; }
  command -v vercmp >/dev/null 2>&1 || { fail 'vercmp no está disponible para comprobar versiones'; return; }
  while IFS=$'\t' read -r package minimum stable_minimum source; do
    [[ -n "$package" ]] || continue
    version=$(pacman -Q "$package" 2>/dev/null | awk 'NR == 1 { print $2 }')
    if [[ -z "$version" ]]; then
      fail "Falta runtime compatible: $package >= $minimum ($source)"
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
      fail "$package $version es anterior al mínimo $floor"
    fi
  done < <(python3 -c '
import json, sys
for package, item in sorted(json.load(sys.stdin).get("compatibility", {}).get("packages", {}).items()):
    print(package, item["minimum"], item.get("stable_minimum", "-"), item["source"], sep="\t")
' <<<"$plan_json")
}
check_snapshot() {
  local snapshot="${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles/hardware/capabilities.json" current
  [[ -f "$snapshot" ]] || { info 'Sin snapshot previo de hardware'; return; }
  current=$(python3 "$repo_root/scripts/dotfiles_host.py" detect 2>/dev/null || true)
  [[ -n "$current" ]] || { warn 'No se pudo actualizar la detección de hardware'; return; }
  if python3 - "$snapshot" "$current" <<'PY'
import json, sys
old = json.load(open(sys.argv[1], encoding="utf-8"))
new = json.loads(sys.argv[2])
keys = ("gpu_vendors", "monitors", "has_internal_panel", "backlights", "batteries", "pipewire")
raise SystemExit(0 if all(old.get(key) == new.get(key) for key in keys) else 1)
PY
  then ok 'Hardware coincide con el último snapshot'
  else warn 'El hardware cambió desde el snapshot; ejecuta dotf host refresh antes de aplicar preferencias'
  fi
}
check_backup() {
  if ! has bundles backup; then info 'Bundle backup no seleccionado'; return; fi
  check_command 'Restic disponible para backup' restic
  check_command 'rclone disponible para backup' rclone
  systemctl --user is-enabled --quiet restic-backup.timer restic-maintenance.timer 2>/dev/null && ok 'Timers Restic habilitados' || info 'Timers Restic no habilitados'
}
check_android() {
  if "$repo_root/home/dot_local/bin/executable_android-sdk-check" >/dev/null 2>&1; then
    ok 'SDK Android CLI y emulador disponibles'
  else
    warn 'SDK Android externo incompleto; ejecuta just android-check'
  fi
}
check_base_workflows() {
	check 'Contrato de teclado Alt/Hyper y Kanata' "$repo_root/scripts/tests/test_keyboard_contract.sh"
	check 'Fallback portable de Hyprland' "$repo_root/scripts/tests/test_hypr_host_fallback.sh"
	check 'Resolución y generación del host' env PYTHONDONTWRITEBYTECODE=1 python "$repo_root/scripts/tests/test_dotfiles_host.py"
	check 'Versiones mínimas sin pins' "$repo_root/scripts/tests/test_runtime_compatibility.sh"
	check 'CLI dotf sin perfiles' "$repo_root/scripts/tests/test_dotf_function.sh"
	check 'Migración desde Stow' "$repo_root/scripts/tests/test_migrate_from_stow.sh"
	check 'Chezmoi apply hermético' "$repo_root/scripts/tests/test_chezmoi_apply.sh"
	check 'Superficie y atajos portables' "$repo_root/scripts/tests/test_desktop_surface.sh"
  check 'Captura OCR a contexto' "$repo_root/scripts/tests/test_capture_context.sh"
  check 'Modo foco y demo reversible' "$repo_root/scripts/tests/test_desktop_focus_mode.sh"
  check 'Acciones locales del launcher' "$repo_root/scripts/tests/test_desktop_launcher_commands.sh"
  check 'Compartir con LocalSend' "$repo_root/scripts/tests/test_local_share.sh"
  check 'Launcher multimedia' "$repo_root/scripts/tests/test_desktop_launcher_media.sh"
  check 'Navegador predeterminado (Google Chrome)' "$repo_root/scripts/tests/test_brave_browser_contract.sh"
  check 'Política dinámica de Brave' "$repo_root/scripts/tests/test_setup_brave_theme_policy.sh"
  check 'Práctica de mecanografía' "$repo_root/scripts/tests/test_desktop_launcher_typing.sh"
  check 'Apariencias coordinadas' "$repo_root/scripts/tests/test_appearance_switch.sh"
  check 'Tema dinámico de Thunderbird' "$repo_root/scripts/tests/test_thunderbird_theme.sh"
  check 'Temas terminales generados' env PYTHONDONTWRITEBYTECODE=1 python "$repo_root/scripts/tests/test_terminal_theme_generation.py"
  check 'Colección de fondos al iniciar' "$repo_root/scripts/tests/test_start_noctalia_ready.sh"
  check 'Arranque único de 1Password' "$repo_root/scripts/tests/test_ensure_1password_tray.sh"
  check 'ChatGPT en segundo plano' "$repo_root/scripts/tests/test_chatgpt_background.sh"
  check 'Caja de herramientas de captura' "$repo_root/scripts/tests/test_capture_toolbox.sh"
  check 'Demo Studio' "$repo_root/scripts/tests/test_demo_studio.sh"
  check 'Puertos de desarrollo' "$repo_root/scripts/tests/test_dev_ports.sh"
  check 'Contexto de crashes' "$repo_root/scripts/tests/test_crash_context.sh"
  check 'Anchos de ventana' "$repo_root/scripts/tests/test_window_width.sh"
  check 'Direct scanout reversible' "$repo_root/scripts/tests/test_direct_scanout_toggle.sh"
  check 'Kanata' kanata --check -c "$repo_root/home/dot_config/kanata/config.kbd"
}
check_optional_config() {
  if has bundles gaming-core; then
    check 'Sesión gaming sin notificaciones' "$repo_root/scripts/tests/test_game_run_dnd.sh"
  else info 'Checks gaming-core no seleccionados'; fi
  if has bundles gaming-launchers; then
    check 'Noctalia gaming' noctalia config validate "$repo_root/home/dot_config/noctalia/gaming.toml"
    check 'Launcher gaming por bundles' "$repo_root/scripts/tests/test_gaming_launcher.sh"
  else info 'Checks gaming-launchers no seleccionados'; fi
  if has bundles gaming-tools; then
    check 'Informes gaming' "$repo_root/scripts/tests/test_game_bench_report.sh"
  else info 'Checks gaming-tools no seleccionados'; fi
  if has bundles backup; then
    check 'Unidades Restic' "$repo_root/scripts/verify-restic-units.sh"
    check 'Backup portable' "$repo_root/scripts/tests/test_backup_portable.sh"
  else info 'Checks backup no seleccionados'; fi
  check 'Acciones audio genéricas' "$repo_root/scripts/tests/test_cycle_desktop_audio_output.sh"
  check 'Selector HDMI configurable' "$repo_root/scripts/tests/test_cycle_desktop_hdmi_audio.sh"
  check 'Audio configurado al iniciar' "$repo_root/scripts/tests/test_ensure_main_hdmi_audio.sh"
  check 'Enrutado automático de audio' "$repo_root/scripts/tests/test_auto_route_audio.sh"
}
check_gaming_packages() {
  if ! has bundles gaming-core && ! has bundles gaming-launchers && ! has bundles gaming-tools; then
    info 'Paquetes gaming no seleccionados'
    return
  fi
  local -a packages=()
  mapfile -t packages < <(bundle_packages gaming-core; bundle_packages gaming-launchers; bundle_packages gaming-tools)
  ((${#packages[@]})) || { fail 'El manifiesto no declara paquetes gaming'; return; }
  ok "Manifiesto gaming resuelto (${#packages[@]} paquetes)"
}
check_nvidia_stack() {
  has capabilities gpu-nvidia || { info 'Stack NVIDIA no seleccionado'; return; }
  if command -v chwd >/dev/null 2>&1; then
    local chwd_profiles
    if chwd_profiles="$(LC_ALL=C chwd --list-installed 2>/dev/null)" && grep -Eqi 'nvidia[-_[:alnum:].+]*' <<<"$chwd_profiles"; then
      ok 'CHWD reconoce un perfil NVIDIA instalado'
    else
      warn 'CHWD no confirmó un perfil NVIDIA instalado'
    fi
  else
    info 'CHWD no está disponible para revisar NVIDIA'
  fi
  if nvidia-smi --query-gpu=name,driver_version --format=csv,noheader >/dev/null 2>&1; then
    ok 'NVIDIA operativo'
  else
    fail 'gpu-nvidia seleccionado pero nvidia-smi no puede consultar la GPU'
  fi
  if has bundles gaming-core; then
    pacman -Qq lib32-nvidia-utils lib32-vulkan-icd-loader >/dev/null 2>&1 && ok 'Runtime NVIDIA/Vulkan de 32 bits' || fail 'Falta runtime NVIDIA/Vulkan de 32 bits'
  else
    info 'Runtime NVIDIA de 32 bits no requerido sin gaming-core'
  fi
}
check_gaming_scheduler() {
  has bundles gaming-core || { info 'Scheduler gaming no seleccionado'; return; }
  local sched_ext_active=0 ananicy_active=0
  [[ "$(cat /sys/kernel/sched_ext/state 2>/dev/null || true)" == enabled ]] && sched_ext_active=1
  systemctl is-active --quiet ananicy-cpp.service && ananicy_active=1
  if ((sched_ext_active && ananicy_active)); then
    warn 'sched-ext y ananicy-cpp activos a la vez; desactiva ananicy-cpp'
  elif ((sched_ext_active)); then
    ok 'sched-ext activo (sin ananicy-cpp)'
  elif ((ananicy_active)); then
    ok 'ananicy-cpp activo'
  else
    fail 'Ni sched-ext ni ananicy-cpp están activos'
  fi
  if pacman -Qq gamemode >/dev/null 2>&1 || command -v gamemoderun >/dev/null 2>&1 || pgrep -x gamemoded >/dev/null 2>&1; then
    warn 'GameMode coexiste con el scheduler del host; no los envuelvas juntos'
  else
    ok 'Sin coexistencia activa de GameMode y scheduler del host'
  fi
  command -v game-performance >/dev/null 2>&1 && ok 'game-performance disponible' || fail 'game-performance no está disponible'
  if command -v powerprofilesctl >/dev/null 2>&1; then
    powerprofilesctl get >/dev/null 2>&1 && ok 'Perfil energético consultable' || fail 'No se pudo consultar el perfil energético'
  else
    info 'powerprofilesctl no disponible en este host'
  fi
}
check_gaming_firmware_state() {
  has capabilities gpu-nvidia || { info 'Firmware NVIDIA no seleccionado'; return; }
  if command -v inxi >/dev/null 2>&1; then
    inxi -mxxx --no-host --filter --color 0 >/dev/null 2>&1 && ok 'Memoria consultable para auditoría' || warn 'No se pudo leer la memoria efectiva'
  else
    info 'inxi no disponible para auditar memoria'
  fi
  local bar_total bar_amount bar_unit
  bar_total="$(nvidia-smi -q 2>/dev/null | awk '/BAR1 Memory Usage/ { in_bar = 1; next } in_bar && /Total/ { print $(NF - 1), $NF; exit }')"
  read -r bar_amount bar_unit <<<"$bar_total"
  if [[ "$bar_amount" =~ ^[0-9]+$ ]]; then
    if [[ "$bar_unit" == GiB || "$bar_unit" == TiB || ( "$bar_unit" == MiB && "$bar_amount" -gt 256 ) ]]; then ok "BAR1 NVIDIA ampliada: $bar_total"; else warn "BAR1 NVIDIA limitada: $bar_total"; fi
  else info 'No se pudo determinar BAR1 NVIDIA'; fi
}
check_gaming_monitors() {
  has bundles gaming-core || { info 'Monitores gaming no seleccionados'; return; }
  [[ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ]] || { info 'Monitor gaming no comprobado: Hyprland no está accesible'; return; }
  local monitor_json workspace_json
  monitor_json="$(hyprctl -j monitors 2>/dev/null)" || { fail 'No se pudieron consultar los monitores activos'; return; }
  workspace_json="$(hyprctl -j workspaces 2>/dev/null)" || { fail 'No se pudieron consultar los workspaces activos'; return; }
  if jq -e 'type == "array" and length > 0 and all(.[]; (.name | type) == "string" and (.activeWorkspace.id | type) == "number")' >/dev/null 2>&1 <<<"$monitor_json" && jq -e 'type == "array"' >/dev/null 2>&1 <<<"$workspace_json"; then
    ok 'Topología Hyprland disponible para gaming'
  else fail 'Topología Hyprland inválida para gaming'; fi
}
check_steam_filesystems() {
  has bundles gaming-core || { info 'Bibliotecas Steam no seleccionadas'; return; }
  local -a steam_paths=("$HOME/.local/share/Steam" "$HOME/.steam/steam" "$HOME/.var/app/com.valvesoftware.Steam/data/Steam") library_files=()
  local steam_path library_file resolved fstype found=0
  local -A seen_paths=()
  for steam_path in "${steam_paths[@]}"; do [[ -f "$steam_path/steamapps/libraryfolders.vdf" ]] && library_files+=("$steam_path/steamapps/libraryfolders.vdf"); done
  for library_file in "${library_files[@]}"; do while IFS= read -r steam_path; do [[ -n "$steam_path" ]] && steam_paths+=("$steam_path"); done < <(sed -nE 's/^[[:space:]]*"path"[[:space:]]*"([^"]+)".*/\1/p' "$library_file"); done
  for steam_path in "${steam_paths[@]}"; do
    [[ -d "$steam_path" ]] || continue; resolved="$(readlink -f -- "$steam_path" 2>/dev/null || true)"; [[ -n "$resolved" && -z "${seen_paths[$resolved]+x}" ]] || continue; seen_paths["$resolved"]=1; found=$((found + 1)); fstype="$(findmnt -n -o FSTYPE -T "$resolved" 2>/dev/null || true)"
    case "$fstype" in btrfs) ok "Biblioteca Steam en Btrfs: $resolved" ;; ntfs|ntfs3|fuseblk) fail "Biblioteca Steam en NTFS no admitida: $resolved" ;; *) warn "Biblioteca Steam fuera de Btrfs ($fstype): $resolved" ;; esac
  done
  ((found > 0)) || info 'Steam aún no tiene una biblioteca local que comprobar'
}
check_dualsense() {
  has bundles gaming-core || { info 'DualSense no requerido sin gaming-core'; return; }
  modinfo hid_playstation >/dev/null 2>&1 && ok 'Driver hid-playstation disponible' || info 'Driver hid-playstation no disponible (mando opcional)'
  systemctl is-active --quiet bluetooth.service && ok 'Bluetooth activo para mando' || warn 'Bluetooth no está activo; el mando queda disponible por USB'
  if grep -Eiq 'Name=.*(DualSense|Sony Interactive Entertainment.*Wireless Controller)' /proc/bus/input/devices 2>/dev/null || { command -v lsusb >/dev/null 2>&1 && grep -Eiq '054c:(0ce6|0df2)' < <(lsusb); }; then ok 'DualSense conectado'; else info 'DualSense no conectado (opcional)'; fi
}
check_nvidia_cache() {
  has capabilities gpu-nvidia || { info 'Caché NVIDIA no seleccionada'; return; }
  local cache_config="${XDG_CONFIG_HOME:-$HOME/.config}/environment.d/90-nvidia-game-cache.conf" manager_cache=''
  if [[ ! -f "$cache_config" ]]; then fail "Falta configuración de caché NVIDIA: $cache_config"
  elif grep -qx '__GL_SHADER_DISK_CACHE=1' "$cache_config" && grep -qx '__GL_SHADER_DISK_CACHE_SIZE=12000000000' "$cache_config"; then ok 'Caché de shaders NVIDIA configurada'
  else fail 'La configuración de caché NVIDIA no coincide con la política'; fi
  if [[ "${__GL_SHADER_DISK_CACHE:-}" == 1 && "${__GL_SHADER_DISK_CACHE_SIZE:-}" == 12000000000 ]]; then ok 'Variables de caché NVIDIA cargadas en sesión'
  elif manager_cache="$(systemctl --user show-environment 2>/dev/null | grep -E '^__GL_SHADER_DISK_CACHE(=1|_SIZE=12000000000)$' || true)" && [[ "$manager_cache" == *'__GL_SHADER_DISK_CACHE=1'* && "$manager_cache" == *'__GL_SHADER_DISK_CACHE_SIZE=12000000000'* ]]; then ok 'Variables NVIDIA cargadas para UWSM'
  else warn 'La sesión aún no cargó variables de caché NVIDIA'; fi
}
check_ignored_nvidia_parameter() {
  has capabilities gpu-nvidia || return
  local kernel_log
  kernel_log="$(journalctl -b -k --no-pager 2>/dev/null || true)"
  [[ -n "$kernel_log" ]] || { info 'Journal del kernel no accesible'; return; }
  grep -Fq "nvidia: unknown parameter 'NVreg_UsePageAttributeTable' ignored" <<<"$kernel_log" && warn 'NVIDIA ignoró un parámetro conocido' || ok 'Sin parámetros NVIDIA ignorados conocidos'
}
check_backup_runtime() {
  has bundles backup || { info 'Runtime backup no seleccionado'; return; }
  local repository_file="${XDG_CONFIG_HOME:-$HOME/.config}/restic/repository"
  [[ -f "$HOME/.env.op" ]] && ok 'Referencias secretas locales presentes (sin leer)' || warn 'Faltan referencias secretas locales para Restic'
  [[ -s "$repository_file" && ! -L "$repository_file" ]] && ok 'Repositorio Restic local configurado (sin mostrarlo)' || fail 'Falta el repositorio Restic local generado'
  if systemctl --user is-enabled --quiet restic-backup.timer restic-maintenance.timer; then
    [[ -f "$HOME/.local/share/systemd/credentials/restic-password.cred" ]] && ok 'Credencial Restic cifrada presente (sin leer)' || fail 'Timers Restic activos sin credencial cifrada'
    ok 'Timers Restic activos'
  else
    if [[ -f "$HOME/.local/share/systemd/credentials/restic-password.cred" ]]; then
      ok 'Credencial Restic cifrada presente (sin leer)'
      warn 'Timers Restic no activados pese a existir credencial (just apply-user-timers)'
    else
      info 'Credencial Restic aún no creada'
      info 'Timers Restic no activados'
    fi
  fi
}
check_desktop_runtime() {
  local command plugin_list timer_manifest ai_hub_manifest
  for command in zenity localsend wl-paste systemd-run tesseract zbarimg ffmpeg magick mpv ss coredumpctl; do command -v "$command" >/dev/null 2>&1 && ok "Base runtime: $command" || fail "Falta base runtime: $command"; done
  if has bundles local-ai; then
    command -v whisper-cli >/dev/null 2>&1 && ok 'Whisper disponible' || fail 'Falta whisper-cli para local-ai'
    command -v wtype >/dev/null 2>&1 && ok 'Pegado de dictado disponible' || fail 'Falta wtype para local-ai'
    pacman -Qq ggml ggml-vulkan >/dev/null 2>&1 && ok 'Backends GGML instalados' || fail 'Faltan backends GGML'
    [[ -s "${XDG_DATA_HOME:-$HOME/.local/share}/whisper.cpp/ggml-base.bin" ]] && ok 'Modelo Whisper base presente' || warn 'Falta modelo Whisper base'
  else info 'Runtime local-ai no seleccionado'; fi
  if has bundles productivity-extra; then for command in ttyper codexbar qmd; do command -v "$command" >/dev/null 2>&1 && ok "Productividad: $command" || fail "Falta productividad: $command"; done; else info 'Runtime productivity-extra no seleccionado'; fi
  command -v gpu-screen-recorder >/dev/null 2>&1 && ok 'gpu-screen-recorder disponible' || fail 'Falta gpu-screen-recorder'
  if command -v ddcutil >/dev/null 2>&1; then ddcutil detect --brief >/dev/null 2>&1 && ok 'DDC/CI responde' || warn 'No hay pantalla DDC/CI accesible'; else info 'ddcutil no disponible'; fi
  if plugin_list="$(noctalia msg plugins list 2>/dev/null)"; then
    grep -Fxq 'jamesfeeder/special-workspaces [community] 1.4.0 enabled' <<<"$plugin_list" && ok 'Noctalia Special Workspaces 1.4.0 habilitado' || fail 'Noctalia Special Workspaces cambió o no está habilitado'
    grep -Fxq 'noctalia/notes [official] 1.0.3 enabled' <<<"$plugin_list" && ok 'Noctalia Notes 1.0.3 habilitado' || fail 'Noctalia Notes 1.0.3 no está habilitado'
    timer_manifest="${XDG_DATA_HOME:-$HOME/.local/share}/noctalia/plugins/timer/plugin.toml"
    grep -Fxq 'noctalia/timer [local] 1.2.1 enabled' <<<"$plugin_list" && [[ -f "$timer_manifest" ]] && ok 'Noctalia Timer 1.2.1 habilitado' || fail 'Noctalia Timer 1.2.1 no está habilitado o desplegado'
    ai_hub_manifest="${XDG_DATA_HOME:-$HOME/.local/share}/noctalia/plugins/ai-hub/plugin.toml"
    if [[ -f "$ai_hub_manifest" ]]; then
      grep -Fxq 'noctalia/ai-hub [local] 1.0.0 enabled' <<<"$plugin_list" && ok 'Noctalia AI Hub 1.0.0 habilitado' || fail 'Noctalia AI Hub 1.0.0 desplegado pero no habilitado'
    else
      info 'Noctalia AI Hub 1.0.0 pendiente de despliegue (just apply desde main)'
    fi
  else warn 'No se pudo consultar plugins Noctalia activos'; fi
}
check_kanata_runtime() {
  if ! command -v systemctl >/dev/null 2>&1 || ! systemctl --user show-environment >/dev/null 2>&1; then
    info 'systemd de usuario no accesible para comprobar Kanata'
    return
  fi
  local enabled_state active_state
  enabled_state="$(systemctl --user is-enabled kanata.service 2>/dev/null || true)"
  active_state="$(systemctl --user is-active kanata.service 2>/dev/null || true)"
  if [[ "$enabled_state" == enabled && "$active_state" == active ]]; then
    ok 'Kanata habilitado y activo'
    if systemctl --user is-active --quiet kanata-device-watcher.service 2>/dev/null; then
      ok 'Watcher de dispositivos de Kanata activo'
    else
      warn 'kanata-device-watcher.service no está activo'
    fi
  elif [[ "$enabled_state" == enabled ]]; then
    fail 'kanata.service habilitado pero inactivo'
  else
    fail "kanata.service no está habilitado ($enabled_state / $active_state; ejecuta systemctl --user enable --now kanata.service)"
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
        fail 'Hay rutas de fondo inexistentes en Noctalia (ejecuta appearance-switch prepare)'
      else
        ok 'Fondos configurados en Noctalia presentes'
      fi
    else
      fail 'No se pudo validar wallpaper en settings.toml de Noctalia'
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
        ok 'Fondo activo de Noctalia (color sólido)'
      elif [[ -f "$active_wall" ]]; then
        ok 'Fondo activo de Noctalia accesible'
      else
        printf 'Fondo activo inexistente: %s\n' "$active_wall" >&2
        fail 'Noctalia apunta a un fondo activo inexistente (ejecuta appearance-switch prepare)'
      fi
    else
      info 'No se pudo consultar el fondo activo de Noctalia'
    fi
  fi
}
check_audio_runtime() {
  if jq -e '.audio.auto_route == true' >/dev/null 2>&1 <<<"$plan_json"; then
    systemctl --user is-active --quiet audio-route-manager.service 2>/dev/null && ok 'Enrutado automático de audio activo' || fail 'Enrutado automático de audio configurado pero inactivo'
  else
    info 'Enrutado automático de audio no configurado'
  fi
}
check_ai_guardrails() {
  local pre_push="${XDG_CONFIG_HOME:-$HOME/.config}/git/hooks/pre-push"
  if [[ -x "$pre_push" ]]; then
    ok 'Hook Git global pre-push instalado'
  else
    warn 'Falta hook Git global pre-push (~/.config/git/hooks/pre-push)'
  fi
  local t3_profiles="${T3CODE_HOME:-$HOME/.t3}/userdata/providers/antigravity"
  if [[ -d "$t3_profiles" ]]; then
    local profile hooks_found=0
    for profile in "$t3_profiles"/*; do
      [[ -d "$profile" ]] || continue
      if [[ -f "$profile/config/hooks.json" ]]; then
        hooks_found=1
        info "Perfil Antigravity en T3 incluye config/hooks.json: $(basename -- "$profile")"
      fi
    done
    ((hooks_found)) || warn 'T3 Code aísla el perfil de Antigravity sin config/hooks.json; depende del hook Git pre-push y ai.check'
  else
    info 'Sin perfil de Antigravity en T3 Code en este equipo'
  fi
}

if [[ "$mode" != live ]]; then
  printf 'Configuración reproducible\n'
  check_command 'Python 3 para resolver el host' python3
  check_command 'Chezmoi disponible' chezmoi
  check_command 'Hyprland disponible' Hyprland
  check_command 'Noctalia disponible' noctalia
  check_minimum_versions
  if command -v noctalia >/dev/null 2>&1; then
    noctalia config validate "$repo_root/home/dot_config/noctalia/config.toml" >/dev/null 2>&1 && ok 'Noctalia base válido' || fail 'Noctalia base inválido'
  fi
	check 'Hyprland host genérico' env \
		HYPR_HOST_DIR="$repo_root/home/dot_config/hypr" \
		DOTFILES_DEPLOYED_HYPR_DIR="$repo_root/home/dot_config/hypr" \
		DOTFILES_GENERATED_HYPR_DIR="$repo_root/home/dot_config/hypr" \
		Hyprland --verify-config -c "$repo_root/home/dot_config/hypr/hyprland.lua"
	check_base_workflows
	check_optional_config
  for bundle in gaming-core gaming-launchers gaming-tools backup local-ai productivity-extra; do check_bundle_packages "$bundle"; done
  if has capabilities gpu-nvidia; then
    command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi --query-gpu=name --format=csv,noheader >/dev/null 2>&1 && ok 'Capacidad gpu-nvidia operativa' || fail 'Capacidad gpu-nvidia seleccionada pero no operativa'
  else info 'Capacidad gpu-nvidia no seleccionada'
  fi
  "$repo_root/scripts/tests/test_qmd_template.sh" && ok 'Plantilla QMD portable' || fail 'Plantilla QMD no portable'
	check 'Chezmoi hermético resuelto' "$repo_root/scripts/chezmoi-lint.sh"
  git -C "$repo_root" diff --check && ok 'Whitespace Git' || fail 'Whitespace Git'
fi

if [[ "$mode" != config ]]; then
  printf '\nHost vivo\n'
  check_snapshot
	check 'Base CachyOS' "$repo_root/home/dot_local/bin/executable_hypr-check-cachyos-base"
	if command -v noctalia >/dev/null 2>&1; then
		noctalia_config="${XDG_CONFIG_HOME:-$HOME/.config}/noctalia"
		if [[ -d "$noctalia_config" ]]; then
			check 'Noctalia desplegado válido, incluidos overrides de host' noctalia config validate "$noctalia_config"
		else
			fail 'Falta el directorio Noctalia desplegado'
		fi
	else
		fail 'Noctalia no está disponible en el host vivo'
	fi
	system_failed="$(systemctl --failed --no-legend --plain 2>/dev/null || true)"
	[[ -z "$system_failed" ]] && ok 'Sin unidades del sistema fallidas' || fail 'Hay unidades del sistema fallidas'
	user_failed="$(systemctl --user --failed --no-legend --plain 2>/dev/null || true)"
	[[ -z "$user_failed" ]] && ok 'Sin unidades de usuario fallidas' || fail 'Hay unidades de usuario fallidas'
	systemctl is-enabled --quiet btrfs-scrub@-.timer && ok 'Scrub Btrfs periódico activo' || warn 'Scrub Btrfs periódico desactivado'
	systemctl is-enabled --quiet smartd.service && ok 'SMART periódico activo' || warn 'smartd.service desactivado'
	if grep -q 'Timed out waiting for device /dev/tpm' < <(journalctl -b --no-pager 2>/dev/null); then warn 'El arranque esperó por un TPM inexistente'; else ok 'Sin timeout TPM'; fi
  if [[ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ]]; then
    if grep -q . < <(hyprctl configerrors 2>/dev/null); then fail 'Hyprland tiene errores activos'; else ok 'Hyprland sin errores activos'; fi
  else info 'Hyprland no está disponible en esta sesión'
  fi
  check_backup
  check_kanata_runtime
  check_noctalia_wallpaper_runtime
  check_desktop_runtime
  check_audio_runtime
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
  if has bundles local-ai; then check_command 'Whisper disponible para local-ai' whisper-cli; else info 'Bundle local-ai no seleccionado'; fi
  if has bundles productivity-extra; then check_command 'QMD disponible para productivity-extra' qmd; else info 'Bundle productivity-extra no seleccionado'; fi
  if has bundles gaming-core; then
    check_command 'Steam disponible para gaming-core' steam
    check_command 'Gamescope disponible para gaming-core' gamescope
  else info 'Bundle gaming-core no seleccionado'
  fi
fi

printf '\nResultado: %d fallo(s), %d aviso(s)\n' "$failures" "$warnings"
((failures == 0))
