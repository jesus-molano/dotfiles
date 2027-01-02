# Flujo desktop keyboard-first

Esta guía describe el uso diario keyboard-first. No sustituye la
instalación del [README](../README.md). La composición trata desarrollo, gaming y
multimedia como flujos principales. En desarrollo combina **Antigravity**,
**Claude**, **Codex / ChatGPT**, **T3 Code** y **Grok Bot** mediante el selector `ai-provider` (y el widget
**AI Hub** de Noctalia), junto con Neovim para editar, ejecutar tareas,
diagnosticar y preparar contexto.

`Hyper` es la tecla modificadora que Kanata expone al mantener Caps Lock.

## Sesión de proyecto y flujo IA

1. Pulsa `Hyper + J` para abrir `/proj`.
2. Selecciona el repositorio por nombre y ruta.
3. Trabaja con el proveedor activo (`ai-provider`: Antigravity, Claude, Codex, T3 Code o Grok Bot) y su CLI (`ai`, salvo Grok Bot que es solo Desktop) desde el terminal que abre la sesión.
4. Abre Nvim solo cuando necesites editar, ejecutar Task Hub, investigar un
   diagnóstico o revisar contexto.

La sesión predeterminada enfoca o abre la IA seleccionada y abre Ghostty en el
directorio del proyecto. Si el cliente no gestiona proyectos por ruta, selecciona
el proyecto dentro de su interfaz. Ghostty se adjunta a una sesión de
Zellij identificada por ese repositorio. Reabrir la sesión vuelve a adjuntarse;
no crea otro proceso de Zellij ni otro servidor de preview.

Zellij permanece en modo transparente para no capturar atajos de los CLIs de IA,
Neovim o Hyprland. Pulsa `Ctrl + G` para abrir su hub de comandos y `Esc` para volver al
modo transparente. `Alt + Z` continúa reservado al scratchpad de logs y
`Alt + X` al cierre de ventanas.

El CLI de la IA activa (`ai`) no se inicia automáticamente. Ejecútalo en ese
terminal cuando una tarea requiera un agente. La app de escritorio concentra el
trabajo visual y la gestión de proyectos y tareas. Este reparto evita abrir
Nvim, un agente y varios terminales para cada proyecto aunque solo quieras usar
la interfaz principal.

## Ventanas, espacios y teclado

Kanata convierte Caps Lock en Escape al pulsar y en Hyper al mantener. La salida
de emergencia es `Ctrl + Space + Esc`.

