# Composición de hosts

Cada instalación se resuelve como:

```text
base + capacidades detectadas + bundles elegidos + preferencias locales
```

No existen perfiles ni aliases por clase de equipo. Un portátil puede usar
gaming y un equipo de sobremesa puede omitirlo.

## Fuentes de verdad

- `dotfiles.toml` declara base, bundles, capacidades y versiones mínimas compatibles (nunca pins).
- `.chezmoiroot` apunta a `home/`, que contiene el árbol gestionado por Chezmoi.
- `home/.chezmoi.toml.tmpl` resuelve los datos del equipo (`mode`, `bundles`, `gpu_nvidia`, `ai_clients`) mediante `scripts/dotfiles_host.py chezmoi-data`.
- `home/.chezmoiignore` filtra scripts por SO, modo (`desktop` vs `ai-only`), bundles inactivos y capacidad `gpu-nvidia`.
- `home/.chezmoiremove` retira activos históricos ya eliminados de `home/`.
- `home/.chezmoiscripts/run_onchange_after_16-bundle-cleanup.sh.tmpl` retira archivos de bundles/capacidades desactivados (porque `.chezmoiignore` omite archivos antes de `.chezmoiremove`).
- `scripts/dotfiles_host.py` detecta hardware de forma aislada y genera fragmentos locales de Hyprland, audio, QMD, Restic y Noctalia.
- `$XDG_CONFIG_HOME/dotfiles/host.toml` guarda elecciones locales con permisos privados.
- `$XDG_STATE_HOME/dotfiles/hardware/capabilities.json` y `$XDG_STATE_HOME/dotfiles/generated/` contienen estado derivado reemplazable.
- `packages.csv`, `flatpaks.csv` y `flatpak-remotes.csv` declaran paquetes y procedencia.

## Ciclo de vida Chezmoi (`home/.chezmoiscripts/`)

1. `run_onchange_before_10-packages.sh.tmpl` (solo Linux `desktop`): si cambian los manifiestos o `bundles`, valida compatibilidad mínima (`vercmp`, incluyendo la transición `minimum` / `stable_minimum` de Noctalia), actualiza CachyOS completo con Shelly antes de instalar paquetes faltantes, permite reintentar o saltar un paquete AUR fallido en modo interactivo e instala Flatpaks de usuario.
2. `run_before_15-host-generated.sh.tmpl` (solo Linux `desktop`): ejecuta `dotfiles_host.py detect` (si falta `capabilities.json`) y `resolve --write --install-staged`.
3. Aplicación de archivos de `home/` con resolución interactiva nativa de Chezmoi.
4. `run_onchange_after_16-bundle-cleanup.sh.tmpl` (solo Linux `desktop`): elimina rutas exactas de bundles desactivados.
5. `run_onchange_after_20-mise.sh.tmpl` (solo Linux `desktop`): ejecuta `mise install --yes` cuando cambia `config.toml` (Node + Engram).
6. `run_onchange_after_30-ai.sh.tmpl` / `.ps1.tmpl`: invoca `scripts/sync-ai.py` (o `scripts/ai-setup.ps1` en Windows) cuando cambian `ai/`, los scripts de sync o `ai-rules.local.md`.
7. `run_after_40-reload.sh.tmpl` (solo Linux `desktop`): recarga systemd de usuario, reconcilia `audio-route-manager.service`, prepara el tema dinámico de Thunderbird si está instalado y recarga Hyprland si hay sesión activa.

## Resolución segura

`dotf host detect` no modifica el sistema. `dotf host configure` usa `gum` (checkboxes, inputs con reintento y confirmaciones) o fallback de consola estándar para pantallas, teclado, touchpad, bundles, ubicación/horario de Noctalia y formato del grabador. Tras guardar `host.toml`, `dotf host configure` y `dotf host refresh` actualizan automáticamente `chezmoi.toml` con `chezmoi init --source`.

Al resolver fragmentos de Hyprland, tienen prioridad los generados bajo `$XDG_STATE_HOME/dotfiles/generated/hypr`, después `$XDG_CONFIG_HOME/hypr`.

## Bundles

| Bundle | Propósito |
|---|---|
| `gaming-core` | Steam, runtime de CachyOS, Proton, Gamescope y MangoHud |
| `gaming-launchers` | Heroic, Lutris, Faugus y ProtonPlus |
| `gaming-tools` | Ludusavi, benchmark y wrappers |
| `backup` | Restic, rclone y operaciones de copia voluntarias |
| `local-ai` | Herramientas locales opcionales (dictado con Whisper) |
| `productivity-extra` | Utilidades de productividad opcionales |

## Fronteras de seguridad

- `system-etc/` no participa en `chezmoi apply` ni en `dotf up`. Requiere `just check-system MODULO` y `just apply-system MODULO` con backup y confirmación explícita.
- CHWD sigue siendo responsable de los controladores NVIDIA. La composición no toca arranque, initramfs, Btrfs, ZRAM, firmware, PWM ni `/etc`.
- Nunca se usa el atributo `exact_` de Chezmoi sobre directorios compartidos con estado vivo de aplicaciones (`.config/noctalia`, `.config/fish`, `.config/nvim`, `.claude`, `.codex`, `.gemini`, `.local/bin`, etc.).
