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

# 1. SSH failure falls back to HTTPS, clones, installs 9 binaries, records SHA.
TEST_SSH_URL="file://$tmp_root/missing.git" run_sync >/dev/null 2>&1
head1="$(git -C "$suite" rev-parse HEAD)"
[[ "$(tr -d '[:space:]' <"$state/blood-suite.sha")" == "$head1" ]]
[[ -x "$bindir/hyper-wheel" && -x "$bindir/cachy-cockpit" && -x "$bindir/blood-type" ]]
[[ "$(wc -l <"$build_log")" -eq 1 ]]

# 2. Second run with unchanged HEAD and binaries skips rebuild.
run_sync >/dev/null
[[ "$(wc -l <"$build_log")" -eq 1 ]]
[[ "$(run_sync --check)" == *"up to date"* ]]

# 3. New commit on remote triggers pull and rebuild.
printf '# update\n' >>"$seed/README.md"
git -C "$seed" add README.md
git -C "$seed" commit -m "docs: update readme" >/dev/null
git -C "$seed" push origin main >/dev/null 2>&1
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

printf '%s\n' 'PASS: blood-suite-sync handles fallback clone, skip-rebuild, update pull, and dirty safety'
