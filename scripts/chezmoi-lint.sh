#!/usr/bin/env bash
# Hermetic Chezmoi simulation in a temporary HOME and validator check.
set -euo pipefail

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
host_config=${1:-${DOTFILES_HOST_CONFIG:-}}
capabilities=${2:-${DOTFILES_CAPABILITIES_JSON:-}}
if [[ -z "$host_config" ]]; then
	default_host="${XDG_CONFIG_HOME:-$HOME/.config}/dotfiles/host.toml"
	[[ -f "$default_host" ]] && host_config=$default_host
fi

runtime_root=${XDG_RUNTIME_DIR:-/tmp}
workspace="$(mktemp -d --tmpdir="$runtime_root" dotfiles-chezmoi-lint.XXXXXX)"
target="$workspace/home"
config_root="$workspace/config"
state_root="$workspace/state"
cache_root="$workspace/cache"
data_root="$workspace/data"
test_runtime="$workspace/runtime"
mkdir -p "$target" "$config_root/chezmoi" "$state_root/dotfiles" "$cache_root" "$data_root" "$test_runtime"
chmod 700 "$test_runtime"
cleanup() {
	[[ "$workspace" == "$runtime_root"/dotfiles-chezmoi-lint.* ]] || return 1
	rm -rf -- "$workspace"
}
trap cleanup EXIT

if [[ -z "$capabilities" ]]; then
	capabilities="$workspace/capabilities.json"
	python3 "$repo_root/scripts/dotfiles_host.py" --repo "$repo_root" detect >"$capabilities"
fi

if [[ -n "$host_config" && -f "$host_config" ]]; then
	mkdir -p "$config_root/dotfiles"
	cp -- "$host_config" "$config_root/dotfiles/host.toml"
fi

chezmoi_cfg="$config_root/chezmoi/chezmoi.toml"
chezmoi_env=(
	HOME="$target"
	XDG_CONFIG_HOME="$config_root"
	XDG_STATE_HOME="$state_root"
	XDG_CACHE_HOME="$cache_root"
	XDG_DATA_HOME="$data_root"
	XDG_RUNTIME_DIR="$test_runtime"
	DOTFILES_MODE=desktop
	DOTFILES_SKIP_PACKAGES=1
	DOTFILES_SKIP_AI=1
	DOTFILES_SKIP_RELOAD=1
	DOTFILES_SAFE_DEFAULTS=1
	DOTFILES_CAPABILITIES_JSON="$capabilities"
)
if [[ -n "$host_config" && -f "$host_config" ]]; then
	chezmoi_env+=(DOTFILES_HOST_CONFIG="$config_root/dotfiles/host.toml")
fi

env -u HYPRLAND_INSTANCE_SIGNATURE "${chezmoi_env[@]}" chezmoi init \
	--source "$repo_root" \
	--config "$chezmoi_cfg" \
	--persistent-state "$state_root/chezmoi/chezmoistate.boltdb" \
	--destination "$target" \
	--apply --no-tty

hypr_config="$target/.config/hypr/hyprland.lua"
if [[ ! -f "$hypr_config" ]]; then
	printf 'Temporary Chezmoi run did not create hyprland.lua: %s\n' "$hypr_config" >&2
	exit 2
fi

require_validators=${DOTFILES_REQUIRE_RUNTIME_VALIDATORS:-0}
validate_or_defer() {
	local command=$1 label=$2
	shift 2
	if command -v "$command" >/dev/null 2>&1; then
		"$@"
	elif [[ "$require_validators" == 1 ]]; then
		printf 'Missing required validator: %s (%s)\n' "$command" "$label" >&2
		return 1
	else
		printf 'WARN: validation deferred until %s (%s) is installed.\n' "$command" "$label" >&2
	fi
}

validator_env=(
	env HOME="$target"
	XDG_CONFIG_HOME="$config_root"
	XDG_STATE_HOME="$state_root"
	XDG_CACHE_HOME="$cache_root"
	XDG_DATA_HOME="$data_root"
	XDG_RUNTIME_DIR="$test_runtime"
)
validate_or_defer Hyprland Hyprland \
	"${validator_env[@]}" DOTFILES_DEPLOYED_HYPR_DIR="$target/.config/hypr" \
	DOTFILES_GENERATED_HYPR_DIR="$state_root/dotfiles/generated/hypr" \
	Hyprland --verify-config -c "$hypr_config"
validate_or_defer noctalia Noctalia \
	"${validator_env[@]}" noctalia config validate "$target/.config/noctalia"
validate_or_defer kanata Kanata \
	"${validator_env[@]}" kanata --check -c "$target/.config/kanata/config.kbd"
