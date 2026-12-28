#!/usr/bin/env bash
# shellcheck shell=bash

# Package manifest validation, resolution, compatibility checks, and installation.
# Usable both as a sourced library (by .chezmoiscripts/run_onchange_before_10-packages.sh)
# and directly as a CLI (--list, --check, --apply).

CACHYOS_REPOS_HINT='On vanilla Arch, add the CachyOS repositories first: https://wiki.cachyos.org/features/optimized_repos/'

_ops_info() { printf '\033[1;34m[INFO]\033[0m %s\n' "$*"; }
_ops_ok() { printf '\033[1;32m[OK]\033[0m %s\n' "$*"; }
_ops_warn() { printf '\033[1;33m[WARN]\033[0m %s\n' "$*"; }
_ops_die() {
	printf '\033[1;31m[ERROR]\033[0m %s\n' "$*" >&2
	exit 1
}

if ! declare -F info >/dev/null 2>&1; then info() { _ops_info "$@"; }; fi
if ! declare -F ok >/dev/null 2>&1; then ok() { _ops_ok "$@"; }; fi
if ! declare -F warn >/dev/null 2>&1; then warn() { _ops_warn "$@"; }; fi
if ! declare -F die >/dev/null 2>&1; then die() { _ops_die "$@"; }; fi

scope_is_valid() {
	[[ "${1:-}" =~ ^base$|^bundle:(gaming-core|gaming-launchers|gaming-tools|backup|local-ai|productivity-extra)$ ]]
}

validate_package_manifest() {
	local invalid=0
	local scope category package source extra duplicates
	[[ -f "$PACKAGES_CSV" ]] || die "Missing $PACKAGES_CSV."

	while IFS=, read -r scope category package source extra; do
		[[ -n "$scope" && "$category" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ &&
			"$package" =~ ^[A-Za-z0-9][A-Za-z0-9@+._-]*$ &&
			-n "$source" && -z "${extra:-}" ]] || {
			warn "Invalid row in packages.csv: ${scope:-?},${category:-?},${package:-?},${source:-?}"
			invalid=1
			continue
		}
		scope_is_valid "$scope" || {
			warn "Disallowed scope for $package: $scope"
			invalid=1
		}
		[[ "$source" == native || "$source" == aur ]] || {
			warn "Disallowed source for $package: $source"
			invalid=1
		}
		if [[ "$package" =~ (^|-)nvidia($|-) ]]; then
			warn "GPU package managed by CHWD and excluded from bootstrap: $package"
			invalid=1
		fi
	done <"$PACKAGES_CSV"

	duplicates="$(cut -d, -f3 "$PACKAGES_CSV" | sort | uniq -d)"
	if [[ -n "$duplicates" ]]; then
		warn "Duplicate packages in packages.csv: ${duplicates//$'\n'/ }"
		invalid=1
	fi
	((invalid == 0)) || die "Fix packages.csv before continuing."
}

