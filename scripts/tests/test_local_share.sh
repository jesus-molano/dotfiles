#!/usr/bin/env bash
set -euo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
readonly share=${1:-"$repo_root/home/dot_local/bin/executable_local-share"}
readonly launcher=${2:-"$repo_root/home/dot_local/bin/executable_desktop-launcher"}
test_root=$(mktemp -d /tmp/local-share-test.XXXXXX)
trap 'rm -rf -- "$test_root"' EXIT
mkdir -p "$test_root/bin" "$test_root/rt" "$test_root/files"

cat >"$test_root/bin/systemd-run" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
printf '%s\0' "$@" >>"$TEST_SYSTEMD_LOG"
EOF

cat >"$test_root/bin/wl-paste" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
if [[ "${1:-}" == --list-types ]]; then
	printf '%s' "${TEST_CLIP_TYPES:-}"
	exit 0
fi
mime=''
while (($#)); do
	case "$1" in
	--type)
		mime=${2:-}
		shift 2
		;;
	--no-newline)
		shift
		;;
	*)
		shift
		;;
	esac
done
case "$mime" in
text/uri-list)
	printf '%s' "${TEST_CLIP_URI_LIST:-}"
	;;
image/*)
	cat -- "${TEST_CLIP_IMAGE_FILE:?}"
	;;
*)
	cat -- "${TEST_CLIP_TEXT_FILE:?}"
	;;
esac
EOF

cat >"$test_root/bin/localsend" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
printf '%s\0' "$@" >>"$TEST_LOCALSEND_LOG"
EOF

cat >"$test_root/bin/zenity" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "$TEST_PICKED_PATH"
EOF

cat >"$test_root/bin/noctalia" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
printf '%s\0' "$@" >>"$TEST_NOCTALIA_LOG"
if [[ "${TEST_NOCTALIA_FAIL:-0}" == 1 && "${1:-}" == msg && ( "${2:-}" == plugin || "${2:-}" == panel-open || "${2:-}" == panel-toggle ) ]]; then
	exit 1
fi
EOF

chmod +x "$test_root/bin/"*
ln -s "$share" "$test_root/bin/local-share"

reset_logs() {
	: >"$test_root/systemd.log"
	: >"$test_root/localsend.log"
	: >"$test_root/noctalia.log"
}

run_share() {
	env PATH="$test_root/bin:$PATH" \
		XDG_RUNTIME_DIR="$test_root/rt" \
		TEST_SYSTEMD_LOG="$test_root/systemd.log" \
		TEST_LOCALSEND_LOG="$test_root/localsend.log" \
		TEST_NOCTALIA_LOG="$test_root/noctalia.log" \
		"$@"
}

make_socket() {
	python3 -c 'import os, socket, sys; p = sys.argv[1]; os.path.exists(p) and os.unlink(p); s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.bind(p); s.close()' "$1"
}

sock_path="$test_root/rt/0rgl-localsend-plus.sock"
file_one="$test_root/files/example file.txt"
file_two="$test_root/files/second.txt"
printf '%s\n' demo >"$file_one"
printf '%s\n' second >"$file_two"
img_src="$test_root/files/sample.png"
printf '\211PNG\r\n\032\nDEMO' >"$img_src"
text_dash="$test_root/files/dash.txt"
# shellcheck disable=SC2016
printf '%s' '-leading-dash ${HOME} $$ payload' >"$text_dash"
text_large="$test_root/files/large.txt"
python3 -c 'import sys; open(sys.argv[1], "wb").write(b"a" * 17000)' "$text_large"
text_plain="$test_root/files/plain.txt"
printf '%s' 'hello from clipboard' >"$text_plain"

# 1. Password-manager secrets are blocked on both auto and clipboard modes.
for mode in auto clipboard; do
	reset_logs
	if TEST_CLIP_TYPES=$'text/plain\nx-kde-passwordManagerHint\n' \
		TEST_CLIP_TEXT_FILE="$text_plain" \
		run_share "$share" "$mode" 2>/dev/null; then
		printf 'FAIL: %s permitió enviar secreto marcado.\n' "$mode" >&2
		exit 1
	fi
	[[ ! -s "$test_root/systemd.log" ]]
	mapfile -d '' -t noctalia_args <"$test_root/noctalia.log"
	[[ "${noctalia_args[0]} ${noctalia_args[1]}" == 'msg notification-show' ]]
done

expected_systemd_prefix='--user --quiet --collect --expand-environment=no --description=LocalSend share -p StandardOutput=null -p StandardError=null -- localsend'

# 2. text/uri-list (percent-encoded space + file://localhost) on fallback GUI backend.
uri_one=$(python3 -c 'import urllib.parse, sys; print("file://" + urllib.parse.quote(sys.argv[1]))' "$file_one")
uri_two=$(python3 -c 'import urllib.parse, sys; print("file://localhost" + urllib.parse.quote(sys.argv[1]))' "$file_two")
reset_logs
TEST_CLIP_TYPES=$'text/uri-list\ntext/plain\n' \
	TEST_CLIP_URI_LIST=$(printf '# comment\r\n%s\r\n%s\r\n' "$uri_one" "$uri_two") \
	TEST_CLIP_TEXT_FILE="$text_plain" \
	run_share "$share" auto
mapfile -d '' -t systemd_args <"$test_root/systemd.log"
[[ "${systemd_args[*]}" == "$expected_systemd_prefix $file_one $file_two" ]]
[[ "${systemd_args[*]}" != *'--headless'* ]]

# 3. text/uri-list routes via localsend-plus IPC when socket exists.
make_socket "$sock_path"
reset_logs
TEST_CLIP_TYPES=$'text/uri-list\n' \
	TEST_CLIP_URI_LIST=$(printf '%s\n%s\n' "$uri_one" "$uri_two") \
	run_share "$share" auto
mapfile -d '' -t noctalia_args <"$test_root/noctalia.log"
expected_payload=$(printf '%s\n%s\n%s' 2 "$file_one" "$file_two")
[[ "${noctalia_args[0]}" == msg && "${noctalia_args[1]}" == plugin ]]
[[ "${noctalia_args[2]}" == '0rgl/localsend-plus:service' ]]
[[ "${noctalia_args[3]}" == all && "${noctalia_args[4]}" == send ]]
[[ "${noctalia_args[5]}" == "$expected_payload" ]]
[[ ! -s "$test_root/systemd.log" ]]

# 4. http://-only text/uri-list falls through to text handling.
reset_logs
TEST_CLIP_TYPES=$'text/uri-list\ntext/plain\n' \
	TEST_CLIP_URI_LIST='https://example.com/demo' \
	TEST_CLIP_TEXT_FILE="$text_plain" \
	run_share "$share" auto
mapfile -d '' -t noctalia_args <"$test_root/noctalia.log"
[[ "${noctalia_args[*]}" == 'msg panel-open 0rgl/localsend-plus:panel' ]]

# 5. image/png stages a 0600 file, prunes stale files (>30m), and keeps staged copy after exit.
mkdir -p "$test_root/rt/local-share"
stale_file="$test_root/rt/local-share/clipboard-old.png"
printf '%s' old >"$stale_file"
touch -d '45 minutes ago' "$stale_file"
reset_logs
TEST_CLIP_TYPES=$'image/png\n' \
	TEST_CLIP_IMAGE_FILE="$img_src" \
	run_share "$share" auto
[[ ! -e "$stale_file" ]]
mapfile -d '' -t noctalia_args <"$test_root/noctalia.log"
staged_img=${noctalia_args[5]#*$'\n'}
[[ -f "$staged_img" && "$staged_img" == "$test_root/rt/local-share/"*.png ]]
[[ "$(stat -c '%a' "$staged_img")" == 600 ]]
cmp -s "$img_src" "$staged_img"

# 6. Fallback image/png when socket is absent.
rm -f -- "$sock_path"
reset_logs
TEST_CLIP_TYPES=$'image/png\n' \
	TEST_CLIP_IMAGE_FILE="$img_src" \
	run_share "$share" auto
mapfile -d '' -t systemd_args <"$test_root/systemd.log"
staged_img_gui=${systemd_args[-1]}
[[ -f "$staged_img_gui" && "$staged_img_gui" == *.png ]]
[[ "${systemd_args[*]}" == "$expected_systemd_prefix $staged_img_gui" ]]

# 7. Fallback text <= 16 KiB passes --text with systemd-run env expansion disabled, and > 16 KiB stages .txt.
reset_logs
TEST_CLIP_TYPES=$'text/plain;charset=utf-8\n' \
	TEST_CLIP_TEXT_FILE="$text_dash" \
	run_share "$share" clipboard
mapfile -d '' -t systemd_args <"$test_root/systemd.log"
[[ "${systemd_args[*]}" == "$expected_systemd_prefix --text -leading-dash \${HOME} \$\$ payload" ]]
[[ "${systemd_args[-2]}" == '--text' ]]
# shellcheck disable=SC2016
[[ "${systemd_args[-1]}" == '-leading-dash ${HOME} $$ payload' ]]

reset_logs
TEST_CLIP_TYPES=$'text/plain\n' \
	TEST_CLIP_TEXT_FILE="$text_large" \
	run_share "$share" clipboard
mapfile -d '' -t systemd_args <"$test_root/systemd.log"
staged_txt=${systemd_args[-1]}
[[ -f "$staged_txt" && "$staged_txt" == *.txt ]]
[[ "$(stat -c '%a' "$staged_txt")" == 600 ]]
cmp -s "$text_large" "$staged_txt"

# 8. staged-file copies source image into runtime staging dir and sends the staged copy.
make_socket "$sock_path"
reset_logs
run_share "$share" staged-file "$img_src"
mapfile -d '' -t noctalia_args <"$test_root/noctalia.log"
staged_copy=${noctalia_args[5]#*$'\n'}
[[ "$staged_copy" != "$img_src" ]]
[[ -f "$staged_copy" && "$staged_copy" == "$test_root/rt/local-share/"*.png ]]
[[ "$(stat -c '%a' "$staged_copy")" == 600 ]]
cmp -s "$img_src" "$staged_copy"

# 9. auto falls back to GUI localsend when plugin IPC fails.
reset_logs
TEST_NOCTALIA_FAIL=1 run_share "$share" file "$file_one"
mapfile -d '' -t systemd_args <"$test_root/systemd.log"
[[ "${systemd_args[*]}" == "$expected_systemd_prefix $file_one" ]]

# 10. file/folder modes (zenity + direct path) and panel mode.
rm -f -- "$sock_path"
reset_logs
TEST_PICKED_PATH="$file_one" run_share "$share" file
mapfile -d '' -t systemd_args <"$test_root/systemd.log"
[[ "${systemd_args[*]}" == "$expected_systemd_prefix $file_one" ]]

reset_logs
run_share "$share" folder "$test_root/files"
mapfile -d '' -t systemd_args <"$test_root/systemd.log"
[[ "${systemd_args[*]}" == "$expected_systemd_prefix $test_root/files" ]]

reset_logs
run_share "$share" panel
mapfile -d '' -t systemd_args <"$test_root/systemd.log"
[[ "${systemd_args[*]}" == "$expected_systemd_prefix" ]]

make_socket "$sock_path"
reset_logs
run_share "$share" panel
mapfile -d '' -t noctalia_args <"$test_root/noctalia.log"
[[ "${noctalia_args[*]}" == 'msg panel-toggle 0rgl/localsend-plus:panel' ]]

# 11. /share launcher entries, Dolphin menu contract, and Windows helper static checks.
entries=$(PATH="$test_root/bin:$PATH" "$launcher" list share)
expected_entries=$'Clipboard\tSend copied text, image, or files\nFiles\tChoose one or more files\nFolder\tChoose a folder\nLocalSend panel\tOpen LocalSend devices and transfers'
[[ "$entries" == "$expected_entries" ]]

reset_logs
selection=$(grep '^Files'$'\t' <<<"$entries")
TEST_PICKED_PATH="$file_one" run_share "$launcher" run share "$selection"
mapfile -d '' -t noctalia_args <"$test_root/noctalia.log"
[[ "${noctalia_args[5]}" == $'1\n'"$file_one" ]]

reset_logs
panel_sel=$(grep '^LocalSend panel'$'\t' <<<"$entries")
run_share "$launcher" run share "$panel_sel"
mapfile -d '' -t noctalia_args <"$test_root/noctalia.log"
[[ "${noctalia_args[*]}" == 'msg panel-toggle 0rgl/localsend-plus:panel' ]]

python3 - "$repo_root" <<'PY'
from pathlib import Path
import re
import sys
import tomllib

root = Path(sys.argv[1])
with (root / "home/dot_config/noctalia/config.toml").open("rb") as source:
    entry = tomllib.load(source)["shell"]["launcher"]["dmenu"]["entry"]["share"]
assert entry["prefix"] == "share"
assert entry["label"] == "Share"
assert entry["glyph"] == "share-2"
assert entry["exec"] == "desktop-launcher run share {selection}"

service = root / "home/dot_local/share/kio/servicemenus/executable_localsend.desktop"
assert service.stat().st_mode & 0o111
text = service.read_text(encoding="utf-8")
assert "MimeType=all/allfiles;inode/directory;" in text
assert "Exec=local-share file %F" in text

win_dir = root / "scripts/windows"
ps1 = (win_dir / "local-share.ps1").read_text(encoding="utf-8")
ahk = (win_dir / "local-share.ahk").read_text(encoding="utf-8")
installer = (win_dir / "install-local-share.ps1").read_text(encoding="utf-8")

for hint in (
    "ExcludeClipboardContentFromMonitorProcessing",
    "Clipboard Viewer Ignore",
    "CanIncludeInClipboardHistory",
):
    assert hint in ps1, f"missing Windows secret marker check: {hint}"
assert "Quote-Win32Arg" in ps1
assert "Test-LocalSendSupportsTextArg" in ps1
assert "1.18.0" in ps1
assert "#Requires AutoHotkey v2.0" in ahk
assert "local-share.ps1" in ahk
assert "LocalSend Share.lnk" in installer
assert "winget upgrade --id LocalSend.LocalSend --exact" in installer
for name, content in (
    ("local-share.ps1", ps1),
    ("local-share.ahk", ahk),
    ("install-local-share.ps1", installer),
):
    assert not re.search(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", content), f"unexpected static IPv4 in {name}"
PY

printf '%s\n' 'PASS: local-share inteligente (localsend-plus y GUI), /share, Dolphin y scripts Windows'
