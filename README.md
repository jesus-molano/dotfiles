# Dotfiles de CachyOS + Hyprland + Noctalia

Configuración personal y portable de CachyOS, Hyprland (Lua) y Noctalia gestionada con **Chezmoi**, **`dotf`** (TUI con `gum`) y una capa de **IA cross-platform** (`ai/` + `sync-ai.py`) compatible con Linux y Windows.

```text
base + capacidades detectadas + bundles elegidos + preferencias locales
```

No hay perfiles rígidos de portátil o sobremesa. El hardware describe posibilidades; las preferencias viven fuera de Git en `$XDG_CONFIG_HOME/dotfiles/host.toml`.

## Guías

| Necesidad | Documento |
|---|---|
| Instalar, actualizar y migrar desde Stow | este README |
| Composición, capacidades y bundles | [COMPOSITION.md](COMPOSITION.md) |
| Recuperación y backups | [docs/RECOVERY.md](docs/RECOVERY.md) |
| Secretos y Restic | [docs/BACKUP-AND-SECRETS.md](docs/BACKUP-AND-SECRETS.md) |
| Archivos en `/etc` | [docs/SYSTEM-ETC.md](docs/SYSTEM-ETC.md) |
| Node, Python, Android e IA | [docs/TOOLCHAIN.md](docs/TOOLCHAIN.md) |
| Reglas, skills, roles, hooks y Windows | [docs/ai.md](docs/ai.md) |
| Atajos y uso del escritorio | [docs/DESKTOP-WORKFLOW.md](docs/DESKTOP-WORKFLOW.md) |
| Gaming | [GAMING.md](GAMING.md) |

## Instalación nueva en 1 comando

### CachyOS (o Arch con repositorios de CachyOS)

```bash
curl -fsSL https://raw.githubusercontent.com/jesus-molano/dotfiles/main/bootstrap.sh | bash
```

El script instala `chezmoi`, `gum`, `git`, `base-devel`, `python` y `just` (si faltan), clona `~/.dotfiles` en `main` y lanza `chezmoi init --source ~/.dotfiles --apply`, que:
1. Abre el asistente interactivo con `gum` (checkboxes para bundles, teclado, monitores, Noctalia y Restic si aplica).
2. Actualiza/instala paquetes nativos, AUR (con opción de reintentar/saltar si alguno falla) y Flatpaks solo cuando cambia el catálogo o los bundles.
3. Genera los fragmentos locales de Hyprland/Noctalia/audio e instala los archivos gestionados desde `home/`.
4. Ejecuta `mise install` (Node + Engram) y `sync-ai.py` (reglas, skills, roles, hooks y MCP para Claude, Codex y Antigravity).
5. Recarga systemd de usuario y Hyprland.

En otro Linux sin repositorios de CachyOS, `bootstrap.sh` detecta el entorno y despliega únicamente la capa de IA.

### Windows (solo capa de IA, sin admin ni WSL)

Desde una PowerShell normal (no lanzada desde una app MSIX):

```powershell
irm https://raw.githubusercontent.com/jesus-molano/dotfiles/main/bootstrap.ps1 | iex
```

El asistente permite elegir:
- **Modo Chezmoi:** actualizaciones futuras con `chezmoi update`.
- **Modo Standalone:** solo Git + Python 3.11+ (`scripts/ai-setup.ps1`), sin binarios adicionales en equipos corporativos.

También ofrece crear `%USERPROFILE%\.config\dotfiles\ai-rules.local.md` e instalar `engram.exe` con SHA-256 verificado desde `ai/runtime-sources.json`.

## Uso diario y actualizaciones

```bash
dotf          # Abre la TUI guiada (con gum)
dotf up       # Pull seguro + chezmoi apply + IA + salud rápida (doctor)
dotf apply    # Aplica cambios con Chezmoi
dotf diff     # Muestra cambios pendientes (Chezmoi + IA)
dotf doctor   # Auditoría rápida del equipo vivo
dotf host     # detect | configure | show | refresh | export
dotf ai       # plan | sync | check | rules
dotf system   # Submenú para /etc, timers Restic y Whisper (con confirmación explícita)
```

En cualquier conflicto al aplicar archivos de IA (`sync-ai.py --interactive`), el instalador pregunta si adoptar, usar la versión del repo (con backup privado), ver el diff o conservar tu versión local en vez de abortar.

## Migración única desde GNU Stow (equipos existentes)

Tras mergear esta rama en `main` y hacer `git pull --ff-only`:

```bash
./scripts/migrate-from-stow.sh --check   # previsualiza los symlinks que se sustituirán
./scripts/migrate-from-stow.sh --apply   # respalda la lista, retira solo symlinks de Stow y aplica Chezmoi
```

Conserva `host.toml`, archivos personales, secretos y enlaces de skills de `sync-ai.py`.

## Límites

- La instalación normal no cambia CHWD, drivers NVIDIA, kernel, initramfs, arranque, Btrfs, ZRAM, firmware, PWM ni `/etc`.
- `system-etc/` se gestiona siempre aparte con `just check-system MODULO` y `just apply-system MODULO`.
- No se despliega desde worktrees ni ramas sin mergear: `~/.dotfiles` en `main` es la única fuente de despliegue.

## Comandos de desarrollo y CI

```bash
just list            # Composición resuelta (safe-defaults)
just packages        # Paquetes efectivos
just check           # Simulación hermética con Chezmoi + Hyprland/Noctalia/Kanata
just ci              # Suite reproducible (shellcheck, Python, Fish, Zellij, skills, tests)
just ai-plan         # Vista previa de sync-ai.py
just ai-sync         # Sincronización interactiva de IA
just ai-check        # Verificación completa de IA, sandbox y tests
just skills-check    # Validación de skills y roles renderizados de Codex
```

GitHub Actions ejecuta `reproducible` (Arch Linux con `chezmoi` y `gum`), `windows_ai` (Windows nativo: `ai-setup.ps1` standalone + Chezmoi solo IA) y `cachyos_packages` (catálogo nativo rolling de CachyOS).

Este repositorio personal no declara una licencia de software.
