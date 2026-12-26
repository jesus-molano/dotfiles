# Backup y secretos

Esta guía cubre el bundle `backup`, Restic y los secretos locales. La instalación
normal no inventa un destino, no inicializa un repositorio y no activa timers.

## Límites de seguridad

- `.env.op` contiene referencias `op://`, no secretos en claro, y no se versiona.
- `with-secrets` inyecta secretos solo en el proceso hijo.
- El repositorio Restic es una preferencia privada de cada host.
- Stow despliega unidades de usuario, pero las deja desactivadas.
- Un rollback de dotfiles no elimina snapshots ni desinstala Restic.

## Preparación

Selecciona `backup` al configurar el host. El asistente exige un
`backup.repository` local.

Después del primer despliegue, crea el archivo privado a partir del ejemplo y
edítalo sin mostrarlo en terminales compartidos:

~~~bash
install -m 600 env.op.example "$HOME/.env.op"
micro "$HOME/.env.op"
~~~

No añadas `.env.op` a Git. Comprueba que 1Password CLI puede resolver las
referencias antes de continuar.

Inicializa solo el destino exacto configurado:

~~~bash
dotfiles-backup-init
~~~

El comando muestra el destino de forma oculta y exige escribir `INICIALIZAR`.
Si el repositorio ya existe y las credenciales funcionan, no lo recrea.

## Primera copia y validación

Ejecuta una copia manual:

~~~bash
dotfiles-backup
~~~

Cada ejecución crea un canario privado nuevo con permisos `0600`. El token no
se imprime. El snapshot recibe la etiqueta `desktop` y el host efectivo de
Restic.

Prueba después el mantenimiento completo:

~~~bash
dotfiles-backup-maintenance
~~~

La comprobación:

1. Selecciona por `RESTIC_HOST` y etiqueta `desktop`.
2. Rechaza un snapshot de más de 72 horas.
3. Ejecuta `restic check`.
4. Restaura con `--verify` el ID exacto seleccionado.
5. Compara el canario restaurado.
6. Ejecuta `restic prune` solo si todo lo anterior termina bien.

Esto evita que un snapshot de otro equipo o un backup antiguo dé una señal falsa
de recuperación.

## Timers de usuario

Los servicios usan una credencial cifrada de systemd. Créala solo después de
validar la copia manual:

~~~bash
dotfiles-backup-credential-init
just check-user-timers
just apply-user-timers
~~~

`dotfiles-backup-credential-init` cifra `RESTIC_PASSWORD` para el usuario con
`systemd-creds` y la vincula al host y TPM2. Si falla, deja los timers
desactivados y conserva el flujo manual hasta resolver el soporte local.

`just apply-user-timers` exige `ACTIVAR` y habilita únicamente:

- `restic-backup.timer`
- `restic-maintenance.timer`

Comprueba el resultado:

~~~bash
systemctl --user status restic-backup.service restic-maintenance.service
systemctl --user list-timers restic-backup.timer restic-maintenance.timer
journalctl --user -u restic-backup.service -u restic-maintenance.service
~~~

## Contenido y retención

La copia incluye las rutas existentes declaradas en
`backup/.config/restic/dotfiles.paths`, el checkout canónico registrado,
`$XDG_CONFIG_HOME/dotfiles`, el staging de Ludusavi y el canario. Incluye los
objetos Git del checkout para poder recuperar una rama completa. Omite cachés,
dependencias y artefactos regenerables según `dotfiles.excludes`.

La política conserva 7 snapshots diarios, 5 semanales y 12 mensuales.

Los nombres `desktop-backup*` son wrappers de compatibilidad. Usa
`dotfiles-backup*` en documentación y automatizaciones nuevas.

## Recuperación

Lista primero los snapshots del host correcto:

~~~bash
restic_host=${RESTIC_HOST:-$(hostname)}
with-secrets restic snapshots --host "$restic_host" --tag desktop
~~~

Restaura a un directorio vacío, nunca directamente sobre `HOME`:

~~~bash
restore_dir="$(mktemp -d)"
with-secrets restic restore ID_EXACTO --verify --target "$restore_dir"
~~~

Inspecciona la copia, selecciona los archivos necesarios y restaura de forma
manual. La recuperación completa de dotfiles se explica en
[RECOVERY.md](RECOVERY.md).

## Trabajo remoto en T3 Code (`request_secret`, firmas Git y 1Password)

- **`sudo` y tokens puntuales (`request_secret`):** usa la tarjeta privada de
  T3 Code con `delivery: "file"` para que el servidor guarde el valor (`0600`,
  TTL de ~24 h, sin salto de línea final) en
  `~/.t3/userdata/secrets/files/<32hex>` sin exponerlo en el chat. En Claude y
  Codex, `ai-guard.py` permite únicamente el patrón de nivel superior con ruta
  literal `sudo -S -p '' -v < /ruta/al/archivo && sudo -n <cmd>` (no asignes la
  ruta a una variable en el mismo comando; solo flags de validación, sin
  subcomando recibiendo el archivo por stdin ni tuberías/env overrides) y
  bloquea `Read`, `Grep`, `Write`, `Edit` y `apply_patch` sobre esa ruta
  (normalizando rutas relativas respecto a `cwd`); en local `sudo` lee hasta
  EOF, pero por un PTY remoto (`ssh -tt`) conviene añadir `\n`.
- **Firmas Git sin popups gráficos:** `home/dot_gitconfig` usa
  `/opt/1Password/op-ssh-sign` por defecto, que solo habla con la app gráfica
  local. En equipos que trabajan en remoto, crea una clave SSH dedicada solo a
  firma (`~/.ssh/id_ed25519_git_sign_<host>`, `0600`), regístrala en GitHub
  únicamente como *Signing Key*, añade su clave pública a
  `home/private_dot_ssh/allowed_signers` y sobrescribe en
  `~/.config/dotfiles/git.local` (fuera de Git):
  ~~~ini
  [gpg "ssh"]
      program = ssh-keygen
  [user]
      signingkey = ~/.ssh/id_ed25519_git_sign_<host>
  ~~~
- **1Password Service Account (opcional, servicio en segundo plano):** para que
  `op` lea referencias sin aprobación gráfica en un servidor con `t3 service
  install`, añade `OP_SERVICE_ACCOUNT_TOKEN` a `~/.t3/service.env` (`chmod 600`,
  protegido por `ai-guard.py` y las reglas `deny` de `sync-ai.py`) y ejecuta
  `t3 service restart`. **Limitación de 1Password:** las Service Accounts no
  pueden acceder a los vaults integrados `Personal`, `Private` ni `Employee`;
  solo a vaults personalizados creados aparte y concedidos al servicio. Los
  agentes de ese host heredan el acceso a esos vaults.