| Atajo | Acción |
|---|---|
| `Alt + H/J/K/L` | Mover el foco. |
| `Alt + Shift + H/J/K/L` | Mover la ventana. |
| `Alt + Ctrl + H/J/K/L` | Redimensionar. |
| `Alt + Q/W/E/R/U/I/O/P` | Ir a los espacios 1–8. |
| `Alt + Shift + Q/W/E/R/U/I/O/P` | Enviar la ventana a un espacio. |
| `Alt + Tab` | Abrir el selector de ventanas. |
| `Alt + X` | Cerrar la ventana. |
| `Alt + M` | Maximizar. |
| `Alt + F` | Alternar flotante. |
| `Hyper + D` | Alternar la dirección de división. |
| `Hyper + F` | Alternar pantalla completa. |
| `Hyper + /` | Encajar las columnas visibles en el layout `scrolling`. |
| `Hyper + \` | Promover la ventana activa a una nueva columna (`scrolling`). |
| `Ctrl + G` en Zellij | Abrir el hub; `Esc` vuelve al modo transparente. |

## Proyectos y acciones avanzadas

`/proj` descubre repositorios dentro de `~/projects`, `~/work` y `~/.dotfiles`.
Muestra exactamente una fila por repositorio, con su nombre
y ruta. Al elegir una fila, enfoca o abre la IA seleccionada
y abre Ghostty/Zellij en el directorio del proyecto.

`/proj-actions` muestra acciones específicas para un repositorio:

| Opción | Uso |
|---|---|
| `Selected AI session and terminal` | Repite la sesión normal de `/proj`. |
| `Open Antigravity and terminal` | Enfoca o abre Antigravity en el directorio del repositorio. |
| `Open Claude and terminal` | Enfoca o abre Claude y su terminal. |
| `Open Codex and terminal` | Enfoca o abre Codex y su terminal. |
| `Open T3 Code and terminal` | Enfoca o abre T3 Code en el directorio del repositorio y su terminal. |
| `Open Grok Bot and terminal` | Enfoca o abre Grok Bot y el terminal del repositorio (sin abrir la ruta en la app). |
| `Open AI CLI session` | Abre el CLI de la IA activa en Ghostty + Zellij (`ai.kdl`). |
| `Open terminal` | Abre o recupera el terminal Zellij del repositorio. |
| `Open in Nvim` | Abre Nvim de forma explícita. Úsalo para código, contexto o diagnóstico. |
| `Open tasks` | Muestra tareas de `justfile`, `mise.toml` y `package.json`. |
| `Open preview` | Inicia `scripts.preview` o `scripts.dev` del proyecto. |

Usa `/proj-actions` solo cuando necesites una acción distinta de la sesión
normal. Las tareas se eligen con `fzf` dentro de un terminal. Task Hub de Nvim detecta
las mismas fuentes más `.vscode/tasks.json`.

Para que `Preview` abra también Google Chrome, añade una URL local explícita al
`package.json`:

```json
{
  "projectCockpit": {
    "previewUrl": "http://localhost:5173"
  }
}
```

Solo se aceptan URLs `localhost` o `127.0.0.1`. El navegador espera hasta 30
segundos a que el servidor responda. Si no defines esa clave, la acción inicia
el servidor en su terminal y muestra su salida.

## Launcher y atajos

| Atajo | Acción |
|---|---|
| `Alt + Space` | Abre el launcher general de Noctalia. |
| `Hyper + J` | Abre `/proj`. |
| `Hyper + Space` | Abre o cierra `hyper-wheel` (rueda radial de `blood-suite`); `/cmd` sigue accesible desde `Alt + Space`. |
| `Hyper + V` | Abre `/media`. |
| `Hyper + 7` | Alterna `/keys`, el panel buscable de atajos activos. |
| `Hyper + 2` | Alterna las notas rápidas de Noctalia (`~/Documents/Notes`). |
| `Hyper + [` / `Hyper + ]` | Usa el fondo anterior/siguiente del tema activo. |
| `Hyper + T` | Abre el selector de apariencias. |
| `Hyper + R` | Inicia o detiene el dictado local y pega el texto. |
| `Hyper + H` | Recorre las salidas configuradas; sin esa configuración, abre los controles de audio. |
| `Hyper + W` | Muestra/enfoca la ventana de la IA activa en `special:ai` (o la oculta si ya está enfocada). |
| `Hyper + Tab` | Abre `/ai` (AI Hub) para abrir clientes, Agent View, CLI o cambiar la IA predeterminada al vuelo. |
| `Hyper + S` | Enfoca o abre Stremio. |
| `Hyper + P` | Captura una región y prepara contexto para la IA seleccionada. |
| `Hyper + X` | Comparte el portapapeles (archivos copiados, imagen o texto) con LocalSend. |
| `Hyper + I` | Alterna modo foco. |
| `Hyper + U` | Activa modo demo y grabación. |
| `Alt + S` | Alterna el scratchpad general. |
| `Alt + A` | Alterna el scratchpad unificado de IA (`special:ai`). |
| `Alt + Z` | Alterna el scratchpad de logs. |
| `Alt + Shift + S/A/Z` | Envía la ventana activa al scratchpad indicado. |

Si `audio.auto_route` y `audio.preferred_sink_prefix` están definidos en el
`host.toml` local, el dispositivo preferido toma la salida cuando aparece. Al
desconectarlo, el audio vuelve a `audio.default_sink` y mueve los streams ya
abiertos. `Hyper + H` sigue permitiendo un cambio manual hasta el siguiente
cambio de presencia del dispositivo preferido. El gestor no intenta conectar
dispositivos Bluetooth apagados.

`/cmd` contiene estas acciones sin tener que recordar el comando de shell:

| Acción | Resultado |
|---|---|
| `Capture context` | Ejecuta la captura OCR y enfoca la IA seleccionada. |
| `Diagnose last capture (agy plan)` | Abre la última captura en `agy -i --mode plan --sandbox` (solo lectura). |
| `Diagnose last crash (agy plan)` | Abre el último coredump preparado en `agy -i --mode plan --sandbox`. |
| `Annotate screen (Noctalia)` | Abre `noctalia msg annotate` sobre la pantalla actual. |
| `Antigravity Agent View` | Abre `agy agentview` en Ghostty. |
| `Read QR code` | Selecciona un QR y copia su valor como dato sensible de un solo pegado. |
| `Create bug capsule` | Agrupa captura, OCR, metadatos limitados y el replay reciente. |
| `Convert media` | Convierte imágenes o vídeos mediante una interfaz breve. |
| `Demo Studio` | Elige audio, webcam y fuente; la misma acción detiene su grabación. |
| `Save window width` / `Restore window width` | Conserva un ancho útil por clase y workspace. |
| `Toggle local dictation` | Graba o transcribe y pega el texto. |
| `Toggle focus mode` | Activa o restaura el modo foco. |
| `Prepare demo mode` | Activa el modo demo con grabación. |
| `Quick notes` | Abre u oculta el panel lateral de notas de Noctalia. |
| `Toggle direct scanout` | Prueba direct scanout auto para juegos. Es experimental y no cambia la configuración persistente. |
| `Audit this computer` | Abre la auditoría del host en Ghostty. |
| `System monitor` | Abre btop. |

El launcher también ofrece estos proveedores de trabajo:

| Prefijo | Resultado |
|---|---|
| `/ai` | Abrir Antigravity/Claude/Codex/T3 Code/Grok Bot, `agy agentview`, CLI activo o cambiar la IA predeterminada. |
| `/appearance` | Aplica una escena de color y fondo coordinados. |
| `/keys` | Separa los atajos activos por función; cada categoría abre una lista buscable. |
| `/ports` | Lista solo los servidores TCP del usuario y abre el puerto revalidado. |
| `/crash` | Prepara contexto Markdown de un coredump reciente y enfoca la IA seleccionada. |
| `/typing` | Abre Ttyper en inglés, ejercicios de código o Keybr. |

En **Fish** puedes usar `ai` (lanza el CLI de la IA activa: `agy`, `claude`, `codex` o `t3`; Grok Bot es solo Desktop con `hypr-grokbot` o `Hyper + W`), `aip` (`ai-provider`), `aiv` (`agy agentview`), `agp` (`agy -i --mode plan`), `zai` (`zellij -l ai`) y `proj -s` (reabrir sesión de proyecto con `project-session`). Además, cualquier comando no interactivo que supere 15 segundos sin foco en el terminal envía un aviso mediante `desktop-notify`.

`/typing` usa el teclado inglés del desktop. La práctica rápida abre 50 palabras
de `english1000`; la larga abre 100. Los modos de código ofrecen Python,
JavaScript y Rust. Keybr se abre en una ventana Google Chrome tipo aplicación y respeta
el layout activo del sistema.

## Gaming y multimedia

Estos flujos son independientes del cockpit de desarrollo:

| Entrada | Uso |
|---|---|
| `Hyper + G` | Enfocar o abrir Steam. |
| `/game` | Abrir launchers y los informes de benchmarks MangoHud disponibles. |
| `Hyper + S` | Enfocar Stremio si ya existe; abrirlo si no existe. |
| `Hyper + V` o `/media` | Elegir Stremio, YouTube, suscripciones, YouTube Music o Spotify. |
| `Hyper + M` | Enfocar o abrir YouTube Music (`pear-desktop`). |
| Teclas multimedia | Reproducir, pausar y cambiar pista en reproductores compatibles. |

`/media` no cambia el modo energético, No Molestar, el audio ni el modo de
ventana. No usa `game-run`. Stremio se abre desde la instalación Flatpak de
usuario declarada por la base común.

Para YouTube, Google Chrome es la ruta única de la base. `/media` abre la portada
o las suscripciones y el vídeo se reproduce en la propia página.

`game-run` sí pertenece al flujo gaming. Activa rendimiento y protege No
Molestar solo durante el juego. Si hay dos juegos simultáneos, el último en
cerrarse restaura el estado original. Usa las opciones de lanzamiento descritas
en [GAMING.md](../GAMING.md).

Tras tres ejecuciones con `game-run --bench NOMBRE -- COMANDO [ARGUMENTOS...]`, `/game` muestra un
informe. Calcula mediana FPS, 1% low, dispersión de frametimes y registra kernel,
driver y modo energético. También está disponible como `game-bench-report NOMBRE` o con
`--json`.

Los reproductores compatibles pueden inhibir el estado inactivo. Si una web o
una aplicación no lo hace, activa cafeína con `Hyper + C` y desactívala al
terminar. No uses modo foco para ver contenido: también cambia la potencia y
oculta la barra.

## Task Hub de Neovim

El líder de Neovim es Espacio. Abre Nvim con la acción `Nvim` de `/proj-actions` o desde
un terminal del proyecto. Task Hub usa Overseer y no sustituye el terminal de
la IA seleccionada.

| Atajo | Acción |
|---|---|
| `Espacio j r` | Elegir y ejecutar una tarea detectada. |
| `Espacio j l` | Mostrar u ocultar la lista de tareas. |
| `Espacio j a` | Elegir una acción para la tarea actual. |
| `Espacio j s` | Abrir una tarea de shell. |

Los errores van a quickfix y diagnostics. Si una tarea falla, Nvim abre la lista
de resultados. Esto sirve para `just`, `mise`, scripts de paquetes, tareas VS
Code, test y depuración DAP.

## Captura OCR y dictado local

### Captura a contexto

`Hyper + P` selecciona una región, abre Satty para anotar y ejecuta OCR en
español e inglés. Guarda la imagen en `~/Pictures/Screenshots`, genera Markdown
en `~/.local/state/desktop-context/latest.md`, lo copia al portapapeles y enfoca
la IA seleccionada. No envía la imagen ni el texto a ningún agente salvo que
inicies explícitamente `Diagnose last capture (agy plan)` desde `/cmd`.

Para abrir el Markdown en Nvim en vez de la IA seleccionada:

```bash
capture-context --focus nvim
```

`capture-qr` usa una selección independiente y acepta solo QR. No imprime su
contenido. `bug-capsule` crea una carpeta privada bajo
`~/.local/state/bug-capsules`, copia la captura, añade el OCR y pide guardar los
últimos 90 segundos del replay. El resultado es local; no crea issues ni publica.

`media-convert` sin argumentos abre un selector para imagen a JPG/PNG o vídeo a
MP4/GIF. Conserva el original, evita sobrescrituras y copia la URI del resultado.

### Compartir con LocalSend (sin IPs fijas)

- **Linux (Noctalia + `0rgl/localsend-plus`):** el widget `localsend` en la
  barra, el panel y el proveedor `/ls` del launcher permiten enviar y recibir
  con varios dispositivos descubiertos automáticamente en la red local (sin
  reservas DHCP), con favoritos y PIN. `dolphin_menu = false` conserva el menú
  contextual gestionado por Chezmoi y `terminal_command = false` evita tapar
  `/usr/bin/localsend`.
- **Atajo inteligente (`Hyper + X` / `/share`):** `local-share auto` (y
  `/share → Clipboard`) revisa el portapapeles en este orden:
  1. Rechaza secretos marcados con `x-kde-passwordManagerHint`.
  2. Si hay `text/uri-list` con rutas locales `file://`, las envía.
  3. Si hay `image/*`, guarda una copia temporal privada (`0600`) en
     `$XDG_RUNTIME_DIR/local-share/` y la envía (pudiendo encadenar `Print` y
     `Hyper + X`).
  4. Si es texto, abre el panel de `0rgl/localsend-plus` para elegir equipo y
     confirmar la vista previa (o, en respaldo con la GUI oficial, usa
     `localsend --text` hasta 16 KiB sin bytes NUL y `.txt` temporal en caso
     contrario).
