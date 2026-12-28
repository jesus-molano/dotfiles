#!/usr/bin/env bash
set -euo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
helper="$repo_root/scripts/system-etc-transaction.sh"
test_root=$(mktemp -d)
trap 'rm -rf -- "$test_root"' EXIT

mkdir -p "$test_root/bin" "$test_root/source/udev/rules.d" "$test_root/etc/udev/rules.d" \
	"$test_root/config/dotfiles" "$test_root/state"
printf '%s\n' new-first >"$test_root/source/udev/rules.d/10-first.rules"
printf '%s\n' new-second >"$test_root/source/udev/rules.d/20-second.rules"
printf '%s\n' old-first >"$test_root/etc/udev/rules.d/10-first.rules"

cat >"$test_root/bin/pkexec" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
if [[ "$1" == /usr/bin/install && "${*: -1}" == *20-second.rules ]]; then
	exit 73
fi
exec "$@"
EOF
chmod +x "$test_root/bin/pkexec"

if PATH="$test_root/bin:$PATH" \
	DOTFILES_SYSTEM_ETC_SOURCE_ROOT="$test_root/source" \
	DOTFILES_SYSTEM_ETC_TARGET_ROOT="$test_root/etc" \
	DOTFILES_SYSTEM_ETC_PKEXEC=pkexec \
	XDG_STATE_HOME="$test_root/state" XDG_CONFIG_HOME="$test_root/config" \
	bash "$helper" --apply udev >/dev/null 2>&1; then
	printf '%s\n' 'El fallo simulado de install debía abortar.' >&2
	exit 1
fi
[[ $(<"$test_root/etc/udev/rules.d/10-first.rules") == old-first ]]
[[ ! -e "$test_root/etc/udev/rules.d/20-second.rules" ]]
backup_root=$(find "$test_root/state/dotfiles/system-backups" -mindepth 1 -maxdepth 1 -type d -print -quit)
grep -Fq $'existing\t'"$test_root/etc/udev/rules.d/10-first.rules"$'\t' "$backup_root/journal.tsv"
grep -Fq $'absent\t'"$test_root/etc/udev/rules.d/20-second.rules"$'\t' "$backup_root/journal.tsv"
[[ $(<"$backup_root/preimages$test_root/etc/udev/rules.d/10-first.rules") == old-first ]]

# Un segundo fallo dentro del rollback no debe impedir restaurar los demás
# destinos. El helper registra exactamente qué operación quedó pendiente.
rollback_root="$test_root/rollback-failure"
mkdir -p "$rollback_root/source/udev/rules.d" "$rollback_root/etc/udev/rules.d" \
	"$rollback_root/config" "$rollback_root/state"
printf '%s\n' new-first >"$rollback_root/source/udev/rules.d/10-first.rules"
printf '%s\n' new-second >"$rollback_root/source/udev/rules.d/20-second.rules"
printf '%s\n' new-third >"$rollback_root/source/udev/rules.d/30-third.rules"
printf '%s\n' old-first >"$rollback_root/etc/udev/rules.d/10-first.rules"
cat >"$test_root/bin/pkexec" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
if [[ "$1" == /usr/bin/install && "${*: -1}" == *30-third.rules ]]; then
	exit 73
fi
if [[ "$1" == /usr/bin/rm && "${*: -1}" == *20-second.rules ]]; then
	exit 74
fi
exec "$@"
EOF
chmod +x "$test_root/bin/pkexec"
if PATH="$test_root/bin:$PATH" \
	DOTFILES_SYSTEM_ETC_SOURCE_ROOT="$rollback_root/source" \
	DOTFILES_SYSTEM_ETC_TARGET_ROOT="$rollback_root/etc" \
	DOTFILES_SYSTEM_ETC_PKEXEC=pkexec \
	XDG_STATE_HOME="$rollback_root/state" XDG_CONFIG_HOME="$rollback_root/config" \
	bash "$helper" --apply udev >"$rollback_root/output" 2>&1; then
	printf '%s\n' 'El doble fallo simulado debía abortar.' >&2
	exit 1
fi
[[ $(<"$rollback_root/etc/udev/rules.d/10-first.rules") == old-first ]]
[[ $(<"$rollback_root/etc/udev/rules.d/20-second.rules") == new-second ]]
rollback_failure_backup=$(find "$rollback_root/state/dotfiles/system-backups" -mindepth 1 -maxdepth 1 -type d -print -quit)
grep -Fqx $'absent\t'"$rollback_root/etc/udev/rules.d/20-second.rules" \
	"$rollback_failure_backup/rollback-incomplete.tsv"
grep -Fq 'Incomplete rollback' "$rollback_root/output"

