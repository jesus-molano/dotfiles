---
name: full-stop
description: Take a change from branch to a verified, green, ready-to-merge pull request without ever merging or force-pushing.
disable-model-invocation: true
---

# Full Stop

Complete the task end-to-end until the PR is ready for the user to merge.

## Hard guardrails

- **Never merge**, enable auto-merge, enter a merge queue, push to the default
  branch, or force-push (`--force` or `--force-with-lease`).
- Do not add `Co-authored-by`, session links, or AI attribution lines.
- Ask explicit authorization before pushing, opening a PR, posting comments, or
  converting/marking a PR ready unless already granted for this exact branch
  and commit.

## Steps

1. **Implement:** work on a dedicated feature branch with the smallest
   cohesive change (`engineering-flow`).
2. **Prove:** run fresh, proportionate verification
   (`verification-before-completion`).
3. **Review:** size the read-only review per `engineering-flow` step 7 (or run
   `council` when requested) and resolve real blockers.
4. **Authorize and open:** show repository, remote, branch and draft PR
   title/body; once authorized, open the PR with `file-pr`
   (`pull_request_create` in T3 Code, which pushes and links in one step).
5. **Babysit to ready:** monitor CI and review bots with `babysit-pr`
   (`watch_pull_request` in T3 Code). Verify every finding before editing;
   re-authorize before pushing follow-up fixes.
6. **Stop at the gate:** confirm on live GitHub that the PR is open, up to
   date with the base branch, mergeable, not draft/`WIP:`, auto-merge is off,
   required checks are green, and review feedback is resolved. Call
   `unwatch_pull_request` and report PR link, head SHA, readiness state,
   proof, risks, and explicit confirmation that the PR is open and unmerged.

## WIP on pushback

If the PR is open and the user pushes back while iterating, ask to convert it
to draft and prefix `WIP:` before investigating or editing; mark it ready
again only after fixes are verified and re-authorized.
