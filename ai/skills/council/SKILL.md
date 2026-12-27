---
name: council
description: Run parallel read-only reviews across distinct models or providers until consensus. Use when the user asks for council or multi-model review.
---

# Council

Before starting a round, address known issues and run the relevant checks.

## Reviewers

Run up to three read-only reviewers in parallel across distinct enabled
providers (or whichever models the user names), using the flagship defaults and
delegation contract from `engineering-flow/references/cross-provider.md`
(Claude Opus `medium`, Antigravity standalone Neon `high`, Codex flagship only
when advertised with a reasoning model rather than `gpt-6-luna` alone). If
Codex reports `omittedModels > 0`, run one targeted `orchestrator_capabilities`
lookup with `search: "gpt-6"` before omitting it.

- **In T3 Code:** call `orchestrator_capabilities` once per thread, then launch
  each reviewer via `delegate_task` with `role: "review"`, `mode: "async"`, and
  explicit `interactionMode: "default"`. When only two flagship providers are
  enabled, run a two-provider council and note why the third was omitted—never
  silently downgrade to a lightweight model or fake a third provider.
- **Outside T3 Code:** use the available read-only reviewer subagents; report
  if fewer than three distinct providers are available.

For `council N`, ask each reviewer for a score out of 10. Ask reviewers to flag
low-value or redundant tests and not to penalize narrow fixes or UI polish
when direct proof is provided.

## Reviewer brief

Give every reviewer:

- Review only: do not edit, commit, push, comment on PRs, start subagents, or
  add AI attribution lines.
- Repo path, base commit or diff (`git diff --stat` plus key hunks or full
  diff), intent, out-of-scope boundaries, and check results (noting missing
  or pre-failing checks).
- Find real bugs, broken callers, security boundaries, or mismatches with
  intent; skip style unless it hides a bug.
- Reply format:
  - `VERDICT: APPROVE` or `CHANGES` (plus `<score>/10` when requested)
  - `S1 [blocker|should|nit] <file>:<line> <issue>. Fix: <smallest change>`

## Running rounds

- Verify each finding against the actual code as results arrive, but do not
  edit files until every reviewer in the round finishes.
- Fix real bugs with the smallest change, re-run affected checks, and run a
  fresh round only when a blocker/`should` remains open or behavior code
  changed.
- Cap at 3 rounds (5 for security, auth, data loss, or concurrency).
- Fight scope creep: never add tests or helpers just to chase nits or higher
  scores. If review changes grow the diff meaningfully, stop and check with
  the user.

## Reporting

Report a compact round-by-round table in the thread (`no score` when omitted;
never invent scores). Only edit an open PR description if the user explicitly
authorizes it, and never include AI attribution lines.
