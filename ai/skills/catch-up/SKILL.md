---
name: catch-up
description: Re-evaluate an old branch, PR or thread against main and decide whether to drop or continue it with a brief summary.
---

# Catch Up

Help the user return to an older branch, PR, or thread with minimal cognitive
load.

## 1. Check live state (read-only)

Run `git fetch origin` and compare against the live default branch and GitHub
PR/issue state:

- Was the PR already merged or closed?
- Does the problem still exist on the default branch (not fixed, removed, or
  superseded by newer architecture)?
- Is another PR already further along or merged?
- Is the work still worth the user's attention?

Choose **DROP** only when the evidence is clear. Choose **CONTINUE** when the
work is still needed or borderline.

## 2A. DROP — confirm before closing or cleaning

Present the evidence and ask explicit confirmation before closing any PR or
issue, posting comments, or deleting local work. Never close or touch another
author's PR.

Once confirmed:

- Stop task-started resources strictly by recorded handle (task ID, PID after
  checking its command line, or exact branch name) — never by port or name
  pattern. Leave dirty user edits and shared data untouched.
- In T3 Code, call `unwatch_pull_request` if watching, and call
  `t3_thread_organize` (`settle`) only after every authorized close/cleanup
  succeeds.
- Omit AI attribution lines from any authorized GitHub comment.

## 2B. CONTINUE — analyze drift and summarize

Inspect base-branch changes since divergence for conceptual conflicts (changed
APIs, invariants, or moved paths). Do not rebase blindly, never force-push, and
never touch uncommitted user edits.

Leave the thread unsettled and report a 15-second summary:

- **What this is:** one sentence on the problem and why it still matters.
- **Where it's at:** PR/issue link, current state, drift/conflict status, and
  live CI/review state.
- **What's left:** 1–3 bullets on actual blockers or remaining work.
- **Next step:** one concrete action or single decision, recommendation first.
