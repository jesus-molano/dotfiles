#!/usr/bin/env bash
set -euo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
readonly helper=${1:-"$repo_root/hypr-common/.local/bin/bar-style-switch"}
readonly presets_json="$repo_root/noctalia/.config/noctalia/bar-styles/presets.json"
test_root=$(mktemp -d)
trap 'rm -rf -- "$test_root"' EXIT

mkdir -p "$test_root/bin" "$test_root/state" "$test_root/store"

cat >"$test_root/bin/noctalia" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
store=$TEST_STORE
mkdir -p "$store"
key_file() {
	printf '%s/%s\n' "$store" "${1//./__}"
}
case "$1 $2" in
'msg config-get')
	file=$(key_file "$3")
	if [[ -r $file ]]; then
		cat "$file"
	else
		printf '%s\n' '0'
	fi
	;;
'msg config-set')
	printf 'set:%s=%s\n' "$3" "$4" >>"$TEST_LOG"
	if [[ -n ${TEST_FAIL_KEY:-} && $3 == "$TEST_FAIL_KEY" ]]; then
		exit 1
	fi
	printf '%s\n' "$4" >"$(key_file "$3")"
	;;
*)
	printf 'Noctalia inesperado: %s\n' "$*" >&2
	exit 2
	;;
esac
EOF

cat >"$test_root/bin/hyprctl" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
printf 'hyprctl:%s\n' "$*" >>"$TEST_LOG"
EOF

chmod +x "$test_root/bin/noctalia" "$test_root/bin/hyprctl"

run() {
	PATH="$test_root/bin:$PATH" HOME="$test_root" XDG_STATE_HOME="$test_root/state" \
		BAR_STYLE_PRESETS="$presets_json" BAR_STYLE_LOCK_TIMEOUT="${TEST_LOCK_TIMEOUT:-0.1}" \
		BAR_STYLE_HYPRCTL="$test_root/bin/hyprctl" \
		TEST_STORE="$test_root/store" TEST_LOG="$test_root/log" \
		"$helper" "$@"
}

# Seed initial values so rollback can verify restoration.
: >"$test_root/log"
[[ $(run current) == concave ]]
list_out=$(run list)
grep -q $'^concave\tAlcove Concave\t' <<<"$list_out"
grep -q $'^islands\tMeridian Islands\t' <<<"$list_out"
grep -q $'^hairline\tLinear Hairline\t' <<<"$list_out"
grep -q $'^instrument\tField Instrument\t' <<<"$list_out"

[[ $(run apply concave) == concave ]]
[[ $(<"$test_root/state/dotfiles/bar-style/current") == concave ]]
grep -q 'hyprctl:--batch keyword decoration:rounding 10' "$test_root/log"

[[ $(run next) == islands ]]
[[ $(<"$test_root/state/dotfiles/bar-style/current") == islands ]]
[[ $(<"$test_root/store/bar__default__background_opacity") == '0.0' ]]
[[ $(<"$test_root/store/bar__default__margin_edge") == '8' ]]

[[ $(run next) == hairline ]]
[[ $(<"$test_root/store/bar__default__capsule") == 'false' ]]
[[ $(<"$test_root/store/bar__default__thickness") == '28' ]]

[[ $(run next) == instrument ]]
[[ $(<"$test_root/store/shell__font_family") == '"JetBrainsMono Nerd Font"' ]]
[[ $(<"$test_root/store/bar__default__radius") == '4' ]]

[[ $(run next) == concave ]]
[[ $(run previous) == instrument ]]
[[ $(run apply concave) == concave ]]

# Dry run must not mutate state or invoke noctalia.
: >"$test_root/log"
dry_out=$(run --dry-run apply islands)
[[ $dry_out == *'noctalia msg config-set bar.default.margin_edge 8'* ]]
[[ $dry_out == *'hyprctl --batch'* ]]
[[ $dry_out == *'state islands'* ]]
[[ $(<"$test_root/state/dotfiles/bar-style/current") == concave ]]
[[ ! -s "$test_root/log" ]]

# Mid-apply failure rolls back already-changed keys (including float & quoted string) and keeps previous style ID.
printf '%s\n' "'Inter'" >"$test_root/store/shell__font_family"
if TEST_FAIL_KEY=shell.corner_radius_scale run apply instrument >/dev/null 2>&1; then
	printf '%s\n' 'FAIL: ignoró el fallo de config-set en medio del preset.' >&2
	exit 1
fi
[[ $(<"$test_root/state/dotfiles/bar-style/current") == concave ]]
[[ $(<"$test_root/store/bar__default__margin_edge") == '0' ]]
[[ $(<"$test_root/store/bar__default__background_opacity") == '0.92' ]]
[[ $(<"$test_root/store/shell__font_family") == "'Inter'" ]]

if run apply '../islands' >/dev/null 2>&1; then
	printf '%s\n' 'FAIL: aceptó un ID con ruta.' >&2
	exit 1
fi
if run apply unknown >/dev/null 2>&1; then
	printf '%s\n' 'FAIL: aceptó un ID desconocido.' >&2
	exit 1
fi

# Lock contention (including es_ES.UTF-8 decimal locale safety).
exec 8>"$test_root/state/dotfiles/bar-style/lock"
flock 8
if run apply islands >/dev/null 2>&1; then
	printf '%s\n' 'FAIL: no respetó el bloqueo de bar-style-switch.' >&2
	exit 1
fi
if grep -qiE '^es_ES\.utf-?8$' < <(locale -a 2>/dev/null); then
	if LC_ALL='' LC_NUMERIC=es_ES.UTF-8 run apply islands >/dev/null 2>"$test_root/locale-busy.err"; then
		printf '%s\n' 'FAIL: no respetó el bloqueo con LC_NUMERIC=es_ES.UTF-8.' >&2
		exit 1
	fi
	if grep -q 'invalid timeout' "$test_root/locale-busy.err"; then
		printf '%s\n' 'FAIL: flock depende de LC_NUMERIC.' >&2
		exit 1
	fi
fi
flock -u 8

# Validate presets.json schema and verify every Noctalia key exists in v5.8+ schema.
exported_toml=''
if command -v noctalia >/dev/null 2>&1; then
	exported_toml=$(noctalia config export full --credentials omit 2>/dev/null || true)
fi
python3 - "$presets_json" "$exported_toml" <<'PY'
import json
import sys
import tomllib
from pathlib import Path

data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
order = data["order"]
presets = data["presets"]
assert len(order) >= 4
assert set(order) == set(presets)

schema = None
if sys.argv[2].strip():
    raw_lines = [line for line in sys.argv[2].splitlines() if not line.startswith("00:") and "[INF]" not in line]
    schema = tomllib.loads("\n".join(raw_lines))

def has_path(doc, dotted):
    cur = doc
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return False
        cur = cur[part]
    return True

for pid in order:
    preset = presets[pid]
    assert isinstance(preset["label"], str) and preset["label"]
    assert isinstance(preset["description"], str) and preset["description"]
    noctalia_cfg = preset["noctalia"]
    assert noctalia_cfg
    for key, value in noctalia_cfg.items():
        assert isinstance(value, (str, bool, int, float)), f"{pid}.{key}: tipo no soportado"
        if schema is not None:
            assert has_path(schema, key), f"{pid}: clave ausente en esquema Noctalia: {key}"
PY

printf '%s\n' 'PASS: bar-style-switch, presets, rollback, bloqueo y esquema Noctalia'