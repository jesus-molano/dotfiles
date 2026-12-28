#!/usr/bin/env bash
set -euo pipefail
repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
bin="$repo_root/home/dot_local/bin"
test_root=$(mktemp -d)
trap 'rm -rf -- "$test_root"' EXIT
mkdir -p "$test_root/bin"
export TEST_LOG="$test_root/log" TEST_CLIENTS="$test_root/clients"
export TEST_VISIBLE=false TEST_ACTIVE_CLASS='' TEST_ACTIVE_WORKSPACE=''
cat >"$test_root/bin/hyprctl" <<'SH'
#!/usr/bin/env bash
case "$1" in
clients) cat "$TEST_CLIENTS" ;;
monitors) if [[ $TEST_VISIBLE == true ]]; then printf '%s\n' '[{"specialWorkspace":{"name":"special:ai"}}]'; else printf '[]\n'; fi ;;
activewindow) if [[ -n ${TEST_ACTIVE_CLASS:-} ]]; then printf '{"class":"%s","workspace":{"name":"%s"}}\n' "$TEST_ACTIVE_CLASS" "${TEST_ACTIVE_WORKSPACE:-special:ai}"; else printf '{}\n'; fi ;;
eval) printf '%s\n' "$2" >>"$TEST_LOG" ;;
*) exit 2 ;;
esac
SH
cat >"$test_root/bin/app" <<'SH'
#!/usr/bin/env bash
printf 'app:%s\n' "$*" >>"$TEST_LOG"
SH
cat >"$test_root/bin/pgrep" <<'SH'
#!/usr/bin/env bash
exit "${TEST_RUNNING:-1}"
SH
cat >"$test_root/bin/uwsm" <<'SH'
#!/usr/bin/env bash
printf 'uwsm:%s\n' "$*" >>"$TEST_LOG"
printf '%s\n' '[{"class":"codex-desktop","workspace":{"name":"special:ai"}}]' >"$TEST_CLIENTS"
SH
chmod +x "$test_root/bin/"*
export HYPRCTL_BIN="$test_root/bin/hyprctl" CHATGPT_BIN="$test_root/bin/app" UWSM_BIN="$test_root/bin/uwsm"
export PGREP_BIN="$test_root/bin/pgrep" CHATGPT_RUNTIME="$test_root/bin/app"
: >"$TEST_LOG"
TEST_RUNNING=0 "$bin/executable_start-chatgpt-background"
[[ ! -s $TEST_LOG ]]
TEST_RUNNING=1 "$bin/executable_start-chatgpt-background"
grep -Fxq 'app:' "$TEST_LOG"
: >"$TEST_LOG"
CHATGPT_RUNTIME="$test_root/absent" "$bin/executable_start-chatgpt-background" 2>"$test_root/missing"
[[ ! -s $TEST_LOG ]]
grep -q 'no está instalado' "$test_root/missing"
# A closed overlay is revealed and focuses codex-desktop without starting a second instance.
printf '%s\n' '[{"class":"codex-desktop","workspace":{"name":"special:ai"}}]' >"$TEST_CLIENTS"
"$bin/executable_hypr-chatgpt"
grep -Fq 'toggle_special("ai")' "$TEST_LOG"
grep -Fq 'hl.dsp.focus' "$TEST_LOG"
if grep -q uwsm "$TEST_LOG"; then exit 1; fi
# Visible overlay focused on codex-desktop toggles it closed.
: >"$TEST_LOG"
TEST_VISIBLE=true TEST_ACTIVE_CLASS=codex-desktop "$bin/executable_hypr-chatgpt"
grep -Fq 'toggle_special("ai")' "$TEST_LOG"
if grep -q 'hl.dsp.focus' "$TEST_LOG"; then exit 1; fi
# Visible overlay focused on another tab focuses codex-desktop without hiding.
: >"$TEST_LOG"
TEST_VISIBLE=true TEST_ACTIVE_CLASS=antigravity-app "$bin/executable_hypr-chatgpt"
grep -Fq 'hl.dsp.focus' "$TEST_LOG"
if grep -q toggle_special "$TEST_LOG"; then exit 1; fi
# Capture/project focus must not hide an already visible overlay.
: >"$TEST_LOG"
TEST_VISIBLE=true TEST_ACTIVE_CLASS=codex-desktop "$bin/executable_hypr-chatgpt" --focus
grep -Fq 'hl.dsp.focus' "$TEST_LOG"
if grep -q toggle_special "$TEST_LOG"; then exit 1; fi
# A normal workspace is focused rather than moved.
printf '%s\n' '[{"class":"codex-desktop","workspace":{"name":"2"}}]' >"$TEST_CLIENTS"
"$bin/executable_hypr-chatgpt" --focus
grep -Fq 'hl.dsp.focus' "$TEST_LOG"
# A missing instance is started, then revealed.
printf '[]\n' >"$TEST_CLIENTS"
: >"$TEST_LOG"
"$bin/executable_hypr-chatgpt"
grep -Fq "uwsm:app -- $CHATGPT_BIN" "$TEST_LOG"
grep -Fq 'toggle_special("ai")' "$TEST_LOG"
grep -Fq 'hl.dsp.focus' "$TEST_LOG"
# URI arguments reach a running app, without treating them as shell code.
: >"$TEST_LOG"
"$bin/executable_hypr-chatgpt" --focus 'codex://example?value=a%20b'
grep -Fq 'codex://example?value=a%20b' "$TEST_LOG"
grep -Fq 'start-ai-background' "$repo_root/home/dot_config/hypr/config/autostart.lua"
grep -Fq 'special:ai silent' "$repo_root/home/dot_config/hypr/config/windowrules.lua"
if grep -Fq 'group = "set"' "$repo_root/home/dot_config/hypr/config/windowrules.lua"; then
	printf '%s\n' 'FAIL: windowrules.lua no debe forzar group = "set" en special:ai.' >&2
	exit 1
fi
grep -Fq 'group_on_movetoworkspace = false' "$repo_root/home/dot_config/hypr/config/decorations.lua"
grep -Fq 'hyper .. " + W", hl.dsp.exec_cmd("hypr-ai")' "$repo_root/home/dot_config/hypr/config/user-binds.lua"
# Orca was removed; keep its launchers, autostart and window rules from returning.
for retired in hypr-orca start-orca-background orca-safe-settings; do
	[[ ! -e "$repo_root/home/dot_local/bin/executable_$retired" ]] || exit 1
done
if grep -rq 'orca' "$repo_root/home/dot_config/hypr/config/"; then exit 1; fi
desktop-file-validate "$repo_root/home/dot_local/share/applications/codex-desktop.desktop"
[[ $(grep -c '^Exec=.*CODEX_LINUX_DISABLE_USAGE_REPORTING=1' "$repo_root/home/dot_local/share/applications/codex-desktop.desktop") == 2 ]]
printf '%s\n' 'PASS: ChatGPT inicia oculto; Hyper+W alterna, --focus conserva visible'
