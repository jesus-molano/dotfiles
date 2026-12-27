# Gestión de dotfiles con Chezmoi, dotf TUI y capa de IA cross-platform.

dotfiles_dir := justfile_directory()
system_packages := "sddm udev snapper systemd sysctl"

default:
    @just --justfile "{{ justfile() }}" --list

# Lista la composición resuelta; no necesita perfiles.
list:
    @python3 "{{ dotfiles_dir }}/scripts/dotfiles_host.py" --repo "{{ dotfiles_dir }}" show --safe-defaults

# Simula la composición local contra un HOME temporal con Chezmoi.
check:
    "{{ dotfiles_dir }}/scripts/chezmoi-lint.sh"

# Actualización unificada: git pull + chezmoi apply + IA + salud rápida.
up:
    "{{ dotfiles_dir }}/home/dot_local/bin/executable_dotf" up

# Aplica la configuración con Chezmoi (incluye scripts onchange).
apply:
    chezmoi apply

# Alias de apply.
install:
    chezmoi apply

# Muestra diferencias pendientes entre el repositorio y HOME sin escribir.
status:
    @chezmoi diff || true
    @just --justfile "{{ justfile() }}" ai-plan

# Alias de status.
plan:
    @just --justfile "{{ justfile() }}" status

# Previsualiza la migración única desde GNU Stow hacia Chezmoi.
migrate-from-stow:
    "{{ dotfiles_dir }}/scripts/migrate-from-stow.sh" --check

# Auditoría rápida del sistema vivo ya desplegado.
doctor:
    "{{ dotfiles_dir }}/scripts/doctor.sh" --live-only

# Auditoría completa (configuración + contratos + estado vivo).
doctor-full:
    "{{ dotfiles_dir }}/scripts/doctor.sh"

# Valida la rama en un HOME temporal, sin depender del despliegue activo.
lint:
    "{{ dotfiles_dir }}/scripts/doctor.sh" --config-only

# Suite portable ejecutable en Arch CI sin hardware, sesión gráfica ni secretos.
ci:
    "{{ dotfiles_dir }}/scripts/ci-check.sh"

# Alias de doctor (compatibilidad).
doctor-live:
    "{{ dotfiles_dir }}/scripts/doctor.sh" --live-only

# Descarga de forma explícita el modelo local de dictado.
dictation-setup model="base":
    "{{ dotfiles_dir }}/home/dot_local/bin/executable_local-dictation" setup {{ quote(model) }}

# AI clients configured in host.toml (default: claude,antigravity; codex stays plug-and-play).
# Preview the exact files and keys that ai-sync would change.
ai-plan:
    #!/usr/bin/env bash
    set -euo pipefail
    clients="${DOTFILES_AI_CLIENTS:-$(command -v ai-provider >/dev/null 2>&1 && ai-provider clients 2>/dev/null || echo claude,antigravity)}"
    python3 "{{ dotfiles_dir }}/scripts/sync-ai.py" plan --clients "$clients"

# Apply ai/ to configured AI clients in one transaction with a private backup.
ai-sync:
    #!/usr/bin/env bash
    set -euo pipefail
    clients="${DOTFILES_AI_CLIENTS:-$(command -v ai-provider >/dev/null 2>&1 && ai-provider clients 2>/dev/null || echo claude,antigravity)}"
    python3 "{{ dotfiles_dir }}/scripts/sync-ai.py" apply --clients "$clients" --interactive

