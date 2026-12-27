# Cross-provider review (T3 Code)

Single source of truth for cross-provider reviews when `delegate_task` is
available. Check `orchestrator_capabilities` once per thread before the first
delegation.

## Flagship targets

- **Claude (`claudeAgent`):** latest `claude-opus-*` with
  `options: { effort: "medium" }`.
- **Antigravity (`antigravity`):** latest standalone `gemini-<version>-neon`
  (e.g. `gemini-4-neon`, never `gemini-*-orchestrator-*`) with
  `options: { thought_level: "high" }`.
- **Codex (`codex`):** only when a flagship reasoning model (e.g. `gpt-6*-sol`
  or `gpt-6*-astra`, not `gpt-6-luna` alone) is advertised, or when explicitly
  requested.

Routing from the active thread (`medium`/`large` deltas):

- From Antigravity → Claude flagship (`medium`).
- From Claude Code → Antigravity Neon (`high`).
- From Codex → Claude flagship (`medium`), or Antigravity Neon (`high`) if
  Claude is unavailable.

For `large` or high-risk changes, review the **plan** across providers before
editing large surfaces—it catches design errors far more cheaply than a diff
review.

## Delegation contract

- Always pass `role: "review"`, `mode: "async"`, and explicit
  `interactionMode: "default"` so the reviewer does not inherit plan mode.
- A `delegate_task` reviewer is not sandboxed: start the brief with
  `"Review only: do not edit, commit, push, comment on PRs, start subagents, or add AI attribution lines."`,
  omit `runtimeMode`, and never include secrets.
- Supply changed files, a compact `git diff` (or `--stat` plus key hunks),
  test results, reuse decision, and out-of-scope boundaries.
- Before and after a review with `isolation: "shared"`, record `HEAD` and
  `git status --porcelain` to confirm the reviewer left the checkout untouched.
- Follow the returned `next` instruction without polling (`task_status`,
  `sleep`, timers); do not commit or report completion while a reviewer runs.
- Continue an existing review discussion with `t3_thread_send` to the child
  thread rather than restarting from scratch.

## Fallback

If the alternate flagship provider fails (quota, auth, or runtime error):

- For normal `medium` changes, fall back to the native read-only reviewer and
  **declare the fallback explicitly** in the `Review:` line (e.g.
  `Review: medium -> native reviewer-standards (claudeAgent unavailable: quota)`).
- For high-risk changes (security, auth, data loss, migrations, deployment),
  report the exact failure explicitly and stop before committing.

Outside T3 Code (or when no alternate flagship provider is enabled), run the
client's native read-only reviewer in the foreground and wait in the same turn.
