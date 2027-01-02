#!/usr/bin/env bash
# Hermetic tests for Chezmoi init/apply across desktop bundles, gpu-nvidia, removal, and ai-only mode.
set -euo pipefail

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)"
command -v chezmoi >/dev/null 2>&1 || {
	printf 'FAIL: chezmoi no está instalado.\n' >&2
	exit 1
}

work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT

run_chezmoi_case() {
	local name=$1 mode=$2 host_toml=$3 caps_json=$4
	local case_dir="$work/$name"
	mkdir -p "$case_dir/home" "$case_dir/config/chezmoi" "$case_dir/config/dotfiles" "$case_dir/state/dotfiles" "$case_dir/cache" "$case_dir/data" "$case_dir/runtime"
	chmod 700 "$case_dir/runtime"
	if [[ -n "$host_toml" ]]; then
		printf '%s\n' "$host_toml" >"$case_dir/config/dotfiles/host.toml"
	fi
	printf '%s\n' "$caps_json" >"$case_dir/caps.json"
	local -a env_vars=(
		HOME="$case_dir/home"
		XDG_CONFIG_HOME="$case_dir/config"
		XDG_STATE_HOME="$case_dir/state"
		XDG_CACHE_HOME="$case_dir/cache"
		XDG_DATA_HOME="$case_dir/data"
		XDG_RUNTIME_DIR="$case_dir/runtime"
		DOTFILES_MODE="$mode"
		DOTFILES_SKIP_PACKAGES=1
		DOTFILES_SKIP_AI=1
		DOTFILES_SKIP_RELOAD=1
		DOTFILES_SAFE_DEFAULTS=1
		DOTFILES_CAPABILITIES_JSON="$case_dir/caps.json"
	)
	if [[ -n "$host_toml" ]]; then
		env_vars+=(DOTFILES_HOST_CONFIG="$case_dir/config/dotfiles/host.toml")
	fi
	env "${env_vars[@]}" chezmoi init \
		--source "$repo_root" \
		--config "$case_dir/config/chezmoi/chezmoi.toml" \
		--persistent-state "$case_dir/state/chezmoi/chezmoistate.boltdb" \
		--destination "$case_dir/home" \
		--apply --no-tty
}

# 1. Base desktop (no optional bundles, no nvidia)
run_chezmoi_case base desktop '' '{"schema":1,"gpu_vendors":["amd"],"monitors":[],"backlights":[],"inputs":[]}'
[[ -f "$work/base/home/.config/hypr/hyprland.lua" ]]
[[ -x "$work/base/home/.local/bin/dotf" ]]
[[ ! -e "$work/base/home/.config/hypr/config/gaming.lua" ]]
# One-shot skip flags must never be persisted into chezmoi.toml.
if grep -q 'skip_packages' "$work/base/config/chezmoi/chezmoi.toml"; then exit 1; fi
if grep -q 'skip_ai' "$work/base/config/chezmoi/chezmoi.toml"; then exit 1; fi
[[ ! -e "$work/base/home/.local/bin/game-run" ]]
[[ ! -e "$work/base/home/.config/fish/functions/dgpu.fish" ]]
[[ ! -e "$work/base/home/.config/restic/dotfiles.paths" ]]
[[ ! -e "$work/base/home/.config/noctalia/zz-productivity-extra.toml" ]]

# 2. Desktop with gaming-core, backup, productivity-extra, and nvidia
run_chezmoi_case full desktop \
	'schema = 1
bundles = ["gaming-core", "backup", "productivity-extra"]

[backup]
repository = "/tmp/restic-test"
' \
	'{"schema":1,"gpu_vendors":["nvidia"],"monitors":[],"backlights":[],"inputs":[]}'
[[ -f "$work/full/home/.config/hypr/config/gaming.lua" ]]
[[ -x "$work/full/home/.local/bin/game-run" ]]
[[ -f "$work/full/home/.config/fish/functions/dgpu.fish" ]]
[[ -f "$work/full/home/.config/restic/dotfiles.paths" ]]
[[ -f "$work/full/home/.config/noctalia/zz-productivity-extra.toml" ]]
[[ -f "$work/full/config/restic/repository" ]]
[[ -f "$work/full/config/qmd/index.yml" ]]