- **Historial (`Super + V`):** `clipboard_image_action_command = "local-share staged-file {path}"`
  añade un botón en las imágenes guardadas para reenviarlas.
- **Dolphin:** el menú contextual `Send with LocalSend` llama a
  `local-share file %F` y delega al IPC de `0rgl/localsend-plus` cuando el
  socket está activo (o a `/usr/bin/localsend` como respaldo).
- **Activación única tras fusionar en `main`:** compila `localsend-controller`
  con el script `controller/update.sh` del plugin (requiere Rust y un
  compilador C) y desactiva `~/.config/autostart/localsend_app.desktop` para
  que no compita por el puerto `53317`.
- **Windows:** en `scripts/windows/` están `local-share.ps1`,
  `local-share.ahk` e `install-local-share.ps1` (sin permisos de administrador
  ni IPs fijas). Usan la GUI oficial `localsend_app.exe`, bloquean secretos del
  portapapeles (`ExcludeClipboardContentFromMonitorProcessing`,
  `Clipboard Viewer Ignore`, `CanIncludeInClipboardHistory = 0`) y crean un
  acceso directo en Inicio para AutoHotkey v2 (`Ctrl + Alt + X`, o `Hyper + X`
  descomentando la línea para Kanata). `--text` requiere LocalSend `>= 1.18.0`;
  en versiones anteriores cae automáticamente a un `.txt` temporal.

