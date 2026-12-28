#!/usr/bin/env bash
set -euo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
dotf_bin="$repo_root/home/dot_local/bin/executable_dotf"
function_file="$repo_root/home/dot_config/fish/functions/dotf.fish"
completion_file="$repo_root/home/dot_config/fish/completions/dotf.fish"

bash -n "$dotf_bin"
fish --no-execute "$function_file"
fish --no-execute "$completion_file"
if grep -Eq 'desktop\|workstation|desktop workstation|<profile>|<perfil>|one profile' \
	"$dotf_bin" "$function_file" "$completion_file"; then
	exit 1
fi
grep -Fq 'XDG_CONFIG_HOME' "$dotf_bin"
grep -Fq 'dotfiles/repo' "$dotf_bin"
grep -Fq -- "-a host -d 'Manage private host configuration'" "$completion_file"
grep -Fq -- "-a configure -d 'Configure host choices'" "$completion_file"
grep -Fq -- "-a up -d 'Pull, apply with Chezmoi, sync AI, and check host health'" "$completion_file"
grep -Fq -- "-a plugins -d 'Inspect, accept, or toggle Noctalia plugins'" "$completion_file"
grep -Fq -- "__fish_seen_subcommand_from plugins" "$completion_file"

test_root=$(mktemp -d)
trap 'rm -rf -- "$test_root"' EXIT
mkdir -p -- "$test_root/config/dotfiles" "$test_root/bin"
printf '%s\n' "$repo_root" >"$test_root/config/dotfiles/repo"

cat >"$test_root/bin/just" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*"
EOF
chmod +x "$test_root/bin/just"

output=$(
	env HOME="$test_root/home" XDG_CONFIG_HOME="$test_root/config" \
		PATH="$test_root/bin:$PATH" "$dotf_bin" check
)
[[ "$output" == "--justfile $repo_root/justfile check" ]]

host_output=$(
	env HOME="$test_root/home" XDG_CONFIG_HOME="$test_root/config" \
		XDG_STATE_HOME="$test_root/state" PATH="$test_root/bin:$PATH" \
		"$dotf_bin" host show --safe-defaults
)
python3 -c 'import json,sys; assert "hypr-common" in json.loads(sys.stdin.read())["modules"]' <<<"$host_output"

# Non-interactive invocation prints usage cleanly without hanging on gum.
usage_output=$(
	env HOME="$test_root/home" XDG_CONFIG_HOME="$test_root/config" \
		"$dotf_bin" </dev/null
)
grep -Fq 'Usage: dotf [command]' <<<"$usage_output"
grep -Fq 'up, update' <<<"$usage_output"
grep -Fq 'plugins [subcmd]' <<<"$usage_output"

# Shared TUI helper syntax, non-interactive views, and unique menu keys.
tui_bin="$repo_root/scripts/dotf_tui.py"
python3 -m py_compile "$tui_bin"

diff_out=$(printf 'diff --git a/x b/x\n@@ -1 +1 @@\n-old\n+new\n' | env NO_COLOR=1 python3 "$tui_bin" format-diff)
grep -Fq '+new' <<<"$diff_out"

doc_out=$(printf '✓ ok\n! warning\n' | env NO_COLOR=1 python3 "$tui_bin" format-doctor)
grep -Fq '✓ ok' <<<"$doc_out"

pkg_out=$(env XDG_CONFIG_HOME="$test_root/config" NO_COLOR=1 python3 "$tui_bin" packages-table --repo "$repo_root")
grep -Fq 'gum' <<<"$pkg_out"

dash_out=$(env XDG_CONFIG_HOME="$test_root/config" NO_COLOR=1 python3 "$tui_bin" dashboard --repo "$repo_root" --ai-clients claude,antigravity)
grep -Fq 'dotf' <<<"$dash_out"

python3 - "$dotf_bin" <<'PY'
import re
import sys
from pathlib import Path

text = Path(sys.argv[1]).read_text(encoding="utf-8")
blocks = re.findall(r'\$TUI_CLI"\s+choose\b(.*?)(?:\)"\s*\|\||\n\telif)', text, flags=re.S)
assert len(blocks) == 5, f"Expected 5 choose menus in executable_dotf, got {len(blocks)}"
for block in blocks:
    items = re.findall(r'--item\s+"([^"]+)"', block)
    assert items, f"Menu block has no --item entries: {block!r}"
    keys = []
    for spec in items:
        key = spec.split("|", 1)[0].strip().lower()
        assert len(key) == 1, f"Invalid hotkey {key!r} in {spec!r}"
        keys.append(key)
    assert len(keys) == len(set(keys)), f"Duplicate hotkeys in menu block: {keys}"
PY

printf '%s\n' 'PASS: dotf uses XDG registry, Chezmoi, shared TUI, and profileless commands'
