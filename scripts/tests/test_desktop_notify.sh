#!/usr/bin/env bash
set -euo pipefail
repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
helper="$repo_root/home/dot_local/bin/executable_desktop-notify"
test_root=$(mktemp -d)
trap 'rm -rf -- "$test_root"' EXIT
mkdir -p "$test_root/bin"
export TEST_LOG="$test_root/log"
cat >"$test_root/bin/notify-send" <<'MOCK'
#!/usr/bin/env bash
printf '%s\n' "$@" >"$TEST_LOG"
exit "${TEST_NOTIFY_STATUS:-0}"
MOCK
cat >"$test_root/bin/noctalia" <<'MOCK'
#!/usr/bin/env bash
printf 'noctalia:%s\n' "$*" >>"$TEST_LOG"
MOCK
chmod +x "$test_root/bin/"*
PATH="$test_root/bin:$PATH" "$helper" '-Backup' 'Falló el backup (código 1)'
expected=$'--app-name=dotfiles\n--urgency=normal\n--hint=boolean:transient:false\n--\n-Backup\nFalló el backup (código 1)'
[[ $(<"$TEST_LOG") == "$expected" ]]
# Delivery errors must not change the result of the task being reported.
PATH="$test_root/bin:$PATH" TEST_NOTIFY_STATUS=1 "$helper" Backup Error
grep -Fxq 'noctalia:msg notification-show Backup -- Error' "$TEST_LOG"
# Antigravity Stop hook notifies via desktop-notify and emits {"decision":"stop"}.
mkdir -p "$test_root/home/.local/bin"
ln -s "$helper" "$test_root/home/.local/bin/desktop-notify"
stop_out=$(HOME="$test_root/home" PATH="$test_root/bin:$PATH" "$repo_root/home/dot_local/bin/executable_antigravity-notify" <<<'{"prompt":"secret"}')
[[ "$stop_out" == '{"decision":"stop"}' ]]
grep -Fxq 'Antigravity' "$TEST_LOG"
grep -Fxq 'Turno completado' "$TEST_LOG"
printf '%s\n' 'PASS: avisos normales conservables en historial; fallback sin propagar errores'