# 3. Deselecting gaming-core removes its managed files via .chezmoiremove.tmpl
printf '%s\n' 'schema = 1' 'bundles = ["backup"]' '' '[backup]' 'repository = "/tmp/restic-test"' >"$work/full/config/dotfiles/host.toml"
env \
	HOME="$work/full/home" \
	XDG_CONFIG_HOME="$work/full/config" \
	XDG_STATE_HOME="$work/full/state" \
	XDG_CACHE_HOME="$work/full/cache" \
	XDG_DATA_HOME="$work/full/data" \
	XDG_RUNTIME_DIR="$work/full/runtime" \
	DOTFILES_MODE=desktop \
	DOTFILES_SKIP_PACKAGES=1 \
	DOTFILES_SKIP_AI=1 \
	DOTFILES_SKIP_RELOAD=1 \
	DOTFILES_SAFE_DEFAULTS=1 \
	DOTFILES_HOST_CONFIG="$work/full/config/dotfiles/host.toml" \
	DOTFILES_CAPABILITIES_JSON="$work/full/caps.json" \
	chezmoi init \
		--source "$repo_root" \
		--config "$work/full/config/chezmoi/chezmoi.toml" \
		--persistent-state "$work/full/state/chezmoi/chezmoistate.boltdb" \
		--destination "$work/full/home" \
		--apply --no-tty --force
[[ ! -e "$work/full/home/.config/hypr/config/gaming.lua" ]]
[[ ! -e "$work/full/home/.local/bin/game-run" ]]
[[ ! -e "$work/full/config/qmd/index.yml" ]]
[[ -f "$work/full/home/.config/restic/dotfiles.paths" ]]

# 4. Linux ai-only mode deploys zero desktop files
run_chezmoi_case ai_only ai-only '' '{"schema":1,"gpu_vendors":[],"monitors":[],"backlights":[],"inputs":[]}'
[[ ! -e "$work/ai_only/home/.bashrc" ]]
[[ ! -e "$work/ai_only/home/.config/hypr/hyprland.lua" ]]
[[ ! -e "$work/ai_only/home/.local/bin/dotf" ]]

# 4b. Old-style chezmoi.toml without excluded_paths still excludes and cleans deselected bundles on `chezmoi apply`
old_cfg="$work/old_apply"
mkdir -p "$old_cfg/home/.local/bin" "$old_cfg/config/chezmoi" "$old_cfg/state/chezmoi" "$old_cfg/cache" "$old_cfg/data" "$old_cfg/runtime"
chmod 700 "$old_cfg/runtime"
cat >"$old_cfg/config/chezmoi/chezmoi.toml" <<EOF
sourceDir = "$repo_root"

[data]
  mode = "desktop"
  bundles = []
  gpu_nvidia = false
  ai_clients = "claude,antigravity"
EOF
: >"$old_cfg/home/.local/bin/game-run"
env \
	HOME="$old_cfg/home" \
	XDG_CONFIG_HOME="$old_cfg/config" \
	XDG_STATE_HOME="$old_cfg/state" \
	XDG_CACHE_HOME="$old_cfg/cache" \
	XDG_DATA_HOME="$old_cfg/data" \
	XDG_RUNTIME_DIR="$old_cfg/runtime" \
	DOTFILES_SKIP_PACKAGES=1 \
	DOTFILES_SKIP_AI=1 \
	DOTFILES_SKIP_RELOAD=1 \
	chezmoi apply \
		--source "$repo_root" \
		--config "$old_cfg/config/chezmoi/chezmoi.toml" \
		--persistent-state "$old_cfg/state/chezmoi/chezmoistate.boltdb" \
		--destination "$old_cfg/home" \
		--no-tty --force
[[ ! -e "$old_cfg/home/.local/bin/game-run" ]]
[[ ! -e "$old_cfg/home/.config/systemd/user/restic-backup.timer" ]]
[[ ! -e "$old_cfg/home/.config/fish/functions/dgpu.fish" ]]

# 5. Repeated chezmoi apply keeps shared .config/noctalia and .config/restic at 0755 without conflicts
perm_case="$work/perm_idempotent"
mkdir -p \
	"$perm_case/home/.config/chezmoi" \
	"$perm_case/home/.config/dotfiles" \
	"$perm_case/state/dotfiles/hardware" \
	"$perm_case/cache" \
	"$perm_case/data" \
	"$perm_case/runtime"
chmod 700 "$perm_case/runtime"
cat >"$perm_case/home/.config/dotfiles/host.toml" <<'EOF'
schema = 1
bundles = ["backup"]

[backup]
repository = "/tmp/restic-test"

[noctalia.location]
auto_locate = false
latitude = 40.0
longitude = -3.0
custom_schedule = false
sunrise = "07:30"
sunset = "20:30"