validate_flatpak_manifests() {
	local invalid=0
	local remote url remote_extra scope category app_id branch app_extra duplicates duplicate_remotes
	[[ -f "$FLATPAK_REMOTES_CSV" ]] || die "Missing $FLATPAK_REMOTES_CSV."
	[[ -f "$FLATPAKS_CSV" ]] || die "Missing $FLATPAKS_CSV."

	while IFS=, read -r remote url remote_extra; do
		[[ -n "$remote" ]] || continue
		[[ "$remote" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ &&
			"$url" =~ ^https:// && -z "${remote_extra:-}" ]] || {
			warn "Invalid Flatpak remote: ${remote:-?},${url:-?}"
			invalid=1
		}
	done <"$FLATPAK_REMOTES_CSV"
	duplicate_remotes="$(cut -d, -f1 "$FLATPAK_REMOTES_CSV" | sed '/^$/d' | sort | uniq -d)"
	if [[ -n "$duplicate_remotes" ]]; then
		warn "Duplicate remotes in flatpak-remotes.csv: ${duplicate_remotes//$'\n'/ }"
		invalid=1
	fi

	while IFS=, read -r scope category app_id remote branch app_extra; do
		[[ -n "$scope" ]] || continue
		[[ -n "$category" &&
			"$app_id" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ &&
			"$remote" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ &&
			"$branch" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ &&
			-z "${app_extra:-}" ]] || {
			warn "Invalid Flatpak app: ${scope:-?},${category:-?},${app_id:-?},${remote:-?},${branch:-?}"
			invalid=1
			continue
		}
		scope_is_valid "$scope" || {
			warn "Disallowed Flatpak scope for $app_id: $scope"
			invalid=1
		}
		awk -F, -v requested="$remote" '$1 == requested { found = 1 } END { exit !found }' \
			"$FLATPAK_REMOTES_CSV" || {
			warn "Undeclared Flatpak remote for $app_id: $remote"
			invalid=1
		}
	done <"$FLATPAKS_CSV"

	duplicates="$(cut -d, -f3 "$FLATPAKS_CSV" | sed '/^$/d' | sort | uniq -d)"
	if [[ -n "$duplicates" ]]; then
		warn "Duplicate apps in flatpaks.csv: ${duplicates//$'\n'/ }"
		invalid=1
	fi
	((invalid == 0)) || die "Fix Flatpak manifests before continuing."
}

validate_manifest() {
	validate_package_manifest
	validate_flatpak_manifests
}

collect_packages() {
	local source=$1
	local scopes
	scopes="$(IFS='|'; printf '%s' "${PACKAGE_SCOPES[*]}")"
	awk -F, -v scopes="$scopes" -v source="$source" \
		'BEGIN { split(scopes, selected, "|"); for (i in selected) allowed[selected[i]]=1 } $4 == source && allowed[$1] { print $3 }' \
		"$PACKAGES_CSV" | sort -u
}

collect_flatpaks() {
	local scopes
	scopes="$(IFS='|'; printf '%s' "${PACKAGE_SCOPES[*]}")"
	awk -F, -v scopes="$scopes" \
		'BEGIN { split(scopes, selected, "|"); for (i in selected) allowed[selected[i]]=1 } allowed[$1] { print $3 "," $4 "," $5 }' \
		"$FLATPAKS_CSV" | sort -u
}

flatpak_remote_url() {
	local requested=$1
	awk -F, -v requested="$requested" '$1 == requested { print $2; exit }' \
		"$FLATPAK_REMOTES_CSV"
}

list_packages() {
	{
		collect_packages native
		collect_packages aur
		collect_flatpaks | cut -d, -f1
	} | sort -u
}

check_flatpaks() {
	local -a flatpaks=()
	mapfile -t flatpaks < <(collect_flatpaks)
	((${#flatpaks[@]})) || return 0

	printf 'Declared Flatpak apps: %s\n' "${#flatpaks[@]}"
	if ! command -v flatpak >/dev/null 2>&1; then
		warn "Flatpak is not installed yet; its native package will be installed before apps."
		return 0
	fi

	local spec app_id remote branch metadata
	for spec in "${flatpaks[@]}"; do
		IFS=, read -r app_id remote branch <<<"$spec"
		if ! flatpak remotes --user --columns=name 2>/dev/null | grep -Fxq -- "$remote"; then
			warn "Remote $remote is not configured; it will be added for the user on apply."
			continue
		fi
		if ! metadata="$(flatpak remote-info --user "$remote" "$app_id//$branch" 2>&1)"; then
			printf '%s\n' "$metadata" >&2
			die "Flatpak unavailable: $app_id//$branch on $remote."
		fi
		info "Flatpak available: $app_id//$branch ($remote)"
	done
}

check_packages() {
	local -a native_packages aur_packages
	mapfile -t native_packages < <(collect_packages native)
	mapfile -t aur_packages < <(collect_packages aur)

	info "Validating ${#native_packages[@]} repository packages..."
	local package_metadata
	if ! package_metadata="$(pacman -Si "${native_packages[@]}" 2>&1)"; then
		printf '%s\n' "$package_metadata" >&2
		die "Some native packages are unavailable in the configured repositories. $CACHYOS_REPOS_HINT"
	fi

	printf 'Native packages: %s\n' "${native_packages[*]}"
	printf 'AUR packages (Shelly review): %s\n' "${aur_packages[*]}"
	check_flatpaks
}

compatibility_requirements() {
	python3 - "$PLAN_JSON" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as stream:
    packages = json.load(stream).get("compatibility", {}).get("packages", {})
for package, requirement in sorted(packages.items()):
    print(
        package,
        requirement["minimum"],
        requirement.get("stable_minimum", "-"),
        requirement["source"],
        sep="\t",
    )
PY
}

check_runtime_compatibility() {
	local mode=${1:-available} package minimum stable_minimum source version floor comparison
	[[ "$mode" == available || "$mode" == installed ]] || die "Invalid compatibility mode: $mode"
	while IFS=$'\t' read -r package minimum stable_minimum source; do
		[[ -n "$package" ]] || continue
		version=''
		if version="$(pacman -Q "$package" 2>/dev/null | awk 'NR == 1 { print $2 }')" && [[ -n "$version" ]]; then
			:
		elif [[ "$mode" == available && "$source" == native ]]; then
			version="$(pacman -Sp --print-format '%v' "$package" 2>/dev/null | sed -n '1p')"
			[[ -n "$version" ]] || die "Could not resolve a candidate version for $package."
		elif [[ "$mode" == available && "$source" == aur ]]; then
			info "Compatibility check for $package deferred until Shelly builds the AUR package."
			continue
		else
			die "Missing required runtime: $package >= $minimum."
		fi
		floor=$minimum
		# Pacman sorts 5.0.0 below 5.0.0_beta.9; stable_minimum lets the contract
		# accept the stable release without weakening beta minimums.
		if [[ "$stable_minimum" != - && "$version" != *_beta.* ]]; then
			floor=$stable_minimum
		fi
		comparison="$(vercmp "$version" "$floor")"
		[[ "$comparison" =~ ^-?[0-9]+$ ]] || die "Could not compare version for $package."
		((comparison >= 0)) || die "$package $version is below compatible minimum $floor. Fully upgrade CachyOS and retry installation."
		info "Compatibility: $package $version >= $floor"
	done < <(compatibility_requirements)
}

prompt_aur_failure() {
	local package=$1 choice=''
	if command -v gum >/dev/null 2>&1; then
		choice="$(gum choose --header "AUR installation failed for $package. What do you want to do?" \
			"Retry" "Skip this package and continue" "Cancel")" || choice="Cancel"
	else
		printf 'AUR installation failed for %s.\n' "$package" >&2
		printf '  [r] Retry\n  [s] Skip this package and continue\n  [c] Cancel\nChoice [s]: ' >&2
		read -r choice || choice='c'
		case "${choice,,}" in
		r | retry) choice="Retry" ;;
		'' | s | skip) choice="Skip this package and continue" ;;
		*) choice="Cancel" ;;
		esac
	fi
	printf '%s\n' "$choice"
}

install_packages() {
	local -a native_packages aur_packages missing_native=() missing_aur=() skipped_aur=()
	local skipped_log="${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles/last-skipped-packages.txt"
	mapfile -t native_packages < <(collect_packages native)
	mapfile -t aur_packages < <(collect_packages aur)

	local package
	for package in "${native_packages[@]}"; do
		pacman -Q "$package" >/dev/null 2>&1 || missing_native+=("$package")
	done
	for package in "${aur_packages[@]}"; do
		pacman -Q "$package" >/dev/null 2>&1 || missing_aur+=("$package")
	done
	if ((${#missing_native[@]} || ${#missing_aur[@]})); then
		# Arch does not support partial upgrades: upgrade the whole system first.
		if command -v pkexec >/dev/null 2>&1 &&
			[[ -n "${WAYLAND_DISPLAY:-}${DISPLAY:-}" ]]; then
			if ((${#missing_native[@]})); then
				info "Polkit will fully upgrade CachyOS and install missing native packages."
				pkexec /usr/bin/shelly install standard --upgrade --no-confirm "${missing_native[@]}"
			else
				info "Polkit will fully upgrade CachyOS before building AUR packages."
				pkexec /usr/bin/shelly upgrade standard --no-confirm
			fi
		else
			warn "Graphical Polkit is unavailable; Shelly will prompt for sudo for the full upgrade."
			if ((${#missing_native[@]})); then
				shelly install standard --upgrade "${missing_native[@]}"
			else
				shelly upgrade standard
			fi
		fi
	else
		info "All selected packages are already installed; skipping system upgrade."
	fi
	if ((${#aur_packages[@]})); then
		warn "Shelly will show the source of each AUR package before installing it."
		for package in "${aur_packages[@]}"; do
			if pacman -Q "$package" >/dev/null 2>&1; then
				info "AUR package already installed: $package"
				continue
			fi
			while true; do
				warn "AUR packages build as your user; Shelly may ask for sudo only to install the built package."
				info "Installing AUR package: $package"
				if shelly install aur "$package"; then
					break
				fi
				if [[ -t 0 && -t 1 ]]; then
					local action
					action="$(prompt_aur_failure "$package")"
					case "$action" in
					"Retry") continue ;;
					"Skip this package and continue")
						warn "Skipping $package; the rest of the installation will continue."
						skipped_aur+=("$package")
						break
						;;
					*) die "Installation cancelled after AUR failure for $package." ;;
					esac
				else
					die "AUR installation failed for $package."
				fi
			done
		done
	fi
	mkdir -p "$(dirname "$skipped_log")"
	if ((${#skipped_aur[@]})); then
		printf '%s\n' "${skipped_aur[@]}" >"$skipped_log"
		warn "Skipped AUR packages: ${skipped_aur[*]}"
	else
		rm -f -- "$skipped_log"
	fi
}

install_flatpaks() {
	local -a flatpaks=()
	mapfile -t flatpaks < <(collect_flatpaks)
	((${#flatpaks[@]})) || return 0
	command -v flatpak >/dev/null 2>&1 || die "Flatpak was not installed after the native package transaction."

	local spec app_id remote branch remote_url
	for spec in "${flatpaks[@]}"; do
		IFS=, read -r app_id remote branch <<<"$spec"
		remote_url="$(flatpak_remote_url "$remote")"
		[[ -n "$remote_url" ]] || die "No URL declared for Flatpak remote $remote."
		flatpak remote-add --user --if-not-exists "$remote" "$remote_url" ||
			die "Could not configure Flatpak remote $remote for the user."
		if flatpak info --user "$app_id//$branch" >/dev/null 2>&1; then
			info "Flatpak already installed for user: $app_id//$branch"
			continue
		fi
		info "Installing Flatpak for user: $app_id//$branch ($remote)"
		flatpak install --user --noninteractive --assumeyes "$remote" "$app_id//$branch" ||
			warn "Could not install Flatpak $app_id//$branch; deployment continues."
	done
}

_install_package_ops_main() {
	local mode='' repo_root='' host_config='' caps_json='' safe_defaults=0
	while (($#)); do
		case "$1" in
		--list | --check | --apply) mode=$1 ;;
		--repo)
			(($# >= 2)) || die "Missing argument for --repo"
			repo_root=$2
			shift
			;;
		--host-config)
			(($# >= 2)) || die "Missing argument for --host-config"
			host_config=$2
			shift
			;;
		--capabilities)
			(($# >= 2)) || die "Missing argument for --capabilities"
			caps_json=$2
			shift
			;;
		--safe-defaults) safe_defaults=1 ;;
		*) die "Unknown argument: $1" ;;
		esac
		shift
	done
	[[ -n "$mode" ]] || die "Usage: install_package_ops.sh {--list|--check|--apply} [--repo PATH] [--safe-defaults]"
	repo_root=${repo_root:-"$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)"}
	PACKAGES_CSV="$repo_root/packages.csv"
	FLATPAKS_CSV="$repo_root/flatpaks.csv"
	FLATPAK_REMOTES_CSV="$repo_root/flatpak-remotes.csv"

	local -a resolver=(python3 "$repo_root/scripts/dotfiles_host.py" --repo "$repo_root" resolve)
	[[ -n "$host_config" ]] && resolver+=(--host-config "$host_config")
	[[ -n "$caps_json" ]] && resolver+=(--capabilities "$caps_json")
	((safe_defaults)) && resolver+=(--safe-defaults)
	PLAN_JSON="$(mktemp "${TMPDIR:-/tmp}/dotfiles-pkg-plan.XXXXXX")"
	trap 'rm -f -- "$PLAN_JSON"' EXIT
	"${resolver[@]}" >"$PLAN_JSON" || die "Could not resolve composition."
	mapfile -t PACKAGE_SCOPES < <(python3 -c 'import json,sys; print(*json.load(open(sys.argv[1]))["package_scopes"], sep="\n")' "$PLAN_JSON")

	validate_manifest
	case "$mode" in
	--list) list_packages ;;
	--check)
		check_packages
		check_runtime_compatibility available
		;;
	--apply)
		[[ $EUID -ne 0 ]] || die "Run as a normal user, not root."
		command -v pacman >/dev/null || die "This operation requires Arch or CachyOS."
		command -v shelly >/dev/null || die "Shelly is not installed. $CACHYOS_REPOS_HINT"
		check_packages
		check_runtime_compatibility available
		install_packages
		check_runtime_compatibility installed
		install_flatpaks
		;;
	esac
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
	_install_package_ops_main "$@"
fi
