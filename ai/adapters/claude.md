# Claude Code adapter (CLI and the Code tab in Desktop)

- `AGENTS.md` loads next to `CLAUDE.md` in every project. Do not create
  divergent parallel instructions.
- Make file edits with the Edit or Write tools so hooks and checkpoints see
  them. In Bash, run generators and formatters, never edit with `sed -i`,
  heredocs or redirections.
- Write Bash tool commands in POSIX shell syntax, never fish syntax.
- Bounded broad searches use the built-in `Explore` subagent. Native read-only
  reviewer roles: `reviewer-web`, `reviewer-standards`, `reviewer-spec` or
  `reviewer-linux` (`opus`, `medium` effort).
- Inside T3 Code, `engineering-flow` step 7 and `council` follow
  `ai/skills/engineering-flow/references/cross-provider.md`.
- `ai-guard.py`, `permissions.deny` and the global Git `pre-push` hook enforce
  the hard limits. A `project-gate` block means `ai.check` failed: fix the
  cause, never skip or weaken a check.
- Suggest `/rewind` for a clean restart and `/clear` for an unrelated task.
- Keep tokens, auto memory and history out of dotfiles.