[noctalia.screen_recorder]
resolution = "1920x1080"
frame_rate = 60
EOF
printf '%s\n' '{"schema":1,"gpu_vendors":[],"monitors":[],"backlights":[],"inputs":[]}' \
	>"$perm_case/state/dotfiles/hardware/capabilities.json"
perm_env=(
	HOME="$perm_case/home"
	XDG_CONFIG_HOME="$perm_case/home/.config"
	XDG_STATE_HOME="$perm_case/state"
	XDG_CACHE_HOME="$perm_case/cache"
	XDG_DATA_HOME="$perm_case/data"
	XDG_RUNTIME_DIR="$perm_case/runtime"
	DOTFILES_MODE=desktop
	DOTFILES_SKIP_PACKAGES=1
	DOTFILES_SKIP_AI=1
	DOTFILES_SKIP_RELOAD=1
	DOTFILES_SAFE_DEFAULTS=1
	DOTFILES_HOST_CONFIG="$perm_case/home/.config/dotfiles/host.toml"
	DOTFILES_CAPABILITIES_JSON="$perm_case/state/dotfiles/hardware/capabilities.json"
)
perm_chezmoi_args=(
	--source "$repo_root"
	--config "$perm_case/home/.config/chezmoi/chezmoi.toml"
	--persistent-state "$perm_case/state/chezmoi/chezmoistate.boltdb"
	--destination "$perm_case/home"
)
env "${perm_env[@]}" chezmoi init "${perm_chezmoi_args[@]}" --apply --no-tty </dev/null
for run in 1 2; do
	if ! output="$(env "${perm_env[@]}" chezmoi apply "${perm_chezmoi_args[@]}" --no-tty </dev/null 2>&1)"; then
		printf 'FAIL: chezmoi apply falló en ejecución %s:\n%s\n' "$run" "$output" >&2
		exit 1
	fi
	if [[ -n "$output" ]]; then
		printf 'FAIL: chezmoi apply produjo salida en ejecución %s:\n%s\n' "$run" "$output" >&2
		exit 1
	fi
done
if ! diff_output="$(env "${perm_env[@]}" chezmoi diff "${perm_chezmoi_args[@]}" --exclude=scripts --no-tty </dev/null 2>&1)"; then
	printf 'FAIL: chezmoi diff falló:\n%s\n' "$diff_output" >&2
	exit 1
fi
if [[ -n "$diff_output" ]]; then
	printf 'FAIL: chezmoi diff detectó cambios inesperados:\n%s\n' "$diff_output" >&2
	exit 1
fi
[[ "$(stat -c '%a' "$perm_case/home/.config/noctalia")" == 755 ]]
[[ "$(stat -c '%a' "$perm_case/home/.config/restic")" == 755 ]]
[[ "$(stat -c '%a' "$perm_case/home/.config/noctalia/zz-host-overrides.toml")" == 600 ]]
[[ "$(stat -c '%a' "$perm_case/home/.config/restic/repository")" == 600 ]]

# 6. Full hermetic lint (including Hyprland/Noctalia/Kanata validators when installed)
DOTFILES_CAPABILITIES_JSON="$work/base/caps.json" "$repo_root/scripts/chezmoi-lint.sh"

# 7. run_after_40-reload.sh bootstraps disabled kanata.service once when uinput is accessible
reload_dir="$work/reload_kanata"
reload_home="$reload_dir/home"
reload_bin="$reload_dir/bin"
reload_log="$reload_dir/systemctl.log"
reload_script="$reload_dir/40-reload.sh"
uinput_ok="$reload_dir/uinput"
mkdir -p "$reload_home/.config/systemd/user" "$reload_home/.config/kanata" "$reload_bin"
: >"$reload_home/.config/systemd/user/kanata.service"
: >"$reload_home/.config/kanata/config.kbd"
: >"$uinput_ok"

chezmoi execute-template \
	--source "$repo_root" \
	--init \
	--override-data '{"mode":"desktop","bundles":[],"gpu_nvidia":false,"ai_clients":"all"}' \
	<"$repo_root/home/.chezmoiscripts/run_after_40-reload.sh.tmpl" >"$reload_script"
chmod +x "$reload_script"

cat >"$reload_bin/kanata" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF
cat >"$reload_bin/systemctl" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >>"$FAKE_SYSTEMCTL_LOG"
case "$*" in
	"--user show-environment" | "--user daemon-reload")
		exit 0
		;;
	"--user enable --now kanata.service")
		exit "${FAKE_ENABLE_RC:-0}"
		;;
	"--user is-enabled kanata.service")
		printf '%s\n' "$FAKE_KANATA_STATE"
		[[ "$FAKE_KANATA_STATE" == enabled ]]
		exit
		;;
	"--user is-enabled t3-updates-watch.service")
		printf '%s\n' "${FAKE_WATCH_STATE:-disabled}"
		[[ "${FAKE_WATCH_STATE:-disabled}" == enabled ]]
		exit
		;;