# Verify the deployed state, generated files, skills and tests without writing.
ai-check:
    #!/usr/bin/env bash
    set -euo pipefail
    clients="${DOTFILES_AI_CLIENTS:-$(command -v ai-provider >/dev/null 2>&1 && ai-provider clients 2>/dev/null || echo claude,antigravity)}"
    python3 "{{ dotfiles_dir }}/scripts/sync-ai.py" check --clients "$clients"
    python3 "{{ dotfiles_dir }}/scripts/render-ai.py" --check
    just --justfile "{{ justfile() }}" skills-check
    just --justfile "{{ justfile() }}" ai-tests
    if [[ ",$clients," == *,codex,* || "$clients" == all || "$clients" == both ]]; then
        python3 "{{ dotfiles_dir }}/scripts/check-skills.py" --agents-root "${CODEX_HOME:-$HOME/.codex}/agents" --required-agent reviewer-web --required-agent reviewer-standards --installed-skills-root "$HOME/.agents/skills"
    fi
    if [[ ",$clients," == *,antigravity,* || "$clients" == all ]]; then
        python3 "{{ dotfiles_dir }}/scripts/check-skills.py" --installed-skills-root "$HOME/.gemini/config/skills"
    fi
    if command -v claude >/dev/null; then
        claude plugin validate "{{ dotfiles_dir }}/ai/skills"
    else
        echo 'claude not installed: skipped plugin validate'
    fi

# Measure skill routing with real runs (costs tokens; defaults: 1 run per case, $4 cap).
ai-eval *args:
    "{{ dotfiles_dir }}/scripts/ai-eval.sh" {{ args }}

# Smoke-test skill routing on Antigravity / Gemini 4 via `agy -p`.
ai-eval-antigravity *args:
    python3 "{{ dotfiles_dir }}/scripts/ai-eval-antigravity.py" {{ args }}

# Static checks of the versioned skills and rendered Codex agent files.
skills-check:
    python3 "{{ dotfiles_dir }}/scripts/check-skills.py" --required-agent reviewer-web --required-agent reviewer-standards

# Python regressions for the AI tooling, without writing bytecode to the repository.
ai-tests:
    env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "{{ dotfiles_dir }}/scripts/tests" -p 'test_*.py'

# Prepara Node en mise y muestra si fnm siguen pendientes de migración.
toolchain-check:
    "{{ dotfiles_dir }}/scripts/migrate-node-to-mise.sh" --check

# Retira fnm solo tras validar mise; con rollback.
toolchain-migrate:
    "{{ dotfiles_dir }}/scripts/migrate-node-to-mise.sh" --apply

# Compara la instalación y la receta fijada con la última release oficial.
codexbar-check:
    "{{ dotfiles_dir }}/scripts/codexbar-official" check

# Verifica el checksum oficial y prueba CodexBar sin instalarlo.
codexbar-test:
    "{{ dotfiles_dir }}/scripts/codexbar-official" test

# Prueba y construye mediante Shelly la receta oficial revisada.
codexbar-build:
    "{{ dotfiles_dir }}/scripts/codexbar-official" build

# Comprueba el SDK Android local sin descargar herramientas ni aceptar licencias.
android-check:
    "{{ dotfiles_dir }}/home/dot_local/bin/executable_android-sdk-check"

# Revisa los timers de usuario de backup sin activarlos.
check-user-timers:
    @systemctl --user is-enabled restic-backup.timer restic-maintenance.timer || true
    @systemctl --user list-timers restic-backup.timer restic-maintenance.timer --no-pager

# Activa únicamente los dos timers Restic tras desplegar y configurar secretos.
apply-user-timers:
    #!/usr/bin/env bash
    set -euo pipefail
    printf '%s\n' 'Unidades exactas: restic-backup.timer y restic-maintenance.timer (usuario actual).'
    printf 'Escribe ACTIVAR: '
    read -r confirmation
    [[ "$confirmation" == ACTIVAR ]] || {
        printf '%s\n' 'Cancelado sin cambios.'
        exit 1
    }
    systemctl --user daemon-reload
    systemctl --user enable --now restic-backup.timer restic-maintenance.timer

# Revisa el mantenimiento físico existente sin cambiar servicios.
check-maintenance:
    @systemctl is-enabled btrfs-scrub@-.timer smartd.service || true
    @systemctl list-timers btrfs-scrub@-.timer --no-pager
    @just --justfile "{{ justfile() }}" check-system snapper

