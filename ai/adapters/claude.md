# Claude Code adapter (CLI and the Code tab in Desktop)

- `AGENTS.md` loads next to `CLAUDE.md` in every project. Do not create
  divergent parallel instructions.
- Make file edits with the Edit or Write tools so hooks, deny rules and
  checkpoints see them. In Bash, run generators and formatters, but never edit
  with `sed -i`, heredocs or redirections.
- Write Bash tool commands in POSIX shell syntax, never fish syntax. Use
  absolute paths instead of a `cd` to the working directory.
- Bounded reuse searches use the built-in `Explore` subagent. Custom
  read-only reviewer roles: use `reviewer-web`, `reviewer-standards`,
  `reviewer-spec` or `reviewer-linux` for scoped reviews.
- Inside T3 Code, for `engineering-flow` step 7 (`medium`/`large` diffs) and
  cross-provider reviews, prefer `delegate_task` (`role: "review"`,
  `mode: "async"`) targeting `antigravity` (latest standalone
  `gemini-<version>-neon`, e.g. `gemini-4-neon`, never
  `gemini-*-orchestrator-*`, `thought_level: "high"`) when enabled in
  `orchestrator_capabilities`; outside T3 Code or when no alternate flagship
  provider is enabled, use the local `reviewer-*` roles (`opus`, `medium`
  effort).
- The `ai-guard` hook and the `permissions.deny` rules block the hard limits;
  every other limit above still applies.
- A stop or commit blocked by `project-gate` means the project's checks failed
  or the latest edits are not verified: fix the cause or run the verification,
  never skip or weaken a check.
- Suggest `/rewind` for a clean restart and `/clear` for an unrelated task.
- Keep tokens, auto memory and history out of dotfiles.
