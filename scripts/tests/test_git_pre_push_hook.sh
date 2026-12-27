#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)"
hook_src="$repo_root/home/dot_config/git/hooks"
tmp="$(mktemp -d)"
trap 'rm -rf -- "$tmp"' EXIT

hooks_dir="$tmp/hooks"
mkdir -p "$hooks_dir"
for src in "$hook_src"/executable_*; do
	name="$(basename -- "$src")"
	name="${name#executable_}"
	cp -- "$src" "$hooks_dir/$name"
	chmod +x "$hooks_dir/$name"
done

export GIT_CONFIG_NOSYSTEM=1
export HOME="$tmp/home"
mkdir -p "$HOME"
git config --global user.name "Test User"
git config --global user.email "test@example.com"
git config --global core.hooksPath "$hooks_dir"

remote="$tmp/remote.git"
git init --bare -q -b main "$remote"

work="$tmp/repo"
git init -q -b main "$work"
git -C "$work" remote add origin "file://$remote"
echo "init" >"$work/README.md"
git -C "$work" add README.md
git -C "$work" commit -q --no-gpg-sign -m "chore: init"

# Direct push to main, master and development must be blocked.
if git -C "$work" push origin main >/dev/null 2>&1; then
	echo "FAIL: push to main should be blocked" >&2
	exit 1
fi

# Seed bare remote with main using explicit override.
DOTFILES_ALLOW_PROTECTED_PUSH=1 git -C "$work" push -q origin main

for branch in master development; do
	git -C "$work" checkout -q -b "$branch"
	echo "$branch" >>"$work/README.md"
	git -C "$work" commit -q --no-gpg-sign -am "chore: $branch"
	if git -C "$work" push origin "$branch" >/dev/null 2>&1; then
		echo "FAIL: push to $branch should be blocked" >&2
		exit 1
	fi
done

# Feature branch normal push and --force-with-lease must succeed.
git -C "$work" checkout -q -b feat/test main
echo "feat" >>"$work/README.md"
git -C "$work" commit -q --no-gpg-sign -am "feat: test"
git -C "$work" push -q origin feat/test

git -C "$work" commit -q --no-gpg-sign --amend -m "feat: test amended"
git -C "$work" push -q --force-with-lease origin feat/test

# Tag push must be blocked.
git -C "$work" tag v1.0.0
if git -C "$work" push origin v1.0.0 >/dev/null 2>&1; then
	echo "FAIL: tag push should be blocked" >&2
	exit 1
fi

# Deleting a remote branch must be blocked.
if git -C "$work" push origin :feat/test >/dev/null 2>&1; then
	echo "FAIL: remote branch delete should be blocked" >&2
	exit 1
fi

# Multiple refs in one push must be blocked (both refs must have pending updates so Git sends both to pre-push).
git -C "$work" checkout -q feat/test
echo "feat2" >>"$work/README.md"
git -C "$work" commit -q --no-gpg-sign -am "feat: test2"
git -C "$work" checkout -q -b feat/other main
echo "other" >>"$work/README.md"
git -C "$work" commit -q --no-gpg-sign -am "feat: other"
if git -C "$work" push origin feat/test feat/other >/dev/null 2>&1; then
	echo "FAIL: multi-ref push should be blocked" >&2
	exit 1
fi

# Chaining local .git/hooks/pre-push and pre-commit from a linked worktree must work.
marker="$tmp/hook-markers"
: >"$marker"
cat >"$work/.git/hooks/pre-push" <<EOF
#!/usr/bin/env bash
echo "local-pre-push:\$*" >>"$marker"
cat >/dev/null
EOF
chmod +x "$work/.git/hooks/pre-push"
cat >"$work/.git/hooks/pre-commit" <<EOF
#!/usr/bin/env bash
echo "local-pre-commit" >>"$marker"
EOF
chmod +x "$work/.git/hooks/pre-commit"

wt="$tmp/wt"
git -C "$work" worktree add -q -b feat/wt "$wt" main
echo "wt" >>"$wt/README.md"
git -C "$wt" add README.md
git -C "$wt" commit -q --no-gpg-sign -m "feat: wt"
git -C "$wt" push -q origin feat/wt

grep -q '^local-pre-commit$' "$marker" || { echo "FAIL: local pre-commit not chained" >&2; exit 1; }
grep -q '^local-pre-push:origin ' "$marker" || { echo "FAIL: local pre-push not chained" >&2; exit 1; }

# A failing local pre-push hook must fail the push.
cat >"$work/.git/hooks/pre-push" <<'EOF'
#!/usr/bin/env bash
exit 1
EOF
chmod +x "$work/.git/hooks/pre-push"
echo "wt2" >>"$wt/README.md"
git -C "$wt" commit -q --no-gpg-sign -am "feat: wt2"
if git -C "$wt" push origin feat/wt >/dev/null 2>&1; then
	echo "FAIL: failing local pre-push should block push" >&2
	exit 1
fi

# Empty stdin must forward 0 bytes to the local pre-push hook.
empty_bytes="$tmp/empty-bytes"
cat >"$work/.git/hooks/pre-push" <<EOF
#!/usr/bin/env bash
wc -c >"$empty_bytes"
EOF
chmod +x "$work/.git/hooks/pre-push"
(cd "$wt" && "$hooks_dir/pre-push" origin "file://$remote" </dev/null)
[[ "$(tr -d '[:space:]' <"$empty_bytes")" == "0" ]] || {
	echo "FAIL: expected 0 bytes forwarded on empty stdin" >&2
	exit 1
}

# Local hook that exits 0 without reading stdin must not fail under pipefail.
cat >"$work/.git/hooks/pre-push" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF
chmod +x "$work/.git/hooks/pre-push"
(cd "$wt" && printf 'refs/heads/feat/wt %s refs/heads/feat/wt %s\n' \
	"1111111111111111111111111111111111111111" "0000000000000000000000000000000000000000" \
	| "$hooks_dir/pre-push" origin "file://$remote")

echo "OK: git global pre-push hook and local chaining verified"