### Compartir teclado y ratón con Deskflow

- **Paquete base (CachyOS / Arch):** `deskflow` está declarado como paquete
  nativo en `packages.csv` (repositorio oficial `extra`, que ya instala `libei`
  y `libportal`). Se instala al desplegar desde `~/.dotfiles` en `main`
  (`dotf up` / `chezmoi apply`).
- **Hyprland / Wayland (servidor vs. cliente):** `xdg-desktop-portal-hyprland`
  (v1.5.0) implementa `org.freedesktop.impl.portal.InputCapture`, pero no
  `org.freedesktop.impl.portal.RemoteDesktop`. En Hyprland, usa Deskflow en modo
  **servidor** (compartiendo el teclado y ratón de CachyOS hacia otro equipo
  como Windows); al iniciar el servidor por primera vez, acepta la solicitud del
  portal de captura de entrada.
- **Red local y cortafuegos (TCP `24800`):** Deskflow escucha en el puerto TCP
  `24800` con cifrado TLS (comprueba la huella al emparejar por primera vez). Si
  `ufw` está activo en el servidor Linux, permite el puerto limitado a tu subred
  LAN, por ejemplo:

  ```bash
  pkexec ufw allow from <subred-lan>/24 to any port 24800 proto tcp comment 'Deskflow'
  ```

  Los dotfiles no abren puertos automáticamente ni fijan IPs.