esac
exit 0
EOF
chmod +x "$reload_bin/kanata" "$reload_bin/systemctl"

run_reload_case() {
	local case_name=$1 state=$2 uinput_path=$3 state_dir=$4 enable_rc=${5:-0}
	local stderr_file="$reload_dir/stderr-$case_name.log"
	: >"$reload_log"
	env \
		PATH="$reload_bin:$PATH" \
		HOME="$reload_home" \
		XDG_STATE_HOME="$state_dir" \
		DOTFILES_SKIP_RELOAD=0 \
		DOTFILES_KANATA_UINPUT="$uinput_path" \
		FAKE_SYSTEMCTL_LOG="$reload_log" \
		FAKE_KANATA_STATE="$state" \
		FAKE_ENABLE_RC="$enable_rc" \
		HYPRLAND_INSTANCE_SIGNATURE="" \
		bash "$reload_script" >/dev/null 2>"$stderr_file"
}

run_reload_case bootstrap_disabled disabled "$uinput_ok" "$reload_dir/state-bootstrap"
[[ "$(grep -cxF -- '--user enable --now kanata.service' "$reload_log")" -eq 1 ]]
[[ -f "$reload_dir/state-bootstrap/dotfiles/kanata-service-bootstrapped" ]]

run_reload_case opt_out_after_bootstrap disabled "$uinput_ok" "$reload_dir/state-bootstrap"
if grep -qxF -- '--user enable --now kanata.service' "$reload_log"; then exit 1; fi

run_reload_case already_enabled enabled "$uinput_ok" "$reload_dir/state-enabled"
if grep -qxF -- '--user enable --now kanata.service' "$reload_log"; then exit 1; fi
[[ -f "$reload_dir/state-enabled/dotfiles/kanata-service-bootstrapped" ]]

run_reload_case missing_uinput disabled "$reload_dir/missing-uinput" "$reload_dir/state-missing-uinput"
if grep -qxF -- '--user enable --now kanata.service' "$reload_log"; then exit 1; fi
grep -Fq 'kanata.service is disabled' "$reload_dir/stderr-missing_uinput.log"
[[ ! -e "$reload_dir/state-missing-uinput/dotfiles/kanata-service-bootstrapped" ]]

run_reload_case enable_fails disabled "$uinput_ok" "$reload_dir/state-enable-fails" 1
[[ "$(grep -cxF -- '--user enable --now kanata.service' "$reload_log")" -eq 1 ]]
grep -Fq 'Could not enable kanata.service' "$reload_dir/stderr-enable_fails.log"
[[ ! -e "$reload_dir/state-enable-fails/dotfiles/kanata-service-bootstrapped" ]]

# 8. run_after_40-reload.sh enables the T3 webhook watcher once, only where it is configured
if grep -Fq 't3-updates-watch.service' "$reload_log"; then exit 1; fi
mkdir -p "$reload_home/.claude/hooks" "$reload_home/.config/t3-updates"
: >"$reload_home/.config/systemd/user/t3-updates-watch.service"
: >"$reload_home/.claude/hooks/t3-updates-webhook.py"
: >"$reload_home/.config/t3-updates/url"
run_reload_case watch_unconfigured enabled "$uinput_ok" "$reload_dir/state-watch"
if grep -Fq 't3-updates-watch.service' "$reload_log"; then exit 1; fi
: >"$reload_home/.config/t3-updates/secret"
run_reload_case watch_bootstrap enabled "$uinput_ok" "$reload_dir/state-watch"
grep -qxF -- '--user enable --now t3-updates-watch.service' "$reload_log"
run_reload_case watch_opt_out enabled "$uinput_ok" "$reload_dir/state-watch"
if grep -Eq -- '(enable --now|restart) t3-updates-watch.service' "$reload_log"; then exit 1; fi
FAKE_WATCH_STATE=enabled run_reload_case watch_enabled enabled "$uinput_ok" "$reload_dir/state-watch-enabled"
grep -qxF -- '--user restart t3-updates-watch.service' "$reload_log"
[[ -f "$reload_dir/state-watch-enabled/dotfiles/t3-updates-watch-bootstrapped" ]]

printf '%s\n' 'PASS: Chezmoi apply hermético (base, bundles, remove, ai-only, staged perms, lint, reload-kanata)'
