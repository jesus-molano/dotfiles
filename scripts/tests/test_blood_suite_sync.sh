#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)"
sync_bin="$repo_root/home/dot_local/bin/executable_blood-suite-sync"

tmp_root="$(mktemp -d)"
trap 'rm -rf -- "$tmp_root"' EXIT

bare="$tmp_root/remote.git"
seed="$tmp_root/seed"
suite="$tmp_root/blood-suite"
bindir="$tmp_root/bin"
state="$tmp_root/state"
fake_tools="$tmp_root/tools"
build_log="$tmp_root/builds.log"
mkdir -p -- "$bindir" "$state" "$fake_tools"

cat >"$fake_tools/blood" <<'EOF'
#!/usr/bin/env bash
printf 'blood 0.0.28\n'
EOF
chmod +x "$fake_tools/blood"

git init --bare -b main "$bare" >/dev/null 2>&1
git clone "$bare" "$seed" >/dev/null 2>&1
git -C "$seed" config user.name "Test"
git -C "$seed" config user.email "test@example.com"
git -C "$seed" config core.hooksPath /dev/null
mkdir -p -- "$seed/scripts"
cat >"$seed/scripts/install.sh" <<EOF
#!/usr/bin/env bash
set -euo pipefail
target="\${BINDIR:-\$HOME/.local/bin}"
mkdir -p -- "\$target"
printf 'build %s\n' "\$(git -C "\$(dirname -- "\${BASH_SOURCE[0]}")/.." rev-parse --short HEAD)" >>"$build_log"
for app in agent-hub dotf-studio cachy-cockpit keybind-hud context-deck blood-type clip-vault desk-pad hyper-wheel; do
	printf '#!/usr/bin/env bash\nexit 0\n' >"\$target/\$app"
	chmod +x "\$target/\$app"
done
EOF
chmod +x "$seed/scripts/install.sh"
git -C "$seed" add scripts/install.sh
git -C "$seed" commit -m "chore: initial stub" >/dev/null
git -C "$seed" push -u origin main >/dev/null 2>&1

run_sync() {
	env PATH="$fake_tools:$PATH" \
		BLOOD_SUITE_DIR="$suite" \
		BLOOD_SUITE_SSH_URL="${TEST_SSH_URL:-file://$bare}" \
		BLOOD_SUITE_HTTPS_URL="file://$bare" \
		BLOOD_SUITE_BINDIR="$bindir" \
		BLOOD_SUITE_STATE_DIR="$state" \
		"$sync_bin" "$@"
}

expect_not_current() {
	check_output="$(run_sync --check 2>&1)"
	if [[ "$check_output" != *"$1"* || "$check_output" == *"up to date"* ]]; then
		printf 'FAIL: expected "%s" without "up to date", got: %s\n' "$1" "$check_output" >&2
		return 1
	fi
}

# 1. SSH failure falls back to HTTPS, clones, installs 9 binaries, records SHA.
TEST_SSH_URL="file://$tmp_root/missing.git" run_sync >/dev/null 2>&1
head1="$(git -C "$suite" rev-parse HEAD)"
[[ "$(tr -d '[:space:]' <"$state/blood-suite.sha")" == "$head1" ]]
[[ -x "$bindir/hyper-wheel" && -x "$bindir/cachy-cockpit" && -x "$bindir/blood-type" ]]
[[ "$(wc -l <"$build_log")" -eq 1 ]]

# 2. Second run with unchanged HEAD and binaries skips rebuild.
run_sync >/dev/null
[[ "$(wc -l <"$build_log")" -eq 1 ]]
[[ "$(run_sync --check)" == "blood-suite is up to date (${head1:0:7})"* ]]

# A missing binary needs a rebuild even when every commit matches.
mv -- "$bindir/desk-pad" "$tmp_root/desk-pad"
expect_not_current "rebuild needed"
mv -- "$tmp_root/desk-pad" "$bindir/desk-pad"

# An unreachable remote is reported as unchecked, without hiding a pending rebuild.
git -C "$suite" remote set-url origin "file://$tmp_root/missing.git"
expect_not_current "could not be checked"
mv -- "$bindir/desk-pad" "$tmp_root/desk-pad"
expect_not_current "could not be checked"
[[ "$check_output" == *"rebuild needed"* ]]
mv -- "$tmp_root/desk-pad" "$bindir/desk-pad"

# A remote that never answers is cut off by the time limit.
cat >"$fake_tools/hung-ssh" <<'EOF'
#!/usr/bin/env bash
sleep 30
EOF
chmod +x "$fake_tools/hung-ssh"
git -C "$suite" remote set-url origin "ssh://git@example.invalid/blood-suite.git"
SECONDS=0
GIT_SSH_COMMAND="$fake_tools/hung-ssh" BLOOD_SUITE_CHECK_TIMEOUT=1 expect_not_current "could not be checked"
((SECONDS < 15))
git -C "$suite" remote set-url origin "file://$bare"

# 3. New commit on remote is reported by --check, then triggers pull and rebuild.
printf '# update\n' >>"$seed/README.md"
git -C "$seed" add README.md
git -C "$seed" commit -m "docs: update readme" >/dev/null
git -C "$seed" push origin main >/dev/null 2>&1
expect_not_current "update pending"
[[ "$(git -C "$suite" rev-parse HEAD)" == "$head1" ]]
[[ "$(wc -l <"$build_log")" -eq 1 ]]
run_sync >/dev/null
head2="$(git -C "$suite" rev-parse HEAD)"
[[ "$head2" != "$head1" ]]
[[ "$(tr -d '[:space:]' <"$state/blood-suite.sha")" == "$head2" ]]
[[ "$(wc -l <"$build_log")" -eq 2 ]]

# 4. Dirty checkout is preserved without clobbering.
printf 'local edit\n' >"$suite/README.md"
printf '# second\n' >>"$seed/README.md"
git -C "$seed" add README.md
git -C "$seed" commit -m "docs: second update" >/dev/null
git -C "$seed" push origin main >/dev/null 2>&1
run_sync >/dev/null
[[ "$(cat "$suite/README.md")" == "local edit" ]]
[[ "$(git -C "$suite" rev-parse HEAD)" == "$head2" ]]
[[ "$(wc -l <"$build_log")" -eq 2 ]]

# 5. Local commits missing from the remote are not reported as a pending update.
git -C "$suite" checkout -q -- .
git -C "$suite" pull --ff-only >/dev/null 2>&1
git -C "$suite" -c user.name="Test" -c user.email="test@example.com" -c core.hooksPath=/dev/null \
	commit -q --allow-empty -m "chore: local only"
expect_not_current "local commits"
[[ "$check_output" != *"update pending"* ]]

printf '%s\n' 'PASS: blood-suite-sync handles fallback clone, skip-rebuild, remote-aware check, update pull, and dirty safety'