- **Windows (cliente):** instalar con `winget install --id Deskflow.Deskflow --exact`
  (v1.27.0). Configurar en modo **cliente** apuntando al nombre local o IP del
  servidor CachyOS en el puerto `24800` y aceptar la huella TLS verificada.
- **Inicio automático:** en CachyOS/Hyprland, `ensure-deskflow-tray` (lanzado
  desde `autostart.lua`) espera al tray de Noctalia (`StatusNotifierWatcher`) y
  al portal de escritorio y ejecuta `uwsm app -- deskflow` solo en equipos con
  `~/.config/Deskflow/Deskflow.conf` ya configurado (`coreMode=1` o `2`). Activa
  el inicio oculto (`autoHide=true`) en las preferencias de Deskflow y déjalo en
  `Started` (`startCoreWithGui=true`). En Windows, activa `Use background
  service (daemon)` (y opcionalmente `Always run as system`) y usa
  `cachyos-desktop.local,<ip-lan>` como dirección del servidor.
- **Convivencia con Kanata y LocalSend:** las teclas ya remapeadas por Kanata
  en el servidor se reenvían al cliente; para compartir archivos, capturas o
  portapapeles de forma explícita sigue disponible `Hyper + X` con LocalSend.

### Dictado

El dictado es local y bajo demanda. Antes del primer uso descarga un modelo:

```bash
just dictation-setup base
```

`Hyper + R` empieza a grabar. Pulsa de nuevo para detener, transcribir, copiar y
pegar el texto en la ventana activa. Usa `local-dictation status` para comprobar
si está grabando. Los modelos permitidos son `tiny`, `base` y `small`. La
descarga usa una revisión fijada y valida tamaño y SHA-256 antes de instalar el
modelo. `setup` también activa el modelo elegido de forma persistente. Ejecuta
`local-dictation model` para mostrar la ruta activa. `base` es el valor
predeterminado.

La transcripción usa siempre español, con un vocabulario técnico de desarrollo
en inglés (`commit`, `push`, `TypeScript`). El texto se pega en una sola línea.

## Modo foco y demo

`Hyper + I` activa modo foco. Activa cafeína, cambia a rendimiento, activa No
Molestar y oculta la barra. Pulsa el mismo atajo para restaurar el estado que
había antes.

`Hyper + U` alterna modo demo. La primera pulsación abre una confirmación modal.
Selecciona **Iniciar demo** para iniciar la grabación de la pantalla enfocada; usa
**Cancelar** para no cambiar el estado del equipo. La barra permanece visible y muestra una cámara roja mientras
graba. Pulsa otra vez `Hyper + U`, o haz clic en la cámara roja, para detener la
grabación. `Hyper + U` también restaura No Molestar, cafeína, barra y modo
energético al estado anterior. Un clic en la cámara detiene solo el vídeo; pulsa
después `Hyper + U` para salir del modo demo. La cámara desaparece cuando no hay
una grabación activa.