# TERM e INT pueden llegar entre dos copias. La segunda llamada simulada avisa
# al proceso real antes de escribir, de modo que el journal debe restaurar la
# primera copia una sola vez y conservar el código de señal.
assert_signal_rollback() {
	local signal=$1 expected_status=$2 signal_root
	signal_root="$test_root/signal-$signal"
	mkdir -p "$signal_root/bin" "$signal_root/source/udev/rules.d" \
		"$signal_root/etc/udev/rules.d" "$signal_root/config" "$signal_root/state"
	printf '%s\n' new-first >"$signal_root/source/udev/rules.d/10-first.rules"
	printf '%s\n' new-second >"$signal_root/source/udev/rules.d/20-second.rules"
	printf '%s\n' old-first >"$signal_root/etc/udev/rules.d/10-first.rules"
	cat >"$signal_root/bin/pkexec" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

if [[ "$1" == /usr/bin/install && "${*: -1}" == *20-second.rules ]]; then
	case "${TEST_INTERRUPT_SIGNAL:?}" in
		INT | TERM) ;;
		*) exit 2 ;;
	esac
	printf 'interrumpir %s\n' "$TEST_INTERRUPT_SIGNAL" >>"${TEST_PKEXEC_LOG:?}"
	kill "-$TEST_INTERRUPT_SIGNAL" "$PPID"
	exit 0
fi
printf '%s\n' "$*" >>"${TEST_PKEXEC_LOG:?}"
exec "$@"
EOF
	chmod +x "$signal_root/bin/pkexec"

	local status
	if PATH="$signal_root/bin:$PATH" \
		DOTFILES_SYSTEM_ETC_SOURCE_ROOT="$signal_root/source" \
		DOTFILES_SYSTEM_ETC_TARGET_ROOT="$signal_root/etc" \
		DOTFILES_SYSTEM_ETC_PKEXEC=pkexec \
		TEST_INTERRUPT_SIGNAL="$signal" TEST_PKEXEC_LOG="$signal_root/pkexec.log" \
		XDG_STATE_HOME="$signal_root/state" XDG_CONFIG_HOME="$signal_root/config" \
		bash "$helper" --apply udev >"$signal_root/output" 2>&1; then
		status=0
	else
		status=$?
	fi
	[[ "$status" -eq "$expected_status" ]]
	[[ $(<"$signal_root/etc/udev/rules.d/10-first.rules") == old-first ]]
	[[ ! -e "$signal_root/etc/udev/rules.d/20-second.rules" ]]
	grep -Fq 'Failure during apply-system; rolling back already-copied module.' "$signal_root/output"
	[[ $(grep -Fc '/usr/bin/rm -f -- ' "$signal_root/pkexec.log") -eq 1 ]]
	[[ $(grep -Fc '/usr/bin/cp --archive -- ' "$signal_root/pkexec.log") -eq 1 ]]
}

assert_signal_rollback TERM 143
assert_signal_rollback INT 130

cat >"$test_root/bin/pkexec" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
exec "$@"
EOF
chmod +x "$test_root/bin/pkexec"
PATH="$test_root/bin:$PATH" \
DOTFILES_SYSTEM_ETC_SOURCE_ROOT="$test_root/source" \
DOTFILES_SYSTEM_ETC_TARGET_ROOT="$test_root/etc" \
DOTFILES_SYSTEM_ETC_PKEXEC=pkexec \
XDG_STATE_HOME="$test_root/state-success" XDG_CONFIG_HOME="$test_root/config" \
bash "$helper" --apply udev >/dev/null
[[ $(<"$test_root/etc/udev/rules.d/10-first.rules") == new-first ]]
[[ $(<"$test_root/etc/udev/rules.d/20-second.rules") == new-second ]]
[[ -f "$test_root/state-success/dotfiles/last-system-backup" ]]

if DOTFILES_SYSTEM_ETC_TARGET_ROOT="$test_root/etc" XDG_CONFIG_HOME="$test_root/missing-config" \
	bash "$helper" --check systemd >/dev/null 2>&1; then
	printf '%s\n' 'systemd debe requerir configuración local del host.' >&2
	exit 1
fi
printf '%s\n' 'MNT_BACKUPS_UUID=ABCD-1234' 'MNT_BACKUPS_UID=1001' 'MNT_BACKUPS_GID=1002' \
	>"$test_root/config/dotfiles/systemd-mnt-backups.conf"
mkdir -p "$test_root/etc/systemd/system"
sed -e 's/@MNT_BACKUPS_UUID@/ABCD-1234/g' -e 's/@MNT_BACKUPS_UID@/1001/g' -e 's/@MNT_BACKUPS_GID@/1002/g' \
	"$repo_root/system-etc/systemd/system/mnt-backups.mount.template" \
	>"$test_root/etc/systemd/system/mnt-backups.mount"
