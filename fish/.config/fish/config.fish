source /usr/share/cachyos-fish-config/cachyos-config.fish

# Editor común para shell, Git, Codex y comandos elevados.
set -gx EDITOR nvim
set -gx VISUAL nvim
set -gx SUDO_EDITOR nvim

# Sin saludo adicional.
function fish_greeting
end

# Noctalia reemplaza este archivo en cada rotación de tema.
set -gx STARSHIP_CONFIG "$HOME/.config/noctalia/generated/starship.toml"
set -gx BAT_THEME "project-atlas"
if not test -r "$STARSHIP_CONFIG"
    set -gx STARSHIP_CONFIG "$HOME/.config/starship.toml"
end

# Binarios globales explícitos de pnpm. La versión de Node la decide mise.
set -gx PNPM_HOME "$HOME/.local/share/pnpm"
fish_add_path -g "$PNPM_HOME"

# Android SDK local: exporta rutas solo en equipos que lo tengan instalado.
if test -d "$HOME/.local/share/android-sdk"
    set -gx ANDROID_HOME "$HOME/.local/share/android-sdk"
    set -gx ANDROID_SDK_ROOT "$ANDROID_HOME"
    set -gx ANDROID_AVD_HOME "$HOME/.config/.android/avd"
    fish_add_path -g "$ANDROID_HOME/platform-tools" "$ANDROID_HOME/cmdline-tools/latest/bin"
end

# direnv
if command -q direnv
    direnv hook fish | source
end

# El agente SSH no exporta secretos de aplicación al shell.
if test -S "$HOME/.1password/agent.sock"
    set -gx SSH_AUTH_SOCK "$HOME/.1password/agent.sock"
end

if command -q zoxide
    zoxide init fish | source
end
if command -q starship
    starship init fish | source
end
if status is-interactive; and command -q atuin
    atuin init fish --disable-ai | source
end
fish_add_path -g "$HOME/.local/bin"

# Activa mise después de todos los cambios explícitos de PATH para que la
# versión seleccionada por proyecto conserve precedencia.
if status is-interactive; and command -q mise
    mise activate fish | source
end

# Abreviaturas sin reemplazar comandos comunes como test, build o lint.
abbr -a p pnpm
abbr -a px 'pnpm dlx'
abbr -a g 'git'
abbr -a gs 'git status'
abbr -a gd 'git diff'
abbr -a gl 'git log --oneline -20'
abbr -a lg 'lazygit'
abbr -a tvg 'tv git-repos'
abbr -a tvt 'tv text'
abbr -a aip 'ai-provider'
abbr -a aiv 'agy agentview'
abbr -a agp 'agy -i --mode plan'
abbr -a zai 'zellij -l ai'