La acción `demo_studio` de `/cmd` es el modo avanzado. Permite elegir audio del
escritorio, micrófono, ambos o ninguno; webcam flotante; y monitor enfocado o
portal. El modo predeterminado usa el monitor enfocado. Demo Studio solo detiene
el proceso que inició y no interfiere con el replay de Noctalia.

La captura mantiene `1920x1080` a 60 FPS por defecto. Para una grabación
concreta, usa por ejemplo
`demo-studio start --resolution 2560x1440 --frame-rate 60`. También acepta
`DEMO_STUDIO_RESOLUTION` y `DEMO_STUDIO_FRAME_RATE`; no cambia el preset del
host ni la configuración de Noctalia.

No uses modo foco para juegos. `game-run` mantiene su propio comportamiento de
pantalla completa y notificaciones. Si estaba activo, `game-run` lo restaura
antes de iniciar; mientras haya una sesión gaming, el modo foco no se activa.

## Noctalia: estado y presentación

La barra incluye estas herramientas de trabajo:

- **Special Workspaces** muestra los scratchpads poblados (una única cápsula
  `ai` para todos los clientes de IA en `special:ai`, sin agrupación automática
  en pestañas). Usa `Alt + A` para mostrar u ocultar `special:ai`, `Alt + G` si
  quieres crear o deshacer grupos manuales (`Alt + N` / `Alt + Shift + N` para
  cambiar de pestaña) y `Alt + Z` para logs sin abandonar el workspace principal.
- **AI Hub** (`noctalia/ai-hub`) muestra la IA predeterminada y su cuota en
  barra (ventanas compactas `5h` y `7d` cuando existen, o la ventana
  disponible como `30d` en Codex sin suscripción); clic izquierdo abre el
  selector rápido de proveedor/acciones, las tarjetas de cuota de Antigravity,
  Claude y Codex y el control para activar o desactivar cada uno en CodexBar;
  clic derecho ejecuta `hypr-ai` (revela/enfoca o alterna `special:ai`).

La comprobación de plugins sigue la política híbrida declarada en
`dotfiles.toml` (`[compatibility.noctalia_plugins]`):

- **Oficiales** (`noctalia/notes`): exigen estado `enabled` y versión mínima
  (`>= 1.0.3`), sin generar avisos al actualizar upstream.
- **Comunidad** (`jamesfeeder/special-workspaces`, `0rgl/localsend-plus`):
  parten de la base revisada (`1.7.0` / `>= 1.4.0` para `special-workspaces`;
  `1.5.1` / `>= 1.5.0` para `localsend-plus`). Si la versión instalada cambia,
  `dotf doctor` / `just doctor` emiten un aviso con el cambio exacto
  (`anterior -> nueva`) y sugieren `dotf plugins`. Puedes revisar los últimos
  commits locales y aceptar la nueva versión para ese equipo en
  `$XDG_STATE_HOME/dotfiles/noctalia-plugins.json` (fuera de Git) mediante
  `dotf plugins` o el asistente guiado al final de `dotf doctor` / `dotf up`.
- **Locales** (`noctalia/timer` `1.2.1`, `noctalia/ai-hub` `1.0.0`): exigen
  versión exacta, origen `[local]`, manifiesto desplegado y estado `enabled`.

El grabador de Noctalia también está disponible en el centro de control. El
modo demo detiene solo la grabación que inició él mismo.

La cápsula de recursos muestra CPU, temperatura de CPU, uso y temperatura de GPU
y porcentaje de RAM en un acordeón desplegable al pasar el cursor
(`accordion = true`). Ya no muestra VRAM. La barra tampoco incluye espejo de
pantalla ni estado periódico del repositorio.

## Apariencias y estilos de barra

`/appearance` ofrece nueve escenas curadas sin duplicados de color, cada una con
su propia arquitectura de barra, sus propios iconos/abreviaturas de workspaces
(siempre visibles, sin iconos de app superpuestos) y su colección de fondos:

