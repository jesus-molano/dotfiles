#!/usr/bin/env bash
set -euo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
readonly helper=${1:-"$repo_root/home/dot_local/bin/executable_ensure-deskflow-tray"}
readonly autostart="$repo_root/home/dot_config/hypr/config/autostart.lua"
test_root=$(mktemp -d)
trap 'rm -rf -- "$test_root"' EXIT
mkdir -p "$test_root/bin" "$test_root/config/Deskflow"

test -x "$helper"

cat >"$test_root/bin/deskflow" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF

cat >"$test_root/bin/pgrep" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
[[ "${TEST_RUNNING:-0}" == 1 ]]
EOF

cat >"$test_root/bin/sleep" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF

cat >"$test_root/bin/busctl" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
service="${*: -1}"
printf '%s\n' "$service" >>"$TEST_BUSCTL_LOG"
attempts=0
attempt_file="$TEST_ATTEMPTS.$service"
[[ -f "$attempt_file" ]] && attempts=$(<"$attempt_file")
attempts=$((attempts + 1))
printf '%s' "$attempts" >"$attempt_file"
((attempts >= TEST_READY_AFTER))
EOF

cat >"$test_root/bin/uwsm" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "$*" >>"$TEST_LAUNCH_LOG"
EOF

chmod +x "$test_root/bin/"*

run_helper() {
	rm -f -- "$test_root/attempts."* "$test_root/busctl.log" "$test_root/launch.log"
	PATH="$test_root/bin:/usr/bin" \
		XDG_CONFIG_HOME="$test_root/config" \
		TEST_ATTEMPTS="$test_root/attempts" \
		TEST_BUSCTL_LOG="$test_root/busctl.log" \
		TEST_LAUNCH_LOG="$test_root/launch.log" \
		TEST_READY_AFTER="${TEST_READY_AFTER:-1}" \
		TEST_RUNNING="${TEST_RUNNING:-0}" \
		"$helper"
}

# 1. Missing Deskflow.conf: do not launch.
run_helper
[[ ! -e "$test_root/launch.log" ]]

# 2. coreMode=0 under [core]: do not launch.
printf '[core]\ncoreMode=0\n' >"$test_root/config/Deskflow/Deskflow.conf"
run_helper
[[ ! -e "$test_root/launch.log" ]]

# 3. coreMode=2 outside [core]: do not launch.
printf '[gui]\ncoreMode=2\n[core]\ncoreMode=0\n' >"$test_root/config/Deskflow/Deskflow.conf"
run_helper
[[ ! -e "$test_root/launch.log" ]]

# 4. Already running deskflow instance: do not launch duplicate.
printf '[core]\ncoreMode=2\n' >"$test_root/config/Deskflow/Deskflow.conf"
TEST_RUNNING=1 run_helper
[[ ! -e "$test_root/launch.log" ]]

# 5. Configured host, watcher and portal ready on 3rd attempt: launch once.
TEST_READY_AFTER=3 run_helper
[[ $(wc -l <"$test_root/launch.log") == 1 ]]
[[ $(<"$test_root/launch.log") == 'app -- deskflow' ]]
grep -Fxq 'org.kde.StatusNotifierWatcher' "$test_root/busctl.log"
grep -Fxq 'org.freedesktop.portal.Desktop' "$test_root/busctl.log"

# 6. Watcher/portal never ready: exit 0 without launching.
TEST_READY_AFTER=99 run_helper
[[ ! -e "$test_root/launch.log" ]]

# 7. Autostart contract in Hyprland config.
grep -Fq 'hl.exec_cmd("ensure-deskflow-tray")' "$autostart"

printf '%s\n' 'PASS: Deskflow espera al tray y al portal antes de arrancar en hosts configurados'
