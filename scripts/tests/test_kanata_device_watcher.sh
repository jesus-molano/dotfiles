#!/usr/bin/env bash

set -euo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
readonly helper=${1:-"$repo_root/home/dot_local/bin/executable_kanata-device-watcher"}
test_root=$(mktemp -d)
trap 'rm -rf -- "$test_root"' EXIT

mkdir -p "$test_root/bin" "$test_root/dev/input" "$test_root/proc"

cat >"$test_root/bin/udevadm" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
[[ "$*" == "monitor --udev --property --subsystem-match=input" ]] || {
	printf 'udevadm inesperado: %s\n' "$*" >&2
	exit 2
}
cat "$TEST_EVENTS"
EOF

cat >"$test_root/bin/systemctl" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
case "$*" in
"--user is-active --quiet kanata.service")
	[[ "$(cat "$TEST_ACTIVE")" == "1" ]]
	;;
"--user show -p MainPID --value kanata.service")
	cat "$TEST_PID"
	;;
"--user restart kanata.service")
	printf 'restart\n' >>"$TEST_LOG"
	if [[ ${TEST_RESTART_FAIL:-0} == 1 ]]; then
		exit 1
	fi
	if [[ -s "$TEST_NEXT_PID" ]]; then
		cat "$TEST_NEXT_PID" >"$TEST_PID"
	fi
	;;
*)
	printf 'systemctl inesperado: %s\n' "$*" >&2
	exit 2
	;;
esac
EOF

chmod +x "$test_root/bin/udevadm" "$test_root/bin/systemctl"

export PATH="$test_root/bin:$PATH"
export KANATA_WATCHER_SERVICE='kanata.service'
export KANATA_WATCHER_SETTLE_SECONDS='0'
export KANATA_WATCHER_POST_RESTART_GRACE_SECONDS='0'
export KANATA_WATCHER_PROC_ROOT="$test_root/proc"
export KANATA_WATCHER_DEV_PREFIX="$test_root/dev/input/event"
export TEST_EVENTS="$test_root/events"
export TEST_ACTIVE="$test_root/active"
export TEST_PID="$test_root/pid"
export TEST_NEXT_PID="$test_root/next_pid"
export TEST_LOG="$test_root/log"

reset_state() {
	rm -rf -- "${test_root:?}/proc" "${test_root:?}/dev/input"
	mkdir -p "$test_root/proc/100/fd" "$test_root/proc/200/fd" "$test_root/dev/input"
	printf '1\n' >"$TEST_ACTIVE"
	printf '100\n' >"$TEST_PID"
	: >"$TEST_NEXT_PID"
	: >"$TEST_LOG"
	: >"$TEST_EVENTS"
}

assert_restarts() {
	local expected=$1 label=$2 actual
	actual=$(grep -Fxc 'restart' "$TEST_LOG" || true)
	if [[ "$actual" != "$expected" ]]; then
		printf 'FAIL (%s): esperados %s reinicios, obtenidos %s\n' "$label" "$expected" "$actual" >&2
		exit 1
	fi
}

# 1. Bluetooth keyboard add not held by active Kanata triggers exactly 1 restart.
reset_state
: >"$test_root/dev/input/event3"
cat >"$TEST_EVENTS" <<EOF
UDEV  [1.0] add      /devices/virtual/misc/uhid/0005:05AC:0250/input/input1/event3 (input)
ACTION=add
DEVNAME=$test_root/dev/input/event3
ID_INPUT_KEYBOARD=1
ID_BUS=bluetooth

EOF
"$helper" >/dev/null
assert_restarts 1 'bt keyboard not held'

# 2. Bluetooth keyboard add already held by active Kanata triggers 0 restarts.
reset_state
: >"$test_root/dev/input/event3"
ln -s "$test_root/dev/input/event3" "$test_root/proc/100/fd/8"
cat >"$TEST_EVENTS" <<EOF
ACTION=add
DEVNAME=$test_root/dev/input/event3
ID_INPUT_KEYBOARD=1
ID_BUS=bluetooth

EOF
"$helper" >/dev/null
assert_restarts 0 'bt keyboard already held'

# 3. Virtual keyboard (empty ID_BUS) triggers 0 restarts.
reset_state
: >"$test_root/dev/input/event18"
cat >"$TEST_EVENTS" <<EOF
ACTION=add
DEVNAME=$test_root/dev/input/event18
ID_INPUT_KEYBOARD=1

EOF
"$helper" >/dev/null
assert_restarts 0 'virtual keyboard'

# 4. Non-keyboard Bluetooth device triggers 0 restarts.
reset_state
: >"$test_root/dev/input/event2"
cat >"$TEST_EVENTS" <<EOF
ACTION=add
DEVNAME=$test_root/dev/input/event2
ID_BUS=bluetooth

EOF
"$helper" >/dev/null
assert_restarts 0 'non-keyboard bt device'