| Escena | Modo | Arquitectura de barra | Workspaces |
| --- | --- | --- | --- |
| Atlas | `dark` | `concave` — Alcove Concave (superior con esquinas cóncavas) | Iconos Nerd Font de línea |
| Obsidian Amber | `dark` | `monolith` — Monolith Bottom (inferior flotante con fecha/hora centrada) | `TRM` `FIL` `MUS` `CHT` `WEB` `DEV` `GAM` `SYS` |
| Vice Afterglow | `dark` | `notch` — BoringNotch Center (isla central con media, reloj y timer) | Glifos Nerd alternativos |
| Field Instrument | `dark` | `instrument` — Braun Instrument (chasis mate `4px`, monoespaciado, telemetría fija) | `SH` `FS` `AU` `IM` `WW` `CD` `GM` `SY` con `/` |
| Meridian Islands | `dark` | `islands` — SketchyBar Islands (3 islas flotantes sin fondo de barra) | Iconos finos (``–``) |
| Sumi Ink | `dark` | `hairline` — Urushi Lacquer Beam (viga superior `32px` con blur, reloj japonés y kanji minimalista) | Kanji (`一` · … · `八`) |
| Washi Paper (Light) | `light` | `editorial` — Paper Editorial (barra clara flotante `8px` con fecha centrada) | `Trm` `Fil` `Mus` `Cht` `Web` `Dev` `Gam` `Sys` |
| Jade Terrace | `dark` | `terrace` — Jade Terrace (superior flotante en cristal bosque con blur y `14px`) | Iconos sólidos (``–``) |
| Kuroi Carbon | `dark` | `carbon` — Kuroi Carbon (inferior a ras con blur y telemetría de `6px`) | `SHL` `DIR` `AUD` `MSG` `NET` `DEV` `GAM` `SYS` |

Todas las barras usan `layer = "auto"` (se mantienen bajo ventanas fullscreen y
suben al abrir un panel), `widget.media.title_scroll = "while_playing"` y
`shell.app_icon_source = "window"`. VS Code / VSCodium alterna automáticamente
entre `Project Atlas` (`vs-dark`) y `Project Atlas Light` (`vs`) según la
luminancia de `editor.background`.

`Hyper + T` abre el selector sin cambiar la escena actual. `Hyper + K` abre el
selector de color nativo de Noctalia (`noctalia msg color-pick`). En el layout
`scrolling` de Hyprland se añaden `Hyper + '` (`fit expand`), `Hyper + -`
(`consume_or_expel prev`) y `Hyper + =` (`consume_or_expel next`).

Usa `appearance-switch next` o `previous` desde terminal para recorrerlas, o
`appearance-switch --keep-bar-style apply <id>` para cambiar solo paleta y fondo
sin tocar la arquitectura de barra.

`/bar` (o `bar-style-switch {list|current|apply <id>|next|previous}`) aplica
cualquiera de los ocho archivos de
`noctalia/.config/noctalia/bar-styles/<estilo>.toml` de forma atómica en
`~/.config/noctalia/zz-bar-style.toml`, renombra los workspaces vía `hyprctl eval`, limpia únicamente las claves sombreadas de `settings.toml` y
lanza **una sola** recarga (`noctalia msg config-reload`) para evitar parpadeos
y picos de CPU.
El proveedor `/wall` muestra solo los fondos de la apariencia activa y cambia
la imagen sin cambiar la paleta. Cada carpeta admite una cantidad variable de
fondos. Al cambiar de apariencia, cierra y vuelve a
abrir `/wall` para consultar la nueva colección. El panel gráfico de fondos
requiere su acción `Refresh` si ya estaba abierto.
Cada apariencia recuerda su último fondo y lo restaura al volver; si ese
archivo ya no existe, usa el primer nombre de archivo disponible. Para editar las
colecciones, añade o retira PNG, JPEG o WebP en
`~/.dotfiles/noctalia/.local/share/wallpapers/noctalia-themes/<tema>/`.
Los cambios aparecen al volver a abrir `/wall`; no requieren desplegar Stow.

Noctalia regenera Hyprland, Ghostty, GTK, Qt, btop, Starship, Bat/Delta y las
demás plantillas activas. Starship se genera fuera del checkout. Neovim lee la
paleta al abrir una instancia nueva.
Thunderbird recibe los colores de la paleta activa en tiempo real mediante una
extensión local. `just apply` vuelve a generar la extensión y su manifiesto. En
una instalación nueva, aplica una vez la política que prepara el instalador:

```bash
pkexec install -D -m 644 \
  "$HOME/.local/state/dotfiles/thunderbird/policies.json" \
  /etc/thunderbird/policies/policies.json
```

