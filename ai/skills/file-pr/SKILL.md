---
name: file-pr
description: Prepare and open a concise pull request focused on problem, fix and verification. Use when the user asks to file, open or create a PR.
---

# File PR

Before filing, check whether a PR for this branch already exists and inspect
the complete diff against `origin/<default-branch>` (never assuming `main` if
Git says otherwise).

## Title and description

- Follow repository conventions and global rules: write a human-readable
  title describing the problem or outcome, **without** `fix:`/`feat:`
  Conventional Commits prefixes. If a tracker key exists on the branch, start
  the title with it (`PROJ-123 Keep the dialog circle round`).
- Lead the description with the problem and concise solution, not a
  file-by-file inventory.
- Add a short **Verification** section listing the real commands run and their
  results (`Tests kept: none` is fine when no permanent test cleared the bar).
- Do not add `Co-authored-by`, session links, or AI attribution lines.
- Scan the title, body, and diff for secrets or private details. If the body
  mentions dotenv files, credential stores, or push commands, write it to a
  file and pass `--body-file` to `gh pr create` so `ai-guard.py` accepts it.

## Authorization gate

Unless already explicitly authorized for this exact destination and commit,
show repository, remote, branch, exact commit OID, and the draft PR title and
body, and ask for confirmation before pushing or opening the PR. Never
force-push or push tags.

## After opening

- Open a real PR (not a draft) unless the user asked for a draft.
- Link the PR in T3 Code via `link_pull_request` (when `pull_request_create`
  is not used).
- Chain to `babysit-pr` only if the user asked to monitor the PR.
- Do not post follow-up comments unless needed and authorized, and never add
  AI attribution lines.