# Activa solo las unidades inspeccionadas; la configuración Snapper se aplica aparte.
apply-maintenance:
    #!/usr/bin/env bash
    set -euo pipefail
    printf '%s\n' 'Unidades exactas: btrfs-scrub@-.timer y smartd.service.'
    printf '%s\n' 'Rollback: pkexec systemctl disable --now btrfs-scrub@-.timer smartd.service'
    printf 'Escribe ACTIVAR: '
    read -r confirmation
    [[ "$confirmation" == ACTIVAR ]] || {
        printf '%s\n' 'Cancelado sin cambios.'
        exit 1
    }
    pkexec /usr/bin/systemctl enable --now btrfs-scrub@-.timer smartd.service

# Revisa un módulo de sistema permitido sin escribir en /etc.
check-system module:
    #!/usr/bin/env bash
    set -euo pipefail
    "{{ dotfiles_dir }}/scripts/system-etc-transaction.sh" --check {{ quote(module) }}

# Instala copias en /etc con confirmación y backup; no crea enlaces a HOME.
apply-system module:
    #!/usr/bin/env bash
    set -euo pipefail
    module={{ quote(module) }}
    read -r -a allowed <<< "{{ system_packages }}"
    [[ " ${allowed[*]} " == *" $module "* ]] || {
        printf 'Módulo de sistema no permitido: %s\n' "$module" >&2
        exit 2
    }

    source_root="{{ dotfiles_dir }}/system-etc/$module"
    target_root="/etc/$module"
    [[ -d "$source_root" ]] || {
        printf 'No existe el módulo: %s\n' "$source_root" >&2
        exit 2
    }

    if [[ "$module" == sddm ]]; then
        printf 'Destinos exactos: /etc/sddm.conf.d y /etc/sddm/themes\n'
    elif [[ "$module" == sysctl ]]; then
        printf 'Destino exacto: /etc/sysctl.d\n'
    elif [[ "$module" == snapper ]]; then
        printf 'Destinos exactos: /etc/snapper y /etc/snap-pac.ini\n'
    else
        printf 'Destino exacto: %s\n' "$target_root"
    fi
    printf 'Se copiarán archivos y se respaldarán los existentes. Escribe APLICAR: '
    read -r confirmation
    [[ "$confirmation" == APLICAR ]] || {
        printf 'Cancelado sin cambios.\n'
        exit 1
    }

    "{{ dotfiles_dir }}/scripts/system-etc-transaction.sh" --apply "$module"

# Activa únicamente el automount de backups después de aplicar system-etc.
apply-backup-automount:
    #!/usr/bin/env bash
    set -euo pipefail
    mount_unit=/etc/systemd/system/mnt-backups.mount
    automount_unit=/etc/systemd/system/mnt-backups.automount
    for unit in "$mount_unit" "$automount_unit"; do
        [[ -f "$unit" && ! -L "$unit" ]] || {
            printf 'Falta la unidad aplicada por system-etc: %s\n' "$unit" >&2
            printf '%s\n' 'Ejecuta primero: just apply-system systemd'
            exit 2
        }
    done
    printf 'Unidades exactas: %s y %s\n' "$mount_unit" "$automount_unit"
    printf '%s\n' 'Acciones: daemon-reload y enable --now de mnt-backups.automount.'
    printf '%s\n' 'Rollback exacto: pkexec systemctl disable --now mnt-backups.automount; pkexec systemctl daemon-reload'
    printf '%s\n' 'No se modificará ningún otro módulo ni unidad.'
    printf 'Escribe ACTIVAR: '
    read -r confirmation
    [[ "$confirmation" == ACTIVAR ]] || {
        printf 'Cancelado sin cambios.\n'
        exit 1
    }
    pkexec /usr/bin/systemctl daemon-reload
    pkexec /usr/bin/systemctl enable --now mnt-backups.automount
    /usr/bin/systemctl is-enabled --quiet mnt-backups.automount
    /usr/bin/systemctl is-active --quiet mnt-backups.automount

# Lista, sin modificar nada, los paquetes seleccionados.
packages:
    @"{{ dotfiles_dir }}/scripts/lib/install_package_ops.sh" --list --repo "{{ dotfiles_dir }}" --safe-defaults
