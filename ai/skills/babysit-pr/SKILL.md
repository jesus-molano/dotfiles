---
name: babysit-pr
description: Monitor a pull request through CI and review bots, verifying findings before fixing. Use when the user asks to watch or babysit a PR.
---

# Babysit PR

## Waiting

Never run `sleep`, manual polling loops, or `gh --watch`.

- **In T3 Code:** inspect state with `pull_request_read`, `ci_logs` and
  `ci_rerun` first, handle current checks and comments, then call
  `watch_pull_request` and end your turn. Always call `unwatch_pull_request`
  before handing off, blocking, or asking the user a question. If a wake
  needs no action, end the turn silently.
- **Outside T3 Code:** inspect live state on demand with `gh pr view` and
  `gh pr checks` (or REST endpoints via `gh api` when GraphQL rate limits
  are low). Do not loop.

## Reviews and CI

- Act only on checks and comments newer than the latest push.
- Verify every bot or reviewer finding against the code before editing.
  Separate real bugs from CI flakes and advisory comments.
- Keep fixes minimal: prove each fix, keep a permanent test only if it clears
  the repo's testing bar, and stop to ask the user if fixes start growing the
  PR meaningfully.

## Base branch and authorization gates

- Run `git fetch` and compare with the base branch before calling the PR ready
  (`watch_pull_request` alerts on conflicts, not `BEHIND`).
- Never push fixes without explicit user authorization for this repository,
  remote and branch; never use `--force`/`-f` (`--force-with-lease` on feature
  branches requires explicit authorization).
- Never post PR comments or resolve review threads without explicit
  authorization; when authorized, keep comments direct and omit AI
  attribution lines.
- If another PR supersedes this one, unwatch, report the evidence, and ask
  before closing.
- Never merge, enable auto-merge, or enter a merge queue unless explicitly
  requested.