Reinicia Thunderbird después de instalar esa política. Los cambios posteriores
de `/appearance` no requieren reiniciar la aplicación.
El widget de sesión y las acciones normales de `Hyper + Q` usan el color
primario de la apariencia activa. El fondo del panel usa la superficie de esa
misma paleta. Solo la acción final de apagado conserva la variante destructiva.
Los diálogos GTK, incluido el cierre de Ghostty, siguen la paleta generada; una
aplicación abierta antes del cambio puede requerir reinicio.
Los ajustes antiguos de Kitty y Kvantum que no tienen paridad se conservan
como [referencias legacy](reference/README.md); no son módulos desplegables.
El SDDM personalizado usa un tema neutral y no consume el estado de apariencia
de Noctalia. El identificador interno `project-atlas` se conserva para mantener
compatible el despliegue existente. La sincronización de Noctalia Greeter no se
aplica a este SDDM y sus ejecutables auxiliares no están instalados. Solo el
botón final de apagado usa el color de peligro.

## Google Chrome, Brave y Vimium C

Google Chrome es el navegador predeterminado y Vimium C aporta navegación por teclado.
Sus atajos principales son `f` para hints, `j` y `k` para desplazarse, `J` y
`K` para cambiar de pestaña, `o` para buscar, `/` para buscar texto, `x` para
cerrar y `X` para restaurar una pestaña.

Chromium impide que las extensiones actúen en `chrome://`, `brave://`, Chrome Web Store y
otras superficies protegidas. En esas páginas usa los atajos nativos del navegador:
`Ctrl + L`, `Ctrl + Tab`, `Ctrl + W` y `Ctrl + Shift + T`.

Si usas Brave como navegador secundario, sigue automáticamente el color de superficie oscuro de `/appearance` mediante la
política dinámica `BrowserThemeColor`. La activación administrativa se realiza
una sola vez, después de `appearance-switch prepare`:

```bash
setup-brave-project-atlas-policy --check
setup-brave-project-atlas-policy --install
```

El segundo comando usa Polkit. Instala un observador `systemd` de sistema y un
helper propiedad de root. El helper acepta solo `BrowserThemeColor` y copia la
política validada a `/etc/brave/policies/managed/project-atlas-theme.json`. No
sustituye archivos ajenos. Brave muestra que está administrado y desactiva su
selector manual de tema mientras la política está instalada. Cada cambio
posterior de `/appearance` se aplica sin reiniciar el navegador. Rollback:
`setup-brave-project-atlas-policy --remove`.

No se carga un tema desempaquetado adicional. La política dinámica evita
conflictos con temas locales bloqueados o desactivados por Brave.

Vimium C conserva una interfaz oscura de alto contraste. Abre sus opciones y
copia el contenido de
`~/.local/share/brave-project-atlas-theme/vimium-c.css` en **Custom CSS for
Vimium C UI**. Esta personalización afecta a hints, HUD, Vomnibar y FindBar; no
inyecta estilos generales en las páginas web.

## Flujos cortos

### Implementar una tarea

1. `Hyper + J` y selecciona `Selected AI session and terminal`.
2. Ejecuta `ai` en Ghostty si la tarea necesita un agente.
3. Usa `Espacio j r` en Nvim solo para una tarea, test o diagnóstico.
4. Si aparece un fallo visual, usa `Hyper + P` y pega el contexto preparado en
   el flujo que estés revisando.

### Preparar una demo

1. Pulsa `Hyper + U` y selecciona **Iniciar demo** para activar demo y grabación.
2. Pulsa `Hyper + U` al terminar para restaurar el estado anterior.

### Ver una serie o película

1. Pulsa `Hyper + S` para abrir o recuperar Stremio.
2. Si el monitor intenta apagarse, activa cafeína con `Hyper + C`.
3. Desactiva cafeína al terminar.

### Ver YouTube con teclado

1. Pulsa `Hyper + V` y elige YouTube o suscripciones.
2. Navega con los hints de Vimium C.
3. Reproduce el vídeo directamente en Google Chrome.

### Jugar

1. Pulsa `Hyper + G` para Steam o abre `/game` para otro launcher.
2. Usa `game-run -- %command%` como opción de lanzamiento cuando corresponda.
3. Deja que `game-run` gestione potencia y No Molestar; no actives modo foco.

### Investigar desde el navegador

1. Abre Google Chrome con `Hyper + B`.
2. Pulsa `o` para buscar en historial, marcadores y pestañas mediante Vimium C.
3. Pulsa `f` para seguir un enlace sin usar el ratón.
4. Usa `Hyper + P` si necesitas capturar una salida visual antes de abrir la IA seleccionada.
