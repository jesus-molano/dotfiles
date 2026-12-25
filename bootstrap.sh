#!/usr/bin/env bash
# Bootstrap de un solo comando para Linux (CachyOS desktop o solo IA en otro Linux).
# Uso: curl -fsSL https://raw.githubusercontent.com/jesus-molano/dotfiles/main/bootstrap.sh | bash
set -euo pipefail

REPO_HTTPS="${DOTFILES_REPO_URL:-https://github.com/jesus-molano/dotfiles.git}"
DOTFILES_DIR="${DOTFILES_DIR:-$HOME/.dotfiles}"

info() { printf '\033[1;34m[INFO]\033[0m %s\n' "$*"; }
ok() { printf '\033[1;32m[OK]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[AVISO]\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m[ERROR]\033[0m %s\n' "$*" >&2; exit 1; }

[[ $EUID -ne 0 ]] || die "Ejecuta bootstrap.sh como usuario normal, no como root."

is_cachyos() {
	command -v pacman >/dev/null 2>&1 && [[ -f /etc/pacman.conf ]] && grep -q '\[cachyos' /etc/pacman.conf
}

install_cachyos_prereqs() {
	local -a missing=()
	local pkg
	for pkg in chezmoi gum git base-devel python just; do
		pacman -Q "$pkg" >/dev/null 2>&1 || missing+=("$pkg")
	done
	((${#missing[@]})) || return 0

	info "Instalando prerrequisitos: ${missing[*]}"
	if command -v shelly >/dev/null 2>&1; then
		if command -v pkexec >/dev/null 2>&1 && [[ -n "${WAYLAND_DISPLAY:-}${DISPLAY:-}" ]]; then
			pkexec /usr/bin/shelly install standard --no-confirm "${missing[@]}"
		else
			shelly install standard "${missing[@]}"
		fi
	else
		local -a needed=(shelly "${missing[@]}")
		if command -v pkexec >/dev/null 2>&1 && [[ -n "${WAYLAND_DISPLAY:-}${DISPLAY:-}" ]]; then
			pkexec /usr/bin/pacman -S --needed --noconfirm "${needed[@]}"
		else
			sudo /usr/bin/pacman -S --needed "${needed[@]}"
		fi
	fi
}

clone_or_check_repo() {
	if [[ -d "$DOTFILES_DIR/.git" ]]; then
		local branch
		branch="$(git -C "$DOTFILES_DIR" branch --show-current)"
		info "Checkout existente en $DOTFILES_DIR (rama: ${branch:-detached})."
		if [[ "$branch" != main ]]; then
			warn "El checkout no está en 'main'. Se conserva tal cual."
		fi
		return 0
	fi
	if [[ -e "$DOTFILES_DIR" ]]; then
		die "Existe $DOTFILES_DIR pero no es un repositorio Git. Revísalo antes de continuar."
	fi
	info "Clonando $REPO_HTTPS en $DOTFILES_DIR..."
	git clone --branch main "$REPO_HTTPS" "$DOTFILES_DIR"
}

main() {
	if is_cachyos; then
		info "Detectado CachyOS (modo escritorio completo)."
		install_cachyos_prereqs
		clone_or_check_repo
		info "Iniciando configuración y despliegue con Chezmoi..."
		local host_cfg="${XDG_CONFIG_HOME:-$HOME/.config}/dotfiles/host.toml"
		if [[ ! -f "$host_cfg" && -t 0 && -t 1 ]]; then
			info "Primera instalación: se abrirá el asistente de configuración del equipo."
			python3 "$DOTFILES_DIR/scripts/dotfiles_host.py" --repo "$DOTFILES_DIR" configure --interactive
		fi
		chezmoi init --source "$DOTFILES_DIR" --apply
		local skipped_log="${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles/last-skipped-packages.txt"
		if [[ -s "$skipped_log" ]]; then
			warn "Paquetes AUR saltados: $(paste -sd' ' "$skipped_log")"
		fi
		ok "Instalación completada. Usa 'dotf' (TUI) o 'dotf up' para futuras actualizaciones."
		info "Reinicia la sesión si cambiaste shell, teclado o variables de entorno."
	else
		warn "No se detectó CachyOS. Se instalará únicamente la capa de IA."
		command -v git >/dev/null 2>&1 || die "Instala git antes de continuar."
		command -v python3 >/dev/null 2>&1 || die "Instala Python 3.11+ antes de continuar."
		clone_or_check_repo
		if command -v chezmoi >/dev/null 2>&1; then
			DOTFILES_MODE=ai-only chezmoi init --source "$DOTFILES_DIR" --apply
		else
			bash "$DOTFILES_DIR/scripts/ai-setup.sh" apply
		fi
		ok "Capa de IA instalada."
	fi
}

main "$@"
