# Recuperación y backups

Hay tres ámbitos distintos. No mezcles sus mecanismos:

| Ámbito | Mecanismo |
|---|---|
| HOME y archivos gestionados | Chezmoi (`chezmoi diff`, `chezmoi apply`, historial Git) |
| Capa de IA (`~/.claude`, `~/.codex`, `~/.gemini`) | Backups privados transaccionales de `sync-ai.py` |
| Paquetes Pacman/AUR y Flatpaks | Estado del gestor de paquetes; no se revierte automáticamente |
| `/etc` | Journal y preimágenes de `system-etc-transaction.sh` |

## Recuperación en HOME (Chezmoi)

Chezmoi nunca sobrescribe cambios locales en silencio: muestra el diff y pregunta qué hacer. Si quieres deshacer un cambio tras un `git pull`:

```bash
chezmoi diff
git -C ~/.dotfiles log -n 10 --oneline
git -C ~/.dotfiles revert <commit>
chezmoi apply
```

Si la migración inicial desde GNU Stow falló o necesitas inspeccionar qué symlinks se retiraron, el listado exacto queda guardado en:

```text
$XDG_STATE_HOME/dotfiles/stow-migration-backup-YYYYMMDD-HHMMSS.tsv
```

## Recuperación de la capa de IA

Cada ejecución de `sync-ai.py apply` con cambios guarda un journal y snapshot privado en:

```text
$XDG_STATE_HOME/dotfiles/ai/backups/<timestamp>/transaction.json
```

Para revertir esa transacción:

```bash
python3 ~/.dotfiles/scripts/sync-ai.py rollback --backup <ruta-del-backup>
```

## Recuperación de /etc

Cada `just apply-system MODULO` guarda `journal.tsv` y `preimages/` bajo `$XDG_STATE_HOME/dotfiles/system-backups/`. Un fallo, `INT` o `TERM` durante la copia activa el rollback automático.

Para una restauración posterior:

1. Lee `$XDG_STATE_HOME/dotfiles/last-system-backup`.
2. Abre el `journal.tsv` de ese snapshot.
3. Verifica cada destino y su preimagen.
4. Restaura solo los destinos confirmados con Polkit.
5. Ejecuta la recarga específica del subsistema afectado.

No copies a ciegas todo `preimages/` sobre `/etc`. Consulta [SYSTEM-ETC.md](SYSTEM-ETC.md).

## Recuperación desde Restic

Restaura primero en un directorio vacío y verifica el contenido. El backup incluye el checkout canónico con objetos Git y la configuración privada del host. Sigue [BACKUP-AND-SECRETS.md](BACKUP-AND-SECRETS.md) para seleccionar el host y el snapshot exactos.