# 5. Platform keyboard device triggers 0 restarts.
reset_state
: >"$test_root/dev/input/event5"
cat >"$TEST_EVENTS" <<EOF
ACTION=add
DEVNAME=$test_root/dev/input/event5
ID_INPUT_KEYBOARD=1
ID_BUS=platform

EOF
"$helper" >/dev/null
assert_restarts 0 'platform device'

# 6. ACTION=remove on Bluetooth keyboard triggers 0 restarts.
reset_state
: >"$test_root/dev/input/event3"
cat >"$TEST_EVENTS" <<EOF
ACTION=remove
DEVNAME=$test_root/dev/input/event3
ID_INPUT_KEYBOARD=1
ID_BUS=bluetooth

EOF
"$helper" >/dev/null
assert_restarts 0 'bt keyboard remove'

# 7. Inactive kanata.service (emergency exit or manual stop) triggers 0 restarts.
reset_state
printf '0\n' >"$TEST_ACTIVE"
: >"$test_root/dev/input/event3"
cat >"$TEST_EVENTS" <<EOF
ACTION=add
DEVNAME=$test_root/dev/input/event3
ID_INPUT_KEYBOARD=1
ID_BUS=bluetooth

EOF
"$helper" >/dev/null
assert_restarts 0 'kanata inactive'

# 8. Dual-interface USB keyboard triggers 1 restart total (second sees new PID).
reset_state
: >"$test_root/dev/input/event2"
: >"$test_root/dev/input/event3"
ln -s "$test_root/dev/input/event2" "$test_root/proc/200/fd/8"
ln -s "$test_root/dev/input/event3" "$test_root/proc/200/fd/9"
printf '200\n' >"$TEST_NEXT_PID"
cat >"$TEST_EVENTS" <<EOF
ACTION=add
DEVNAME=$test_root/dev/input/event2
ID_INPUT_KEYBOARD=1
ID_BUS=usb

ACTION=add
DEVNAME=$test_root/dev/input/event3
ID_INPUT_KEYBOARD=1
ID_BUS=usb
EOF
"$helper" >/dev/null
assert_restarts 1 'dual-interface usb keyboard'

# 9. Disappeared device node triggers 0 restarts.
reset_state
cat >"$TEST_EVENTS" <<EOF
ACTION=add
DEVNAME=$test_root/dev/input/event9
ID_INPUT_KEYBOARD=1
ID_BUS=bluetooth

EOF
"$helper" >/dev/null
assert_restarts 0 'disappeared device'

# 10. Vanished /proc/<pid>/fd directory (TOCTOU) triggers 0 restarts.
reset_state
: >"$test_root/dev/input/event3"
printf '999\n' >"$TEST_PID"
cat >"$TEST_EVENTS" <<EOF
ACTION=add
DEVNAME=$test_root/dev/input/event3
ID_INPUT_KEYBOARD=1
ID_BUS=bluetooth

EOF
"$helper" >/dev/null
assert_restarts 0 'vanished pid fd dir'

# 11. Properties reset between blocks: BT add followed by virtual add restarts once.
reset_state
: >"$test_root/dev/input/event3"
: >"$test_root/dev/input/event18"
cat >"$TEST_EVENTS" <<EOF
ACTION=add
DEVNAME=$test_root/dev/input/event3
ID_INPUT_KEYBOARD=1
ID_BUS=bluetooth

ACTION=add
DEVNAME=$test_root/dev/input/event18
ID_INPUT_KEYBOARD=1

EOF
"$helper" >/dev/null
assert_restarts 1 'property reset between events'

# 12. Non-eventN nodes (e.g., mouse0 or event3a) trigger 0 restarts.
reset_state
: >"$test_root/dev/input/mouse0"
: >"$test_root/dev/input/event3a"
cat >"$TEST_EVENTS" <<EOF
ACTION=add
DEVNAME=$test_root/dev/input/mouse0
ID_INPUT_KEYBOARD=1
ID_BUS=bluetooth

ACTION=add
DEVNAME=$test_root/dev/input/event3a
ID_INPUT_KEYBOARD=1
ID_BUS=bluetooth

EOF
"$helper" >/dev/null
assert_restarts 0 'non-eventN device nodes'

# 13. Failed restart logs an error and does not kill the watcher loop.
reset_state
: >"$test_root/dev/input/event3"
: >"$test_root/dev/input/event4"
cat >"$TEST_EVENTS" <<EOF
ACTION=add
DEVNAME=$test_root/dev/input/event3
ID_INPUT_KEYBOARD=1
ID_BUS=bluetooth

ACTION=add
DEVNAME=$test_root/dev/input/event4
ID_INPUT_KEYBOARD=1
ID_BUS=bluetooth

EOF
TEST_RESTART_FAIL=1 "$helper" >/dev/null 2>&1
assert_restarts 2 'watcher survives failed restart'

printf '%s\n' 'PASS: kanata-device-watcher recupera teclados Bluetooth/USB sin bucles ni reinicios innecesarios'
