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
- Scan the title, body, and diff for secrets or private details. When using
  `gh pr create` with a multi-line body, pass `--body-file`.

## Authorization gate

Unless already explicitly authorized for this repository, remote and branch,
show repository, remote, branch, and the draft PR title and body, and ask for
confirmation **before** calling `pull_request_create` (it pushes the branch
automatically) or pushing via Git. Never force-push (`--force`/`-f`) or push
tags; `--force-with-lease` on feature branches requires explicit authorization.

## After opening

- Open a real PR (not a draft) unless the user asked for a draft.
- In T3 Code, prefer `pull_request_create` (which pushes and links in one call);
  outside T3 Code, use `gh pr create` (with `--body-file` for multi-line bodies)
  and call `link_pull_request` when running inside T3 without
  `pull_request_create`.
- Chain to `babysit-pr` only if the user asked to monitor the PR.
- Do not post follow-up comments unless needed and authorized, and never add
  AI attribution lines.
