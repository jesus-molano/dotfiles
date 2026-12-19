# T3 Code

T3 Code controla agentes locales (`claude`, `codex`, `agy`) desde una única interfaz de escritorio, web o móvil. Cada host ejecuta su propio servicio en segundo plano y mantiene sus repositorios, credenciales, worktrees, navegador y emuladores.

## Arquitectura

- Ejecuta un servicio `t3` en segundo plano por cada máquina host (`CachyOS Personal` y, si la política corporativa lo permite, el PC de trabajo Windows).
- En la app de escritorio, desactiva **Settings → Environments → Local environment**. Así cerrar ventanas no detiene agentes ni el acceso remoto.
- Si instalas `t3code.service` antes de abrir la app de escritorio por primera vez, la app falla con `This T3 home is unavailable` porque ambos procesos intentan adueñarse de `~/.t3`. Crea `~/.t3/userdata/desktop-settings.json` con `{"localEnvironmentEnabled": false}` (permisos `600`), abre la app y conéctala al servicio local con `t3 pair` desde tu terminal (o mediante `t3 up` + T3 Connect).
- Usa **Full access** como modo por defecto solo en hosts bajo tu control. Exige **Require approval for new devices** en cada entorno.
- No uses `tailscale funnel`: expone el plano de control a internet. Usa `tailscale serve` dentro de tu tailnet privada.

## Configuración en CachyOS

La composición base declara `tailscale` (repo nativo) y `t3code-bin` (AUR) en `packages.csv`. La CLI `t3` vive en `~/.local/bin/t3` para el servicio en segundo plano.

El archivo `~/.t3/service.env` (permisos `600`) define el puerto local y desactiva la telemetría:

```dotenv
T3CODE_PORT=3773
T3CODE_TELEMETRY_ENABLED=false
DO_NOT_TRACK=1
T3CODE_FEATURE_FLAGS=secret_providers
```

No fijes `T3CODE_HOST` a una IP externa: dejarlo en `127.0.0.1:3773` permite publicar el servicio mediante T3 Connect (`cloudflared`) y `tailscale serve` sin abrir puertos en LAN.

### Comandos principales

```bash
# Estado y mantenimiento del servicio
t3 service status
t3 service restart
t3 update
t3 doctor --dry-run

# Protección frente al OOM killer (pide confirmación y sudo)
t3 service protect
t3 service restart

# Acceso remoto
t3 up
t3 status
```

### Tailscale HTTPS y firewall

1. Inicia sesión con `tailscale up`.
2. Activa MagicDNS y certificados HTTPS en la consola de Tailscale.
3. Publica el servicio en segundo plano solo en tu tailnet (se conserva tras reiniciar):

```bash
tailscale serve --bg --https=443 http://127.0.0.1:3773
```

Para retirarlo: `tailscale serve --https=443 off`.

Para tráfico directo por `tailscale0`, permite solo esa interfaz en `ufw` si tu política local lo requiere. No abras el puerto `3773` en interfaces públicas o LAN sin necesitarlo.

### Systemd lingering

Activa `loginctl enable-linger "$USER"` para que `t3code.service` arranque al encender el equipo y siga vivo al cerrar sesión.

## Seguridad y secretos

- Activa **Settings → Sharing & access → Require approval for new devices** en cada host.
- Mantén `T3CODE_TELEMETRY_ENABLED=false` y `DO_NOT_TRACK=1` en `~/.t3/service.env`.
- Activa `T3CODE_FEATURE_FLAGS=secret_providers` en `~/.t3/service.env` y reinicia el servicio para mostrar **Settings → Secrets**.
- Activa **Settings → Source control & issues → Remove agent credits when merging** para respetar la política de commits sin atribución de IA.
- Vincula 1Password CLI (`op`) en **Settings → Secrets** y usa referencias `op://vault/item/field` en lugar de pegar claves en texto plano.

## Navegador integrado

- Activa **Settings → Browser → Agent browser access** para habilitar las herramientas `preview_*`.
- En remoto, web y móvil, el host descarga Chromium headless (~120 MB). Ejecuta `t3 browser setup` si falta soporte del sandbox o dependencias en Linux.
- Importa sesiones autenticadas cerrando antes Chrome o Brave y usando **Settings → Browser → Browser profiles → Add profile**.
- En `v0.1.17`, si la app usa `localEnvironmentEnabled: false`, la importación de cookies queda deshabilitada; detén temporalmente `t3code.service`, cambia `localEnvironmentEnabled` a `true` para esa copia única y luego restáuralo.
- En la app de escritorio conectada a otro PC, el **preview tunnel** redirige `localhost` al host remoto de forma local y privada.

### Configuración por repositorio (`t3.json`)

Crea `t3.json` en la raíz del proyecto para fijar worktrees, setup previo al primer turno y vista previa:

```json
{
  "$schema": "https://t3.codes/schema/t3.json",
  "defaultThreadEnvMode": "worktree",
  "scripts": [
    {
      "name": "Setup",
      "command": "pnpm install",
      "icon": "configure",
      "runOnWorktreeCreate": true,
      "async": false
    },
    {
      "name": "Dev",
      "command": "pnpm dev",
      "icon": "play",
      "previewUrl": "http://localhost:3000",
      "autoOpenPreview": true,
      "stopOnSettle": true
    }
  ]
}
```

## Emulador móvil (`Devices`)

CachyOS dispone de `ANDROID_HOME`, `ANDROID_SDK_ROOT`, `ANDROID_AVD_HOME`, el AVD `Orca_API_36`, acceso a `/dev/kvm` y `ffmpeg` con `libx264`.

