# Toolchain de desarrollo

La composición base despliega configuración portable para Node, Python,
Android y herramientas de terminal. No descarga el SDK de Android, no acepta
licencias y no instala automáticamente el paquete externo `codex-desktop`.

## Node y JavaScript

`npm`, `pnpm` y `mise` son dependencias directas. El módulo `npm` despliega
`$HOME/.npmrc` y dirige instalaciones globales a `$HOME/.npm-global`.

Comprueba una migración anterior de fnm sin cambiarla:

~~~bash
just toolchain-check
~~~

Aplica la migración solo después de leer el plan:

~~~bash
just toolchain-migrate
~~~

La receta valida mise, reconfigura Atlas y revierte si la transición falla.

## Python

`uv` gestiona entornos y herramientas Python. Ruff cubre formato y lint. Evita
instalar herramientas globales con `pip` cuando exista un paquete Pacman o un
entorno de proyecto.

## Android

Para dispositivos Android físicos (USB o Wi-Fi), la composición base declara en
`packages.csv` los paquetes nativos `android-tools` (`adb`, `fastboot`),
`android-udev` (reglas udev y grupo `adbusers` con `uaccess`) y `scrcpy`. En
sesiones gráficas `uaccess` concede acceso inmediato; para sesiones fuera de
`uaccess`, añade el usuario a `adbusers` y recarga las reglas udev:

~~~bash
pkexec /usr/bin/usermod -aG adbusers "$USER"
pkexec /usr/bin/udevadm control --reload-rules && pkexec /usr/bin/udevadm trigger --subsystem-match=usb
~~~

El SDK completo sigue siendo opcional y manual. El SDK local esperado vive en:

~~~text
$HOME/.local/share/android-sdk
~~~

La configuración publica `ANDROID_HOME`, `ANDROID_SDK_ROOT`,
`ANDROID_AVD_HOME` y las rutas de herramientas sin fijar un nombre de usuario.

Descarga manualmente las Command-line Tools oficiales de Android. Después
acepta las licencias de Google de forma explícita. Estos dotfiles nunca lo hacen
por ti.

Comprueba el resultado:

~~~bash
just android-check
~~~

## Terminal y navegación

- Yazi se abre con `y`; Fish cambia al directorio elegido al salir.
- Television ofrece `tv`, `tvg` y `tvt`.
- Delta conserva el diff lineal.
- Difftastic queda disponible con `git dft`, `git dshow`, `git dlog` y
  `git difftool`.
- Zellij deja pasar los atajos de Hyprland hasta abrir su modo con `Ctrl+G`.
- Bat usa el tema generado por Noctalia y es una dependencia directa.

## Clientes de IA y CodexBar

El flujo diario usa un proveedor activo configurable mediante `ai-provider`
(`antigravity`, `claude`, `codex`, `t3code` o `grokbot`). El paquete externo opcional `codex-desktop`
(ChatGPT Community) cubre la app de escritorio del proveedor `codex` y se instala
con Pacman; los dotfiles no descargan ni construyen su contenido. El paquete AUR
`t3code-bin` cubre el proveedor `t3code` (su estado GUI local en `~/.t3/userdata`
no se versiona; `hypr-ai` abre repositorios con `t3 app <ruta>`). El paquete AUR
`grok-bot-bin` cubre el proveedor `grokbot` (solo aplicación Desktop, sin CLI;
su estado local GUI/daemon en `~/.grokbot` y `~/.config/Grok Bot` no se versiona).
El wrapper `codex-desktop`, su entrada de menú y los flags Electron se versionan
en `hypr-common`. Ambos lanzamientos desactivan el contador comunitario. Se usa
Wayland nativo; `--lang=es` no garantiza que toda la interfaz esté traducida.

`start-ai-background` inicia el proveedor seleccionado al entrar en Hyprland, sin
duplicar un proceso existente. Los cinco clientes comparten el único escritorio
especial `special:ai` en modo `silent` sin agrupación automática (tiling normal).
`Alt + A` muestra u oculta toda la capa y `Hyper + W` muestra y enfoca el
proveedor activo (y oculta `special:ai` solo si ya está enfocado); las capturas,
`/ai` y proyectos usan `hypr-ai --focus` para revelar y enfocar la ventana sin
ocultar la capa. `group_on_movetoworkspace = false` evita que mover ventanas
entre escritorios (incluido `Alt + Shift + A`) las fusione automáticamente en
pestañas; los grupos manuales siguen disponibles con `Alt + G` (`Alt + N` /
`Alt + Shift + N` para cambiar entre pestañas). `Hyper + C` conserva el modo
cafeína.

La instalación inicial de ChatGPT Community usa la base oficial Linux, sin
features comunitarias ni actualizador automático. Las actualizaciones de la
app son manuales. El navegador integrado está disponible; el control nativo
Linux requiere construir y validar por separado `computer-use-linux`.

CodexBar CLI mantiene una receta local revisada en
`packages/codexbar-cli/PKGBUILD`. `just codexbar-check` compara la instalación,
la receta fijada y la última release oficial. `just codexbar-test` descarga el
archivo oficial, verifica el checksum publicado y prueba el proveedor Codex sin
instalar. `just codexbar-build` repite esa prueba, construye el paquete con
Shelly y lo copia a `~/.cache/dotfiles/packages/codexbar-cli`.

Shelly construye la receta, pero no descubre releases de GitHub. Cuando
`codexbar-check` indique una versión nueva, hay que revisar sus notas y actualizar
la versión y los checksums del `PKGBUILD`. La instalación permanece bajo Pacman
y se hace de forma explícita con `pkexec pacman -U <paquete>`.

Antes de sustituir una versión, conserva el paquete anterior en el mismo
directorio de caché. El rollback usa esa ruta exacta con
`pkexec pacman -U <paquete-anterior>` y vuelve a ejecutar
`just codexbar-test` después de la transacción.

AI configuration (rules, skills, roles, hooks and MCP for Antigravity,
Claude Code and Codex) is deployed and checked with `just ai-plan`, `just ai-sync` and
`just ai-check`. See the [AI guide](ai.md).
