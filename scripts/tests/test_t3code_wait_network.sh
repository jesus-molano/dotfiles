#!/usr/bin/env bash
set -euo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
readonly dropin="$repo_root/home/dot_config/systemd/user/t3code.service.d/10-wait-network.conf"

if [[ ! -f "$dropin" ]]; then
	printf 'FAIL: falta el drop-in %s\n' "$dropin" >&2
	exit 1
fi

grep -Fqx '[Service]' "$dropin"
grep -Fqx 'ExecStartPre=-/usr/bin/nm-online -q -s -t 15' "$dropin"

if grep -Eq '^[[:space:]]*ExecStart=' "$dropin"; then
	printf '%s\n' 'FAIL: 10-wait-network.conf no debe sobrescribir ExecStart.' >&2
	exit 1
fi

if command -v systemd-analyze >/dev/null 2>&1; then
	test_root=$(mktemp -d)
	trap 'rm -rf -- "$test_root"' EXIT
	mkdir -p "$test_root/t3code.service.d"
	cat >"$test_root/t3code.service" <<'EOF'
[Unit]
Description=T3 Code server

[Service]
Type=simple
ExecStart=/usr/bin/true
EOF
	cp -- "$dropin" "$test_root/t3code.service.d/10-wait-network.conf"
	output=$(systemd-analyze --generators=no verify "$test_root/t3code.service" 2>&1)
	if [[ -n "$output" ]]; then
		printf 'FAIL: systemd-analyze informó advertencias:\n%s\n' "$output" >&2
		exit 1
	fi
fi

printf '%s\n' 'PASS: t3code.service espera al arranque de NetworkManager sin bloquear arranques offline'