- Abre el panel derecho → **Device** para iniciar el hub por primera vez.
- Activa **Settings → Devices → Use devices** y **Agents can use devices**.
- El vídeo en vivo de Android en remoto exige HTTPS (T3 Connect o Tailscale HTTPS) o `localhost`.
- Para un móvil físico, activa depuración USB o usa `adb pair <ip>:<puerto>` seguido de `adb connect <ip>:<puerto>`.

## PC de trabajo (Windows)

Antes de activar acceso remoto en el PC de trabajo, confirma con la política de tu empresa que están permitidos:

- Túnel saliente `cloudflared` (TCP/UDP `7844`) si usas T3 Connect.
- Tailscale en red corporativa si usas ruta directa.
- Acceso a repositorios o código laboral desde dispositivos personales.

Si la política lo permite (sin WSL ni permisos de administrador):

```powershell
winget install T3Tools.T3Code
irm https://t3.codes/install.ps1 | iex
t3 service install
t3 up
```

Bloquea la sesión con `Win+L` sin cerrar sesión ni suspender el equipo para que Task Scheduler mantenga activo el servicio.

## App móvil (iOS / Android)

1. Instala **T3 Code** desde App Store o Google Play.
2. Inicia sesión en **T3 Connect** para recibir notificaciones push y Live Activities (iOS) o Agent Live Updates (Android).
3. En cada host, activa **Settings → Sharing & access → Publish agent activity**.
4. En **Settings → Notifications** del móvil, activa **Device Notifications**.
5. En **Settings → Environments**, ordena las rutas como `LAN → Tailscale → T3 Connect` y usa **Pair directly** sobre Tailscale para mantener acceso si el relay no responde.

## Ajustes recomendados

- **Settings → Worktrees**: habilita limpieza automática protegiendo **Uncommitted changes** (o **Any local files** si guardas `.env` ignorados dentro de worktrees).
- **Settings → Appearance → Thread details**: muestra **Git actions**.
- **Settings → Source control & issues**: activa **Review guides (beta)** y **Remove agent credits when merging**.
- **Settings → Providers → Claude**: añade `CLAUDE_CODE_ENABLE_TODO_TOOLS=1` y deja **Compact idle threads** en **When you return**.
- **Settings → Maintenance**: mantén activo **Continue threads after restarts**.
- En el composer, usa `@modelo` para delegar subtareas a otro proveedor sin cambiar el hilo principal.

## Puesta a punto avanzada

### Skills de Theo (`t3dotgg/tstack`)

- `t3dotgg/tstack` agrupa skills MIT compatibles con T3 Code (`full-send`, `full-stop`, `council`, `babysit-pr`, `file-pr`, `takeover`, `modernize`, `catch-up`).
- Guarda preferencias personales (modelos del `council`, reglas de PR) en `AGENTS.md` o `CLAUDE.md` para no tocar las skills al actualizarlas.
- Revisa cada skill antes de añadirla a `ai/skills/` para mantener tus reglas de commit y evitar duplicados.

### Generadores de texto y cuotas

- **Text generators**: añade un modelo rápido en **Settings → Providers → Text generators** y asígnalo en **Settings → Threads → Text generation model** para títulos, ramas, commits, PRs y limpieza de voz sin gastar sesiones completas de agentes.
- **Usage y límites**: activa **Usage access** en **Settings → Providers** (`Ctrl+U`, `/usage-limits` y widget móvil **Subscription usage**).
- **Auto-reanudación**: activa **Resume after usage limits** y **Snooze until limits reset** en **Settings → Threads**.
- **Thread details**: muestra **Context window** y **Usage limits** junto a **Git actions**.
- **Ahorro opcional**: **Settings → Threads → Suggest next prompt** viene activo y consume 1 petición cacheada por turno; desactívalo si prefieres ahorrar cuota.

### Flujo tipo Inbox y automatización

- `Ctrl+Enter`: en un hilo nuevo lo lanza en segundo plano y abre otro borrador; en un hilo inactivo envía y salta al siguiente.
- `Shift+clic` en modelos (hilo nuevo de repo Git): lanza el mismo prompt en varios modelos y worktrees en paralelo.
- **Follow-up behavior** (**Settings → Chat**): alterna `Queue` o `Steer`; `Ctrl+Enter` invierte la acción, `Alt+↑` edita el último encolado y `Ctrl+Shift+Enter` envía el primero en cola.
- **Side chats** (`/btw`, `/side` o **Ask in side chat**), **Prompt stash** (`Ctrl+S`), **Edit from here → Revert files too**, **Settings → Labs → Thread pop-out windows** y **Settings → Projects → Import projects and their threads**.
- **SnapShots** (**Settings → SnapShots**): captura ventana y texto de accesibilidad en Hyprland y Windows (doble `Shift` por defecto en Windows).
- **Voz y lectura local** (**Settings → Voice**): dictado con `Ctrl+Shift+D`, **Read aloud** local con Kokoro o Qwen3-TTS (Vulkan) y **Raw audio** para modelos compatibles.
- **Terminal en Windows**: si prefieres Git Bash, define `T3CODE_TERMINAL_SHELL=C:\Program Files\Git\bin\bash.exe` (no `git-bash.exe`) en las variables de usuario.
- **Workflows y MCP externo**: activa **Settings → Labs → Workflows** para pipelines TypeScript en `~/.t3/workflows/`, expón tu entorno por MCP OAuth con **Use T3 Code in another app (MCP)** o usa `t3 thread start/send --wait` en scripts locales.