cp -- "$repo_root/system-etc/systemd/system/mnt-backups.automount" "$test_root/etc/systemd/system/mnt-backups.automount"
# Capture first so set -e still fails the test when the helper exits non-zero.
check_output=$(DOTFILES_SYSTEM_ETC_TARGET_ROOT="$test_root/etc" XDG_CONFIG_HOME="$test_root/config" \
	bash "$helper" --check systemd)
grep -Fqx "= $test_root/etc/systemd/system/mnt-backups.mount" <<<"$check_output"

# sysctl se copia a /etc/sysctl.d, el único directorio que lee systemd-sysctl.
check_output=$(DOTFILES_SYSTEM_ETC_TARGET_ROOT="$test_root/etc" XDG_CONFIG_HOME="$test_root/config" \
	bash "$helper" --check sysctl)
grep -Fqx "+ $test_root/etc/sysctl.d/90-arp-multihome.conf" <<<"$check_output"
grep -Fqx "system_packages := \"sddm udev snapper systemd sysctl\"" "$repo_root/justfile"
mkdir -p "$test_root/sysctl-source/sysctl/nested"
printf '%s\n' 'kernel.example = 1' >"$test_root/sysctl-source/sysctl/nested/10-ignored.conf"
if DOTFILES_SYSTEM_ETC_SOURCE_ROOT="$test_root/sysctl-source" DOTFILES_SYSTEM_ETC_TARGET_ROOT="$test_root/etc" \
	bash "$helper" --check sysctl >/dev/null 2>&1; then
	printf '%s\n' 'sysctl debe rechazar subdirectorios que systemd-sysctl ignoraría.' >&2
	exit 1
fi

grep -Fqx 'apply-backup-automount:' "$repo_root/justfile"
grep -Fqx '    mount_unit=/etc/systemd/system/mnt-backups.mount' "$repo_root/justfile"
grep -Fqx '    automount_unit=/etc/systemd/system/mnt-backups.automount' "$repo_root/justfile"
grep -Fqx '    pkexec /usr/bin/systemctl daemon-reload' "$repo_root/justfile"
grep -Fqx '    pkexec /usr/bin/systemctl enable --now mnt-backups.automount' "$repo_root/justfile"
grep -Fq 'Exact rollback: pkexec systemctl disable --now mnt-backups.automount; pkexec systemctl daemon-reload' "$repo_root/justfile"

# snapper despliega /etc/snapper/configs/root y mapea snap-pac.ini a /etc/snap-pac.ini.
check_output=$(DOTFILES_SYSTEM_ETC_TARGET_ROOT="$test_root/etc" XDG_CONFIG_HOME="$test_root/config" \
	bash "$helper" --check snapper)
grep -Fqx "+ $test_root/etc/snapper/configs/root" <<<"$check_output"
grep -Fqx "+ $test_root/etc/snap-pac.ini" <<<"$check_output"
mkdir -p "$test_root/etc/snapper/configs"
cp -- "$repo_root/system-etc/snapper/configs/root" "$test_root/etc/snapper/configs/root"
cp -- "$repo_root/system-etc/snapper/snap-pac.ini" "$test_root/etc/snap-pac.ini"
check_output=$(DOTFILES_SYSTEM_ETC_TARGET_ROOT="$test_root/etc" XDG_CONFIG_HOME="$test_root/config" \
	bash "$helper" --check snapper)
grep -Fqx "= $test_root/etc/snapper/configs/root" <<<"$check_output"
grep -Fqx "= $test_root/etc/snap-pac.ini" <<<"$check_output"
grep -Fq 'Exact targets: /etc/snapper and /etc/snap-pac.ini' "$repo_root/justfile"
snapper_apply_root="$test_root/snapper-apply"
mkdir -p "$snapper_apply_root/etc" "$snapper_apply_root/state"
PATH="$test_root/bin:$PATH" \
	DOTFILES_SYSTEM_ETC_TARGET_ROOT="$snapper_apply_root/etc" \
	DOTFILES_SYSTEM_ETC_PKEXEC=pkexec \
	XDG_STATE_HOME="$snapper_apply_root/state" XDG_CONFIG_HOME="$test_root/config" \
	bash "$helper" --apply snapper >/dev/null
cmp -s "$repo_root/system-etc/snapper/configs/root" "$snapper_apply_root/etc/snapper/configs/root"
cmp -s "$repo_root/system-etc/snapper/snap-pac.ini" "$snapper_apply_root/etc/snap-pac.ini"
snapper_backup=$(find "$snapper_apply_root/state/dotfiles/system-backups" -mindepth 1 -maxdepth 1 -type d -print -quit)
grep -Fq $'absent\t'"$snapper_apply_root/etc/snap-pac.ini"$'\t' "$snapper_backup/journal.tsv"

printf '%s\n' 'PASS: system-etc revierte, registra preimágenes y protege systemd por host'
